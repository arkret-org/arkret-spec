"""Check J-bound admission receipts, one-use claims, and conditional delegation."""
import base64
from copy import deepcopy
import hashlib
import json
import unittest

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from jsonschema import Draft202012Validator
from referencing import Registry, Resource

from tools.artifact_lint.mls_roster_client_roles import verify_signature
from tools.generate_mimi_key_material_fixture import ART, digest, jcs
from tools.regenerate_human_pcr_registration_anchor import detached_jws
from tools.test_mls_join_finality_contract import fixture, verifier_key


class PostJoinAllocationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        docs = [json.loads(path.read_text()) for path in (ART / 'schemas').glob('*.json')]
        cls.registry = Registry().with_resources((doc['$id'], Resource.from_contents(doc)) for doc in docs)
        cls.vector = fixture('mls-roster-authority')['post_join_allocation']

    def accepts(self, schema, definition, value):
        url = f'https://arkret.org/v1/schemas/{schema}.schema.json#/$defs/{definition}'
        return Draft202012Validator({'$ref': url}, registry=self.registry).is_valid(value)

    def test_post_join_claim_and_receipts(self):
        v = self.vector
        req = v['claim']
        self.assertTrue(self.accepts('keypackage-operations', 'keypackages_claim_request_body', req))
        for required in ('target_membership_commit_id', 'mls_join_admission_receipt', 'join_admission_receipt_digest'):
            self.assertFalse(self.accepts('keypackage-operations', 'keypackages_claim_request_body',
                                          {k: val for k, val in req.items() if k != required}))
        receipt = req['mls_join_admission_receipt']
        self.assertNotIn('claim_attestation', receipt['commitment'])
        self.assertEqual(digest(receipt), v['recipient_receipt_digest'])
        self.assertEqual(digest(receipt), req['join_admission_receipt_digest'])
        self.assertEqual(req['target_membership_commit_id'], v['accepted_join_ref'])
        self.assertFalse(self.accepts('keypackage-operations', 'mls_join_commitment',
                                     dict(receipt['commitment'], claim_attestation={})))
        out = v['claim_outcome']
        batch = out['claim_receipt']
        record, = out['claims']
        claim = record['claim_attestation']
        self.assertEqual(claim['target_membership_commit_id'], v['accepted_join_ref'])
        self.assertEqual(digest(out['claims']), batch['claims_digest'])
        self.assertEqual(digest(req), batch['request_digest'])
        self.assertEqual(digest(req), claim['request_digest'])
        unsigned = {k: val for k, val in req.items() if k not in (
            'mls_join_admission_receipt', 'service_binding', 'requester_authorization')}
        self.assertEqual(unsigned, batch['request'])
        auth = req['requester_authorization']
        transcript = dict(authorization={k: val for k, val in auth.items() if k not in ('kind', 'signature')},
                          request=unsigned, service_binding=req['service_binding'])
        Ed25519PrivateKey.from_private_bytes(bytes([2])*32).public_key().verify(
            base64.urlsafe_b64decode(auth['signature']['signature']+'=='),
            b'ak.peer-keypackage-claim-authorization-v1\n'+jcs(transcript))
        for obj, domain in ((batch, 'ak.peer-keypackage-claim-receipt-v1'),
                            (claim, 'ak.keypackage_claim_attestation.v1')):
            self.assertTrue(verify_signature(obj, verifier_key(obj['signature']['kid'], bytes(range(32,64))), domain+'\n'))
        package = base64.urlsafe_b64decode(record['keypackage']+'==')
        self.assertEqual('sha256:'+hashlib.sha256(package).hexdigest(), claim['keypackage_ref'])
        self.assertEqual(claim['authorization_event_ref'], receipt['commitment']['reservation']['target']['authorization_event_ref'])

    def test_existing_member_first_leaf_transcripts(self):
        case = fixture('mls-roster-authority')['existing_member_leaf_allocation']
        req, outcome = case['first_claim'], case['first_outcome']
        grant = req['leaf_allocation']
        self.assertTrue(self.accepts('keypackage-operations', 'keypackages_claim_request_body', req))
        target_key = verifier_key(grant['target']['verification_method'], bytes(range(32)))
        self.assertTrue(verify_signature(grant, target_key, 'ak.mls_leaf_allocation.v1\n'))
        self.assertFalse(verify_signature(dict(grant, committer=grant['target']),
                                          target_key, 'ak.mls_leaf_allocation.v1\n'))
        batch = outcome['claim_receipt']
        record, = outcome['claims']
        att = record['claim_attestation']
        for obj in (req, batch['request'], att):
            self.assertEqual(obj['leaf_allocation_digest'], digest(grant))
            self.assertEqual(obj['target_membership_commit_id'], grant['target_membership_commit_id'])
        expected = {k: v for k, v in req.items() if k not in
                    ('leaf_allocation', 'service_binding', 'requester_authorization')}
        self.assertEqual(batch['request'], expected)
        auth = req['requester_authorization']
        transcript = dict(request=expected, service_binding=req['service_binding'],
                          authorization={k: v for k, v in auth.items() if k not in ('kind', 'signature')})
        Ed25519PrivateKey.from_private_bytes(bytes([2])*32).public_key().verify(
            base64.urlsafe_b64decode(auth['signature']['signature']+'=='),
            b'ak.peer-keypackage-claim-authorization-v1\n'+jcs(transcript))
        for obj, domain in ((att, 'ak.keypackage_claim_attestation.v1'),
                            (batch, 'ak.peer-keypackage-claim-receipt-v1')):
            self.assertEqual(obj['request_digest'], digest(req))
            self.assertTrue(verify_signature(obj, verifier_key(obj['signature']['kid'],
                                           bytes(range(32,64))), domain+'\n'))
        self.assertEqual(batch['claims_digest'], digest(outcome['claims']))
        self.assertEqual(att['expires_at'], min(req['expires_at'], grant['expires_at'],
                                               record['expires_at'], batch['expires_at']))
        for missing in ('leaf_allocation', 'leaf_allocation_digest', 'target_membership_commit_id'):
            self.assertFalse(self.accepts('keypackage-operations','keypackages_claim_request_body',
                                          {k: v for k, v in req.items() if k != missing}))

    def test_compact_negative_after_lost_first_response(self):
        case = fixture('mls-roster-authority')['existing_member_leaf_allocation']
        recovery = case['unaccepted_recovery']
        proof, response = recovery['governance_proof'], recovery['peer_response']
        request, outcome = case['first_claim'], case['first_outcome']
        attestation, = [record['claim_attestation'] for record in outcome['claims']]
        self.assertEqual(proof['claim_attestation'], attestation)
        self.assertNotIn('commit_event_ref', proof)
        self.assertGreaterEqual(proof['checked_at'], attestation['expires_at'])
        self.assertTrue(verify_signature(proof, verifier_key(proof['signature']['kid'], bytes([4])*32),
                                         'ak.mls_claim_finality.v1\n'))
        self.assertTrue(self.accepts('keypackage-operations', 'mls_claim_finality_response_body', {'proof': proof}))
        terminal = response['terminal_receipt']
        key = verifier_key(outcome['claim_receipt']['signature']['kid'], bytes(range(32,64)))
        domain = 'ak.keypackage.claim_terminal_receipt.v1\n'
        self.assertEqual(terminal['terminal_state'], 'unaccepted_expired')
        self.assertEqual(terminal['request_digest'], digest(request))
        self.assertEqual(terminal['claim_request_id'], request['claim_request_id'])
        self.assertEqual(response['claim_request_id'], terminal['claim_request_id'])
        for field in ('source_id','destination_id'):
            self.assertEqual(terminal[field], request['service_binding'][field])
        self.assertTrue(verify_signature(terminal, key, domain))
        for field in ('terminal_state','claim_request_id','request_digest','source_id','destination_id','terminal_at'):
            self.assertFalse(verify_signature(dict(terminal, **{field: 'altered'}), key, domain), field)
        for operation in ('command','query'):
            definition = f'peer_keypackages_claim_{operation}_response_body'
            self.assertTrue(self.accepts('keypackage-operations', definition, response))
            for bad in (dict(response, claim_outcome=outcome), dict(response, claim_finality_proof=proof),
                        dict(response, terminal_receipt=dict(terminal, terminal_state='never_claimed')),
                        dict(response, terminal_receipt=dict(terminal, keypackage_refs=[attestation['keypackage_ref']])),
                        dict(response, state='claim_failed', error_code='claim_failed'),
                        {k:v for k,v in response.items() if k != 'terminal_receipt'}):
                self.assertFalse(self.accepts('keypackage-operations', definition, bad))

    def test_recovery_and_new_allocation_are_separate_decisions(self):
        recovery = fixture('mls-roster-authority')['existing_member_leaf_allocation']['unaccepted_recovery']
        for case in recovery['recovery_cases']:
            with self.subTest(case=case['name']):
                entries = case['entries']
                if entries and all(entry == 'unaccepted_expired' for entry in entries):
                    reply = 'unaccepted_expired'
                elif entries == ['consumed']:
                    reply = 'consumed'
                else:
                    reply = 'original'
                self.assertEqual(reply, case['reply'])
                eligible = (reply == 'unaccepted_expired' and case['attempt'] == 'existing_member'
                            and case['authorization'] == 'current')
                self.assertEqual(eligible, case['fresh_attempt'])

    def test_closed_batch_only_ends_waiting(self):
        vectors = fixture('mls-roster-authority')['closed_batch_recovery']
        for case in vectors['cases']:
            entries = set(case['entries'])
            if not case['retention_elapsed'] or not case['queue_complete'] or 'pending' in entries:
                result = 'original'
            elif len(entries) == 1:
                result = {'consumed': 'closed_consumed', 'invalidated': 'closed_invalidated',
                          'negative': 'unaccepted_expired'}[entries.pop()]
            else:
                result = 'closed_mixed'
            self.assertEqual(result, case['result'])
        for response in vectors['signed_responses']:
            receipt = response['terminal_receipt']
            request = vectors['mixed_request'] if response['state'] == 'closed_mixed' else self.vector['claim']
            self.assertTrue(self.accepts('keypackage-operations','keypackages_claim_request_body',request))
            self.assertEqual(receipt['request_digest'], digest(request))
            self.assertEqual(receipt['claim_request_id'], request['claim_request_id'])
            self.assertEqual(receipt['source_id'],request['service_binding']['source_id'])
            self.assertEqual(receipt['destination_id'],request['service_binding']['destination_id'])
            key = verifier_key(receipt['signature']['kid'], bytes(range(32,64)))
            self.assertTrue(verify_signature(receipt, key, receipt['domain']+'\n'))
            self.assertFalse(verify_signature(dict(receipt, terminal_state='unaccepted_expired'),key,receipt['domain']+'\n'))
            for op in ('query', 'command'):
                definition = 'peer_keypackages_claim_'+op+'_response_body'
                self.assertTrue(self.accepts('keypackage-operations',definition,response))
                for bad in (dict(response,state='unaccepted_expired'),dict(response,claim_outcome=self.vector['claim_outcome']),
                            dict(response, terminal_receipt=dict(receipt,keypackage_refs=['test'])),
                            {k:v for k,v in response.items() if k != 'terminal_receipt'}):
                    self.assertFalse(self.accepts('keypackage-operations',definition,bad))

    def test_existing_member_allocation_decisions(self):
        cases = fixture('mls-roster-authority')['existing_member_leaf_allocation']['allocation_cases']
        for c in cases:
            with self.subTest(case=c['name']):
                eligible = (c.get('anchored', True) and c.get('same_generation', True)
                            and c.get('within_deadline', True))
                if c.get('replacement', False):
                    eligible &= c.get('exact_origin', True) and c.get('authority') != 'unresolved'
                else:
                    eligible &= c.get('join_position', 10) < c.get('genesis_position', 12)
                if c['prior'] == 'exact':
                    result = 'original'
                elif eligible and c['prior'] in ('empty', 'unaccepted_expired'):
                    result = 'allocate'
                else:
                    result = 'reject'
                self.assertEqual(result, c['expected'])

    def test_leaf_replacement_sources_and_authority(self):
        case = fixture('mls-roster-authority')['existing_member_leaf_allocation']
        first = case['first_claim']['leaf_allocation']
        signed, native, genesis, recovery = case['replacements']
        key = verifier_key(first['target']['verification_method'], bytes(range(32)))
        for obj in (first, signed, genesis, recovery):
            self.assertTrue(self.accepts('keypackage-operations', 'mls_leaf_allocation', obj))
            self.assertTrue(verify_signature(obj, key, 'ak.mls_leaf_allocation.v1\n'))
        old = signed['replaced_leaf']
        for changed in (dict(old, consumed_proposal_ordinal=1), genesis['replaced_leaf'],
                        recovery['replaced_leaf']):
            self.assertFalse(verify_signature(dict(signed, replaced_leaf=changed), key,
                                              'ak.mls_leaf_allocation.v1\n'))
        self.assertEqual(native['replaced_leaf'], old)
        self.assertTrue(self.accepts('keypackage-operations', 'mls_leaf_allocation', native))
        for bad in (dict(native, signature=signed['signature']),
                    {k: v for k, v in native.items() if k != 'replaced_leaf'},
                    {k: v for k, v in first.items() if k != 'signature'},
                    dict(signed, replaced_leaf=dict(old, leaf_index=2))):
            self.assertFalse(self.accepts('keypackage-operations','mls_leaf_allocation',bad))

    def test_single_use_reservation_handle_survives_signed_compensation(self):
        reservation = self.vector['claim']['mls_join_admission_receipt']['commitment']['reservation']
        self.assertTrue(self.accepts('keypackage-operations', 'mls_join_reservation', reservation))
        for handle in ('private-reservation', reservation['admission_id'].upper()):
            self.assertFalse(self.accepts('keypackage-operations', 'mls_join_reservation',
                                          dict(reservation, admission_id=handle)))
        separate = dict(reservation, admission_id='private-reservation')
        del separate['post_join_claim_limit']
        self.assertTrue(self.accepts('keypackage-operations', 'mls_join_reservation', separate))

    def test_conditional_delegation_and_member_carrier(self):
        v = self.vector
        delegation = v['delegation']
        delivery = v['private_delegation_delivery']
        self.assertEqual(delivery['signed_original_digest'], digest(delegation))
        self.assertEqual(delivery['admission_id'], delegation['core']['admission_id'])
        for case in delivery['cases']:
            self.assertEqual(case['may_submit'], case['issuer_durable'] and case['executor_durable'])
        core, proof = delegation['core'], delegation['proof']
        self.assertTrue(self.accepts('authority-commit-operations', 'membership_compensation_delegation', delegation))
        self.assertNotIn('join_commit_ref', core)
        self.assertEqual(core['reservation_digest'], digest(v['claim']['mls_join_admission_receipt']['commitment']['reservation']))
        self.assertEqual(delegation['delegation_id'], 'ak:membership_compensation_delegation:'+digest(core))
        transcript = dict(delegation_id=delegation['delegation_id'], core=core,
                          verification_method=proof['verification_method'], created_at=proof['created_at'])
        self.assertEqual(proof['jws'], detached_jws(bytes(range(32)),transcript)['jws'])
        changed = deepcopy(transcript)
        changed['core']['action'] = 'ak.member.compensate.remove'
        self.assertNotEqual(proof['jws'], detached_jws(bytes(range(32)),changed)['jws'])
        msg = dict(event=fixture('mls-roster-authority')['reserved_member_event'],
                   membership_compensation_delegation=delegation,
                   mls_join_admission_receipt=v['claim']['mls_join_admission_receipt'])
        self.assertTrue(self.accepts('service-operation-dtos', 'EventAdmissionSubmission', msg))
        for key in ('mls_join_admission_receipt','membership_compensation_delegation'):
            self.assertFalse(self.accepts('service-operation-dtos', 'EventAdmissionSubmission',
                                          {k: val for k, val in msg.items() if k != key}))

    def test_allocation_decisions(self):
        for case in self.vector['decisions']:
            with self.subTest(case=case['name']):
                if case['prior'] == 'exact':
                    result = 'original'
                elif (case['anchored'] and case['receipt'] == 'winning'
                      and case['membership'] == 'current' and case['prior'] == 'none'):
                    result = 'allocated_once'
                else:
                    result = 'zero_allocation'
                self.assertEqual(result, case['result'])

    def test_remote_compensation_first_admission(self):
        v = self.vector
        forward = v['compensation_forward']
        unit = forward['atomic_submission']
        evidence = unit['membership_compensation_evidence']
        catalog = 'authority-commit-operations'
        self.assertTrue(self.accepts(catalog, 'peer_submit_request_body', forward))
        self.assertFalse(self.accepts(catalog, 'peer_submit_request_body',
                                     dict(branch='registered_atomic_unit', unit=unit)))
        self.assertFalse(self.accepts(catalog, 'peer_submit_request_body',
                                     dict(forward, atomic_producer_evidence=[])))
        self.assertEqual(evidence['delegation'], v['delegation'])
        ct = evidence['terminal_certificate']
        bind = evidence['single_use_binding']
        self.assertEqual(ct['join_commit_ref'], v['accepted_join_ref'])
        self.assertEqual(bind, {k: ct[k] for k in ('admission_id', 'delegation_id')})
        core = evidence['delegation']['core']
        self.assertEqual(ct['issuer_id'], v['claim']['mls_join_admission_receipt']['commitment']['reservation']['issuer_station_id'])
        proof = ct['proof']
        signed = dict(certificate={k: val for k, val in ct.items() if k != 'proof'},
                      verification_method=proof['verification_method'], created_at=proof['created_at'])
        self.assertEqual(proof['jws'], detached_jws(bytes([3])*32, signed)['jws'])
        event = unit['event_submission']['event']
        proof = event['producer_proof']
        content = {k: val for k, val in event.items() if k not in ('event_id', 'producer_proof')}
        self.assertEqual(digest(content), proof['event_digest'])
        transcript = dict(context='ak.event_proof.v1', event_digest=proof['event_digest'],
                          actor_id=event['actor_id'], verification_method=proof['verification_method'],
                          created_at=proof['created_at'])
        self.assertEqual(proof['jws'], detached_jws(bytes([3])*32, transcript)['jws'])
        self.assertEqual(event['authorization_ref'], bind['delegation_id'])
        self.assertEqual(event['executed_by'], core['executor_id'])
        self.assertEqual(event['producer_proof']['verification_method'], core['verification_method'])
        self.assertEqual(event['payload']['member_id'], core['subject_id'])
        self.assertEqual(event['payload']['membership'], 'leave')

    def test_selected_recipient_replication(self):
        pair = deepcopy(fixture('mls-cross-station-welcome-replication')['schema_validation_cases'][1]['instance'])
        pair['event_submission'] = dict(event=fixture('mls-roster-authority')['reserved_member_event'])
        pair['join_admission_receipt_digest'] = self.vector['recipient_receipt_digest']
        self.assertTrue(self.accepts('authority-commit-operations', 'committed_event_submission', pair))
        pair['event_submission']['mls_join_admission_receipt'] = self.vector['claim']['mls_join_admission_receipt']
        self.assertFalse(self.accepts('authority-commit-operations', 'committed_event_submission', pair))

    def test_private_opening_and_governor_signed_replica(self):
        from cryptography.exceptions import InvalidSignature
        from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
        from tools.recovery_commit_kat import typed
        data = fixture('mls-roster-authority')
        case = data['compensation_replica']
        replica = case['replica']
        item = replica['committed_event']
        unit = self.vector['compensation_forward']['atomic_submission']
        event = unit['event_submission']['event']
        fact = item['producer_signer_fact']
        commit = item['source_commit']
        private = dict(nonce=case['private_nonce'], join_commit_ref=self.vector['accepted_join_ref'],
                       member_event=data['reserved_member_event'],
                       mls_join_admission_receipt=self.vector['claim']['mls_join_admission_receipt'],
                       compensation_submission=unit)
        member = private['member_event']
        reservation = private['mls_join_admission_receipt']['commitment']['reservation']
        delegation = unit['membership_compensation_evidence']['delegation']['core']
        self.assertEqual(reservation['join_event_ref'], member['event_id'])
        self.assertEqual(reservation['join_event_envelope_digest'], digest(member))
        self.assertEqual(delegation['join_event_ref'], member['event_id'])
        self.assertEqual(delegation['reservation_digest'], digest(reservation))
        other = data['invite_admissions'][0]['event']
        self.assertNotEqual(reservation['join_event_ref'], other['event_id'])
        self.assertNotEqual(reservation['join_event_envelope_digest'], digest(other))
        self.assertEqual(fact['compensation_basis_digest'], digest(private))
        for name in private:
            self.assertNotEqual(fact['compensation_basis_digest'], digest(dict(private, **{name: None})))
        self.assertLess(case['original_join_position'], case['replica_floor'])
        self.assertLess(case['replica_floor'], commit['stream_position'])
        schema = 'authority-commit-operations'
        definition = 'membership_compensation_federation_submission'
        self.assertTrue(self.accepts(schema, definition, replica))
        for name in ('membership_compensation_evidence', 'join_commit_ref', 'nonce'):
            self.assertFalse(self.accepts(schema, definition, dict(replica, **{name: private})))
        missing = deepcopy(replica)
        del missing['committed_event']['producer_signer_fact']
        self.assertFalse(self.accepts(schema, definition, missing))
        self.assertEqual(item['event_submission']['event'], event)
        self.assertNotIn(self.vector['accepted_join_ref'], json.dumps(replica))
        self.assertEqual(commit['event_ref'], event['event_id'])
        self.assertEqual(commit['producer_signer_fact_digest'], digest(fact))
        self.assertNotEqual(commit['producer_signer_fact_digest'], digest(dict(fact, compensation_basis_digest=digest({}))))
        body = {k:v for k,v in commit.items() if k != 'signature'}
        self.assertEqual(commit['commit_id'], typed('realm_commit', {k:v for k,v in body.items() if k != 'commit_id'}))
        proof = commit['signature']
        self.assertEqual(proof['signed_digest'], digest(body))
        self.assertNotEqual(proof['signed_digest'], digest(dict(body, governance_generation='2')))
        decode = lambda s: base64.urlsafe_b64decode(s + '==')
        governor = Ed25519PublicKey.from_public_bytes(decode(case['source_governor_public_key']))
        governor.verify(decode(proof['signature']), b'ak.realm_commit_signature.v1\n' +
                        jcs({k:v for k,v in proof.items() if k != 'signature'}))
        signer = fact['executor_signer_fact']
        self.assertEqual(signer['event_id'], event['event_id'])
        self.assertEqual(signer['actor'], event['executed_by'])
        self.assertEqual(signer['accepted_at'], commit['committed_at'])
        proof = event['producer_proof']
        self.assertEqual(signer['verification_method'], proof['verification_method'])
        content = {k:v for k,v in event.items() if k not in ('producer_proof','event_id')}
        self.assertEqual(proof['event_digest'], digest(content))
        binding = dict(context='ak.event_proof.v1', event_digest=digest(content), actor_id=event['actor_id'],
                       verification_method=proof['verification_method'], created_at=proof['created_at'])
        header, _, signature = proof['jws'].split('.')
        encoded = base64.urlsafe_b64encode(jcs(binding)).rstrip(b'=')
        signed = header.encode() + b'.' + encoded
        executor = Ed25519PublicKey.from_public_bytes(decode(signer['public_key_base64url']))
        executor.verify(decode(signature), signed)
        with self.assertRaises(InvalidSignature):
            governor.verify(decode(signature), signed)

    def test_new_request_after_bootstrap(self):
        for case in self.vector['bootstrap_retry_cases']:
            with self.subTest(case=case):
                delay = max(60000 * 2 ** (case.get('consecutive_zero_results', 1) - 1),
                            case.get('server_retry_after_ms', 0))
                elapsed = case['elapsed_ms']
                remaining = case.get('reservation_remaining_at_failure_ms')
                self.assertEqual(case['new_number'],
                                 case['state'] == 'verified_zero' and elapsed >= delay
                                 and (remaining is None or elapsed < remaining))

    def test_compensation_client_resolutions(self):
        from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
        from tools.recovery_commit_kat import typed
        case = fixture('mls-roster-authority')['compensation_replica']
        cases = case['client_results']
        decode = lambda value: base64.urlsafe_b64decode(value + '==')
        for kind, item in [('account_device', cases['device_committed_event']),
                           ('service', case['replica']['committed_event'])]:
            with self.subTest(kind=kind):
                answer = cases[kind]
                defn = 'compensation_' + kind + '_signer_key_resolution'
                self.assertTrue(self.accepts('signer-key-operations', defn, answer))
                other = 'service' if kind == 'account_device' else 'account_device'
                self.assertFalse(self.accepts('signer-key-operations', defn, cases[other]))
                for field in ('nonce', 'join_commit_ref', 'delegation', 'terminal_certificate'):
                    self.assertFalse(self.accepts('signer-key-operations', defn, dict(answer, **{field: 'private'})))
                c = item['source_commit']
                event = item['event_submission']['event']
                sel = answer['selector']
                self.assertEqual(sel['committed_event_ref'], dict(event_id=event['event_id'], **{
                    k: c[k] for k in ('commit_id','stream_ref','stream_position')}))
                self.assertEqual(event['executed_by'], sel['actor'])
                ex = dict(event_id=event['event_id'], actor=sel['actor'],
                          verification_method=sel['verification_method'], accepted_at=answer['accepted_at'])
                if kind == 'account_device':
                    ex.update(device_id=sel['device_id'], key=answer['key'])
                    self.assertLess(ex['accepted_at'], c['committed_at'])
                else:
                    ex.update(answer['key'])
                    self.assertEqual(ex['accepted_at'], c['committed_at'])
                fact = dict(compensation_basis_digest=answer['compensation_basis_digest'], executor_signer_fact=ex)
                self.assertEqual(c['producer_signer_fact_digest'], digest(fact))
                self.assertNotEqual(c['producer_signer_fact_digest'], digest(ex))
                if kind == 'account_device':
                    wrong = dict(fact, executor_signer_fact=dict(ex, accepted_at=c['committed_at']))
                    self.assertNotEqual(c['producer_signer_fact_digest'], digest(wrong))
                public = Ed25519PublicKey.from_public_bytes(decode(answer['key']['public_key_base64url']))
                proof = event['producer_proof']
                content = {k:v for k,v in event.items() if k not in ('event_id','producer_proof')}
                self.assertEqual(typed('event',content), c['event_ref'])
                self.assertEqual(digest(content), proof['event_digest'])
                transcript = dict(context='ak.event_proof.v1',event_digest=digest(content),actor_id=event['actor_id'],
                                  verification_method=sel['verification_method'],created_at=proof['created_at'])
                header, _, sig = proof['jws'].split('.')
                public.verify(decode(sig), header.encode()+b'.'+base64.urlsafe_b64encode(jcs(transcript)).rstrip(b'='))
                gov = Ed25519PublicKey.from_public_bytes(decode(case['source_governor_public_key']))
                signed = c['signature']
                self.assertEqual(c['commit_id'], typed('realm_commit',{k:v for k,v in c.items() if k not in ('commit_id','signature')}))
                self.assertEqual(signed['signed_digest'], digest({k:v for k,v in c.items() if k != 'signature'}))
                gov.verify(decode(signed['signature']), b'ak.realm_commit_signature.v1\n'+jcs({k:v for k,v in signed.items() if k!='signature'}))
