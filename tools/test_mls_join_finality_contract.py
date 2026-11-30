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
from tools.generate_mimi_key_material_fixture import ART, b64, jcs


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
