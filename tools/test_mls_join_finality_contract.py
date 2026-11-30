"""Check signed join, GC and disposal carriers against independent authority facts."""
import base64
import hashlib
import json
import unittest
from copy import deepcopy

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from jsonschema import Draft202012Validator
from referencing import Registry, Resource

from tools.artifact_lint.mls_roster_client_roles import verify_signature
from tools.regenerate_human_pcr_registration_anchor import canonical, event_identity, detached_jws, ed25519_multikey
from tools.generate_mimi_key_material_fixture import ART, b64, digest as jcs_digest, jcs


def fixture(name):
    return json.loads((ART / 'fixtures' / (name + '-fixture.json')).read_text())


def verifier_key(method, seed):
    public = Ed25519PrivateKey.from_private_bytes(seed).public_key()
    return {'verification_method': method, 'public_key_base64url': b64(public.public_bytes_raw())}


def claim_source(mimi):
    """Re-sign one selected claim with the method from a complete historical closure."""
    original = mimi['outcome']['claim_outcome']['claims'][0]['claim_attestation']
    claim = deepcopy(original)
    closure = fixture('detached-object-signature-kat')['owner_transfer']['transport']['origin_wrapper']['service_resolution']
    method = closure['normalized_did_document']['verification_methods'][0]
    claim['issuer_station_id'] = closure['service_id']
    claim['actor_id']['account_id']['station_id'] = closure['service_id']
    claim.pop('signature')
    signed = Ed25519PrivateKey.from_private_bytes(bytes(range(32))).sign(b'ak.keypackage_claim_attestation.v1\n'+jcs(claim))
    claim['signature'] = dict(kid=method['verification_method'],signature_algorithm='Ed25519',signature=b64(signed))
    return dict(claim_attestation=claim,claim_issuer_resolution=closure)


def page_bounds(page, reserves):
    roster = page['roster']
    difference = sum(reserves[prop + '_value_bytes'] - len(jcs(roster[prop]))
                     for prop in ('manifest', 'next_cursor', 'page_index'))
    method = page['manifest_signing_key']['verification_method']
    return (len(jcs(roster)) + difference, len(jcs(page)) + difference
            + reserves['manifest_verification_method_value_bytes'] - len(jcs(method)))


class AdmissionAndFinalityTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        documents = [json.loads(path.read_text()) for path in (ART / 'schemas').glob('*.json')]
        cls.registry = Registry().with_resources((d['$id'], Resource.from_contents(d)) for d in documents)
        cls.cases = {v['name']: v for v in fixture('mls-roster-authority')['schema_validation_cases']}
        cls.claims = fixture('mimi-key-material-claim')
        cls.lifetime = fixture('keypackage-recipient-claim-read')

    def test_schema_vectors(self):
        for name, case in self.cases.items():
            with self.subTest(name):
                validator = Draft202012Validator({'$ref': 'https://arkret.org/v1/' + case['schema_ref']},
                                                 registry=self.registry)
                self.assertEqual(case['expect_valid'], validator.is_valid(case['instance']))

    def test_nested_join_signatures_and_phase(self):
        for name, first in [('first_join_signed_receipt', True), ('rejoin_join_signed_receipt', False)]:
            receipt = self.cases[name]['instance']
            commitment = receipt['commitment']
            reservation = commitment['reservation']
            self.assertEqual('claim_attestation' in commitment, first)
            checks = [(reservation, 'ak.mls_join_reservation.v1', reservation['target']['verification_method'], bytes(range(32))),
                      (commitment, 'ak.mls_join_commitment.v1', reservation['committer']['verification_method'], bytes([2])*32),
                      (receipt, 'ak.mls_join_admission_receipt.v1', 'did:webvh:z6mkfixturepsexample:source.example#service', bytes([3])*32)]
            for obj, domain, method, seed in checks:
                key = verifier_key(method, seed)
                self.assertTrue(verify_signature(obj, key, domain+'\n'))
                for field in obj.keys() - {'signature'}:
                    altered = deepcopy(obj)
                    del altered[field]
                    self.assertFalse(verify_signature(altered, key, domain+'\n'), field)
            if first:
                target = commitment['claim_attestation']
                self.assertEqual(target['authorization_event_ref'], reservation['target']['authorization_event_ref'])
                self.assertEqual(target['leaf_signature_key_base64url'], verifier_key(reservation['target']['verification_method'], bytes(range(32)))['public_key_base64url'])

    def test_member_draft_and_private_ingress(self):
        event = fixture('mls-roster-authority')['reserved_member_event']
        unsigned = {k:v for k,v in event.items() if k not in {'event_id','producer_proof'}}
        ref, digest, _ = event_identity(canonical(unsigned), 1)
        proof = event['producer_proof']
        self.assertEqual(event['event_id'], ref)
        self.assertEqual(proof['event_digest'], digest)
        binding = dict(context='ak.event_proof.v1', actor_id=event['actor_id'],
                       created_at=proof['created_at'], event_digest=digest,
                       verification_method=proof['verification_method'])
        self.assertEqual(proof['jws'], detached_jws(bytes(range(32)),binding)['jws'])
        receipt = self.cases['rejoin_join_signed_receipt']['instance']
        self.assertEqual(receipt['commitment']['reservation']['join_event_ref'],ref)
        submission = dict(event=event,mls_join_admission_receipt=receipt)
        def validator(doc, fragment):
            return Draft202012Validator({'$ref': 'https://arkret.org/v1/schemas/'
                                        +doc+'.schema.json#/$defs/'+fragment},registry=self.registry)
        authority = 'authority-commit-operations'
        self.assertTrue(validator(authority,'self_submit_request_body').is_valid(submission))
        forward = validator(authority,'peer_submit_request_body/properties/event_submission')
        self.assertTrue(forward.is_valid(submission))
        for name in ['ordinary_realm_bootstrap_creator_join_submission','direct_conversation_member_join_submission']:
            self.assertFalse(validator(authority,name).is_valid(submission))
        replica = fixture('mls-cross-station-welcome-replication')['schema_validation_cases'][1]['instance']
        replica['event_submission'] = submission
        self.assertFalse(validator(authority,'committed_event_submission').is_valid(replica))
        for stage in [{'event':event,'reservation':receipt['commitment']['reservation'],
                       'claim_request_id':self.claims['request']['claim_request_id']},
                      {'event':event,'commitment':receipt['commitment']}]:
            self.assertTrue(validator('keypackage-operations','mls_join_receipt_issue_request_body').is_valid(stage))
        for payload in [{'membership':'leave'}, {}]:
            event['payload']=payload
            self.assertFalse(forward.is_valid(submission))

    def test_member_envelope_binding_survives_transport_and_requires_original_proof(self):
        from cryptography.exceptions import InvalidSignature
        from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

        vector = fixture('mls-roster-authority')
        signed_again = vector['resigned_member_events']
        alternatives = {case['event_id']: case for case in signed_again['cases']}
        validator = Draft202012Validator(
            {'$ref': 'https://arkret.org/v1/schemas/keypackage-operations.schema.json#/$defs/mls_join_reservation'},
            registry=self.registry)
        entries = [(vector['reserved_member_event'], self.cases[name]['instance'])
                   for name in ('first_join_signed_receipt', 'rejoin_join_signed_receipt')]
        entries.extend((case['event'], case['receipt']) for case in vector['invite_admissions'])
        self.assertEqual(len(entries), 6)
        for event, receipt in entries:
            reservation = receipt['commitment']['reservation']
            with self.subTest(kind=event['kind'], first='claim_attestation' in receipt['commitment']):
                original_hash = reservation['join_event_envelope_digest']
                self.assertTrue(validator.is_valid(reservation))
                for bad_hash in (None, '0' * 64):
                    self.assertFalse(validator.is_valid(dict(reservation, join_event_envelope_digest=bad_hash)))
                self.assertFalse(validator.is_valid({k:v for k,v in reservation.items()
                                                     if k != 'join_event_envelope_digest'}))
                restored = json.loads(json.dumps(event, sort_keys=True, indent=4))
                self.assertEqual(jcs_digest(restored), original_hash)
                self.assertEqual(event['producer_proof']['verification_method'].split('#')[1],
                                 reservation['target']['endpoint']['device_id'])
                alternative = alternatives[event['event_id']]
                other = dict(event, producer_proof=alternative['producer_proof'])
                proof = other['producer_proof']
                self.assertEqual(proof['verification_method'], signed_again['verification_method'])
                self.assertEqual(proof['verification_method'].split('#')[1], signed_again['device_id'])
                self.assertNotEqual(signed_again['device_id'], reservation['target']['endpoint']['device_id'])
                body = {k:v for k,v in other.items() if k not in ('event_id', 'producer_proof')}
                ref, content_hash, _ = event_identity(canonical(body), 1)
                self.assertEqual(ref, reservation['join_event_ref'])
                self.assertEqual(content_hash, proof['event_digest'])
                transcript = dict(context='ak.event_proof.v1', actor_id=event['actor_id'],
                                  **{k:proof[k] for k in ('verification_method','created_at','event_digest')})
                protected, empty, signature = proof['jws'].split('.')
                self.assertEqual(empty, '')
                verifier = Ed25519PublicKey.from_public_bytes(base64.urlsafe_b64decode(
                    signed_again['public_key_base64url'] + '=='))
                signed = (protected + '.' + b64(jcs(transcript))).encode()
                sig = base64.urlsafe_b64decode(signature + '==')
                verifier.verify(sig, signed)
                with self.assertRaises(InvalidSignature):
                    verifier.verify(sig, signed + b'!')
                self.assertEqual(jcs_digest(other), alternative['join_event_envelope_digest'])
                if 'new_reservation' in alternative:
                    new = alternative['new_reservation']
                    self.assertTrue(validator.is_valid(new))
                    self.assertNotEqual(new['admission_id'], reservation['admission_id'])
                    self.assertEqual(new['join_event_envelope_digest'], jcs_digest(other))
                    self.assertTrue(verify_signature(new, verifier_key(
                        new['target']['verification_method'], bytes(range(32))), 'ak.mls_join_reservation.v1\n'))
                self.assertNotEqual(jcs_digest(other), original_hash)
                self.assertNotEqual(jcs_digest(dict(event, payload={})), original_hash)

    def test_invitation_receipts_bind_the_actual_membership_event(self):
        def accepts(doc, definition, instance):
            ref = f'https://arkret.org/v1/schemas/{doc}.schema.json#/$defs/{definition}'
            return Draft202012Validator({'$ref': ref}, registry=self.registry).is_valid(instance)

        cases = fixture('mls-roster-authority')['invite_admissions']
        self.assertEqual({(c['entry'], c['phase']) for c in cases},
                         {(kind, phase) for kind in ('link', 'directed') for phase in ('first', 'rejoin')})
        for case in cases:
            event, receipt = case['event'], case['receipt']
            commitment = receipt['commitment']
            reservation = commitment['reservation']
            unsigned = {k: v for k, v in event.items() if k not in {'event_id', 'producer_proof'}}
            event_id, digest, _ = event_identity(canonical(unsigned), 1)
            self.assertEqual(event_id, reservation['join_event_ref'])
            self.assertEqual(event['event_id'], event_id)
            self.assertEqual(event['producer_proof']['event_digest'], digest)
            proof = event['producer_proof']
            transcript = dict(context='ak.event_proof.v1', actor_id=event['actor_id'],
                              created_at=proof['created_at'], event_digest=digest,
                              verification_method=reservation['target']['verification_method'])
            self.assertEqual(proof['jws'], detached_jws(bytes(range(32)), transcript)['jws'])
            if case['entry'] == 'link':
                payload = event['payload']
                binding = dict(realm_id=event['realm_id'], audience='arkret.realm_invite_link.accept',
                               **{k:payload[k] for k in ('realm_invite_link_id','request_id','subject_account_id')})
                data = b'ak.realm_invite_link.accept_proof.v1\n' + jcs(binding)
                self.assertEqual(payload['link_proof']['transcript_digest'], 'sha256:' + hashlib.sha256(data).hexdigest())
                raw_key = fixture('realm-invite-link-proof-kat')['public_key']
                from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
                Ed25519PublicKey.from_public_bytes(base64.urlsafe_b64decode(raw_key+'==')).verify(
                    base64.urlsafe_b64decode(payload['link_proof']['signature']+'=='), data)
            self.assertEqual('claim_attestation' in commitment, case['phase'] == 'first')
            for obj, seed, domain in [(reservation, bytes(range(32)), 'mls_join_reservation'),
                                      (commitment, bytes([2])*32, 'mls_join_commitment'),
                                      (receipt, bytes([3])*32, 'mls_join_admission_receipt')]:
                self.assertTrue(verify_signature(obj, verifier_key(obj['signature']['kid'], seed),
                                                 'ak.' + domain + '.v1\n'))
            self.assertTrue(accepts('keypackage-operations', 'mls_join_receipt_issue_request_body',
                                    dict(event=event, commitment=commitment)))
            self.assertTrue(accepts('keypackage-operations', 'mls_join_receipt_issue_request_body',
                                    dict(event=event, reservation=reservation,
                                         claim_request_id=self.claims['request']['claim_request_id'])))
            submission = dict(event=event, mls_join_admission_receipt=receipt)
            for branch in ('self_submit_request_body', 'peer_submit_request_body/properties/event_submission'):
                self.assertTrue(accepts('authority-commit-operations', branch, submission))
                mixed = deepcopy(submission)
                mixed['event']['payload'] = {'membership': 'join'}
                self.assertFalse(accepts('authority-commit-operations', branch, mixed))
            self.assertNotEqual(reservation['join_event_ref'], next(
                c['event']['event_id'] for c in cases if c['entry'] != case['entry']))

    def test_one_reservation_device_check(self):
        case = fixture('mls-roster-authority')['reservation_lookup']
        request, response = case['request'], case['response']
        def accepts(which, body):
            url = f'https://arkret.org/v1/schemas/keys-operations.schema.json#/$defs/peer_keys_query_{which}_body'
            return Draft202012Validator({'$ref': url}, registry=self.registry).is_valid(body)

        self.assertTrue(accepts('request', request))
        self.assertTrue(accepts('response', response))
        proof = response['reservation_check']
        key = verifier_key(proof['signature']['kid'], bytes(range(32, 64)))
        self.assertTrue(verify_signature(proof, key, 'ak.mls_join_device_check.v1\n'))
        self.assertEqual(proof['request_digest'], 'sha256:' + hashlib.sha256(jcs(request)).hexdigest())
        reservation = request['relationship_basis']['reservation']
        target = reservation['target']
        self.assertEqual(request['device_keys'], [dict(account_id=target['actor_id']['account_id'],
                                                       device_ids=[target['endpoint']['device_id']])])
        self.assertEqual(request['requester_account_id']['station_id'], reservation['issuer_station_id'])
        self.assertEqual(proof['issuer_station_id'], target['actor_id']['account_id']['station_id'])
        self.assertTrue(verify_signature(reservation, dict(verification_method=target['verification_method'],
                                                          public_key_base64url=proof['public_key_base64url']),
                                         'ak.mls_join_reservation.v1\n'))
        altered = dict(request, request_id=request['request_id'][:-1] + '9')
        self.assertNotEqual(proof['request_digest'], 'sha256:' + hashlib.sha256(jcs(altered)).hexdigest())
        for bad in [dict(request, purpose='call_media'), dict(request, device_keys=request['device_keys'] * 2)]:
            self.assertFalse(accepts('request', bad))
        self.assertFalse(accepts('response', dict(response, failures=[])))
        self.assertFalse(verify_signature(dict(proof, checked_at=reservation['expires_at']), key,
                                          'ak.mls_join_device_check.v1\n'))

    def test_correctly_signed_wrong_target_rejected(self):
        record = self.claims['outcome']['claim_outcome']['claims'][0]
        projection = self.claims['world']['target_device_projection']
        native = projection['attestation']
        proof = projection['proof']
        binding = {k:v for k,v in native.items() if k != 'authorization_window'}
        binding.update(context='ak.device_projection_attestation_proof.v1',
                       payload_digest='sha256:'+hashlib.sha256(jcs({'attestation':native})).hexdigest(),
                       verification_method=proof['verification_method'],created_at=native['attested_at'])
        self.assertEqual(proof['jws'], detached_jws(bytes(range(32,64)),binding)['jws'])
        self.assertEqual(native['account_id'],record['actor_id']['account_id'])
        self.assertEqual(native['device_id'],record['device_id'])
        leaf_key = base64.urlsafe_b64decode(record['claim_attestation']['leaf_signature_key_base64url']+'=')
        self.assertEqual(native['device_signing_key_did'],'did:key:'+ed25519_multikey(leaf_key))
        native_auth = native['device_authorize_event_id']
        self.assertNotEqual(native_auth, self.claims['request']['requester_authorization']['device_authorize_event_id'])
        for value, matches in [(record['claim_attestation'], True),
                               (self.claims['wrong_target_signed_attestation'], False)]:
            key = {'verification_method': record['claim_attestation']['signature']['kid'],
                   'public_key_base64url': self.claims['destination_public_key']}
            self.assertTrue(verify_signature(value, key, 'ak.keypackage_claim_attestation.v1\n'))
            self.assertEqual(value['authorization_event_ref'] == record['device_authorize_event_id'] == native_auth, matches)

    def test_finality_and_disposal_proofs(self):
        for name in ('verified_finality_accepted', 'verified_finality_unaccepted_expired', 'exact_owner_package_disposal'):
            proof = self.cases[name]['instance']['proof']
            if name.startswith('verified_finality'):
                domain = 'ak.mls_claim_finality.v1'
                key = verifier_key('did:web:governance.example#assertion', bytes([4])*32)
                self.assertEqual(proof['claim_attestation'], self.claims['outcome']['claim_outcome']['claims'][0]['claim_attestation'])
                self.assertEqual('commit_event_ref' in proof, name=='verified_finality_accepted')
            else:
                domain = 'ak.keypackage_disposal.v1'
                key = verifier_key('did:webvh:z6mkfixturestationa:station.example#service-1', bytes(range(32,64)))
            self.assertTrue(verify_signature(proof, key, domain+'\n'))
            altered = deepcopy(proof)
            altered['issued_at' if 'owner' in proof else 'checked_at'] = '2020-01-01T00:00:00.000Z'
            self.assertFalse(verify_signature(altered, key, domain+'\n'))

    def test_immutable_governance_finality(self):
        for row in self.lifetime['finality_cases']:
            with self.subTest(row['name']):
                durable_floor = max(row['floor'], row['now'])
                result = 'pending'
                if row['authoritative'] and row['complete'] and row['issuer_matches']:
                    if row['winner']:
                        result = 'accepted'
                    elif durable_floor >= row['deadline']:
                        result = 'unaccepted_expired'
                self.assertEqual(result, row['expected'])
                if result == 'unaccepted_expired':
                    # Even with a subsequent wall clock rollback the original cannot win.
                    self.assertGreaterEqual(max(durable_floor, row['now'] - 1000), row['deadline'])

    def test_dispose_only_exact_closed_package(self):
        for row in self.lifetime['disposal_cases']:
            with self.subTest(row['name']):
                closed = all(status in {'invalidated','consumed','unaccepted_expired'} for status in row['claims'])
                self.assertEqual(row['publication_closed'] and row['owner_matches'] and row['upload_known']
                                 and closed, row['expected'])

    def test_equal_json_sources_and_distinct_signed_claim_reuse(self):
        original = claim_source(self.claims)
        source = original['claim_attestation']
        method = original['claim_issuer_resolution']['normalized_did_document']['verification_methods'][0]
        schema = Draft202012Validator({'$ref':'https://arkret.org/v1/schemas/authority-commit-operations.schema.json#/$defs/peer_submit_request_body/properties/mls_add_claim_sources'}, registry=self.registry)
        self.assertTrue(schema.is_valid([original]))
        self.assertFalse(schema.is_valid([original,dict(reversed(list(original.items())))]))
        second = deepcopy(original)
        # This optional algorithm identifies the same Ed25519 method even when omitted.
        second['claim_attestation']['signature'].pop('signature_algorithm')
        self.assertTrue(schema.is_valid([original,second]))
        key = dict(verification_method=method['verification_method'],public_key_base64url=method['public_key_material']['publicKeyJwk']['x'])
        claimed = set()
        for item, duplicate in [(original,False),(second,True)]:
            attestation = item['claim_attestation']
            self.assertTrue(verify_signature(attestation,key,'ak.keypackage_claim_attestation.v1\n'))
            slot = (jcs(attestation['effective_scope']), attestation['claim_id'])
            self.assertEqual(slot in claimed,duplicate)
            claimed.add(slot)
        distinct = []
        for index in range(65):
            item = deepcopy(original)
            item['claim_attestation']['claim_request_id'] = f'{index:032d}'
            distinct.append(item)
        self.assertTrue(schema.is_valid(distinct[:64]))
        self.assertFalse(schema.is_valid(distinct))

    def test_complete_peer_and_self_byte_limit(self):
        doc = json.loads((ART/'schemas/mls-roster-authority.schema.json').read_text())
        reserves = doc['$defs']['roster_add_record']['x-arkret-admission-page-budget']
        page = deepcopy(fixture('mls-roster-client-roles')['schema_validation_cases'][0]['instance'])
        source = claim_source(self.claims)
        attestation = source['claim_attestation']
        # Size calculation is subsequent to historical-method and MLS validation.
        record = dict(kind='add', commit_event_ref=page['roster']['manifest']['target_commit_event_ref'],
                      commit_stream_position=2,epoch='1',consumed_proposal_ordinal=0,
                      sender_actor_id=attestation['requester_actor_id'],proposal_wire_base64url='AA',
                      **source)
        page['roster'].update(records=[record],next_cursor='界'*1024)
        projected = verifier_key(attestation['signature']['kid'], bytes(range(32)))
        entry = dict(record_digest='sha256:'+hashlib.sha256(jcs(record)).hexdigest(),claim_attestation_signing_key=projected)
        page['add_signing_keys']=[entry]
        limit = 2097152
        self.assertEqual(reserves['page_limit_bytes'],limit)
        record['proposal_wire_base64url'] += 'A' * (limit - page_bounds(page,reserves)[1])
        self.assertEqual(page_bounds(page,reserves)[1],limit)
        initial = page_bounds(page,reserves)
        page['roster']['next_cursor']='\x00'*1024
        page['roster']['manifest']['caller_actor_id']['account_id']['principal_id'] += 'z'*20
        page['manifest_signing_key']['verification_method']='did:web:other.example#rotated'
        self.assertEqual(page_bounds(page,reserves),initial)
        self.assertEqual(len(jcs(page['roster']['next_cursor'])),reserves['next_cursor_value_bytes'])
        record['proposal_wire_base64url']+='A'
        peer, owner=page_bounds(page,reserves)
        self.assertLess(peer,limit)
        self.assertEqual(owner,limit+1)
        record['proposal_wire_base64url'] += 'A' * (limit-peer)
        self.assertEqual(page_bounds(page,reserves)[0],limit)
        record['proposal_wire_base64url'] += 'A'
        self.assertEqual(page_bounds(page,reserves)[0],limit+1)
