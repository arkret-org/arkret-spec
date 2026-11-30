"""Verify the ordinary first-join allocation KAT independently of a directory read."""
from copy import deepcopy
from datetime import datetime, timedelta
import hashlib
import unittest

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
from jsonschema import Draft202012Validator
import base64

from tools.generate_mimi_key_material_fixture import digest, jcs
from tools.test_mls_join_finality_contract import fixture, verifier_key


def decode(value):
    return base64.urlsafe_b64decode(value + '===')


def verify(obj, public, domain, unsigned=None):
    if obj['signature']['kid'] != public['verification_method']:
        return False
    if unsigned is None:
        unsigned = {k: v for k, v in obj.items() if k != 'signature'}
    try:
        Ed25519PublicKey.from_public_bytes(decode(public['public_key_base64url'])).verify(
            decode(obj['signature']['signature']), domain.encode() + b'\n' + jcs(unsigned))
        return True
    except InvalidSignature:
        return False


def verify_claim(query):
    claim = query['claim']
    ev = claim['first_join_evidence']
    res, consent = ev['reservation'], ev['consent']
    unsigned = {k:v for k,v in claim.items() if k not in ('first_join_evidence','service_binding','requester_authorization')}
    fields = {k:v for k,v in unsigned.items() if k != 'first_join_evidence_digest'}
    auth = claim['requester_authorization']
    binding = claim['service_binding']
    target = res['target']
    committer = res['committer']
    transcript = dict(authorization={k:v for k,v in auth.items() if k not in ('kind','signature')},
                      request=unsigned, service_binding=binding)
    return all((
        verify(res, TARGET, 'ak.mls_join_reservation.v1'),
        verify(consent, TARGET, 'ak.mls_first_join_claim_consent.v1'),
        verify(auth, COMMITTER, 'ak.peer-keypackage-claim-authorization-v1', transcript),
        consent['reservation_digest'] == digest(res),
        consent['claim_fields_digest'] == digest(dict(request=fields,service_binding=binding)),
        consent['claim_request_id'] == claim['claim_request_id'],
        claim['first_join_evidence_digest'] == digest(ev),
        res['join_event_ref'] == ev['event']['event_id'],
        res['join_event_envelope_digest'] == digest(ev['event']),
        res['realm_id'] == claim['intended_realm_id'],
        res['mls_group_id'] == claim['mls_group_id'],
        res['effective_scope'] == claim['effective_scope'],
        res['issuer_station_id'] == binding['source_id'] == committer['actor_id']['account_id']['station_id'],
        target['actor_id']['account_id'] == claim['target_account_id'],
        claim['target_device_ids'] == [target['endpoint']['device_id']],
        binding['destination_id'] == claim['target_account_id']['station_id'],
        committer['actor_id']['account_id'] == claim['requester_account_id'],
        auth['device_authorize_event_id'] == committer['authorization_event_ref'],
    ))


def valid_grant(query, grant, now):
    checked, expires = (datetime.fromisoformat(grant[k]) for k in ('checked_at','expires_at'))
    return (verify(grant, GOVERNOR, 'ak.mls_first_join_claim_grant.v1')
            and grant['issuer_station_id'] == 'ak:did_core:web:station.example'
            and grant['request_id'] == query['request_id'] and grant['request_digest'] == digest(query['claim'])
            and checked <= now < expires <= min(checked + timedelta(seconds=30),
                datetime.fromisoformat(query['claim']['expires_at']),
                datetime.fromisoformat(query['claim']['first_join_evidence']['reservation']['expires_at'])))


TARGET = verifier_key('did:webvh:z6mkkatordinary:target.example#ak:device:01904100-0000-7000-8000-00000000aa11', bytes(range(32)))
COMMITTER = verifier_key('did:webvh:z6mkfixture:alice.example#ak:device:0196419b-0000-7000-8000-000000000001', bytes([2])*32)
GOVERNOR = verifier_key('did:web:station.example#service-1', bytes([5])*32)
HOME = verifier_key('did:webvh:z6mkfixturestationa:station.example#service-1', bytes(range(32,64)))


class FirstJoinClaimTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from tools.test_mls_join_finality_contract import AdmissionAndFinalityTests
        AdmissionAndFinalityTests.setUpClass()
        cls.registry = AdmissionAndFinalityTests.registry

    def setUp(self):
        self.v = fixture('mls-roster-authority')['first_join_allocation']
        self.query = self.v['governor_query']
        self.claim = self.query['claim']

    def schema(self, name, body):
        ref = 'https://arkret.org/v1/schemas/keypackage-operations.schema.json#/$defs/' + name
        return Draft202012Validator({'$ref':ref},registry=self.registry).is_valid(body)

    def test_positive_and_exact_grant_time(self):
        grant = self.v['governor_response']['grant']
        self.assertTrue(self.schema('mls_first_join_claim_request_body',self.query))
        self.assertTrue(self.schema('mls_first_join_claim_response_body',self.v['governor_response']))
        self.assertTrue(verify_claim(self.query))
        self.assertTrue(valid_grant(self.query, grant, datetime.fromisoformat(grant['checked_at'])))
        self.assertFalse(valid_grant(self.query, grant, datetime.fromisoformat(grant['expires_at'])))
        self.assertFalse(valid_grant(dict(self.query,request_id='other'),grant,datetime.fromisoformat(grant['checked_at'])))

    def test_closed_branch_cannot_be_used_for_rejoin_or_multiple_devices(self):
        for change in ({'target_device_ids':self.claim['target_device_ids']*2},
                       {'target_membership_commit_id':None},{'last_resort_allowed':True},
                       {'claim_purpose':'direct_conversation'}, {'first_join_evidence':None}):
            with self.subTest(change=change):
                self.assertFalse(self.schema('keypackages_claim_request_body',dict(self.claim,**change)))
        for field in ('first_join_evidence','first_join_evidence_digest'):
            other = deepcopy(self.claim)
            del other[field]
            self.assertFalse(self.schema('keypackages_claim_request_body',other))

    def test_consent_cannot_be_moved_to_another_request_or_package_selector(self):
        for key, value in [('claim_request_id','AAAAAAAAAAAAAAAAAAAAAg'),('target_keypackage_ref','different')]:
            with self.subTest(key=key):
                self.assertFalse(verify_claim(dict(self.query,claim=dict(self.claim,**{key:value}))))
        self.claim['first_join_evidence']['event']['event_id'] = self.claim['requester_authorization']['device_authorize_event_id']
        self.assertFalse(verify_claim(self.query))

    def test_issue_verifies_private_claim_and_actual_keypackage_without_directory_rows(self):
        out = self.v['claim_outcome']
        record, = out['claims']
        receipt = out['claim_receipt']
        self.assertTrue(verify(receipt,HOME,'ak.peer-keypackage-claim-receipt-v1'))
        self.assertEqual(receipt['claims_digest'],digest([record]))
        self.assertEqual(receipt['request_digest'],digest(self.claim))
        self.assertNotIn('first_join_evidence',receipt['request'])
        self.assertEqual(receipt['request']['first_join_evidence_digest'],self.claim['first_join_evidence_digest'])
        proof = record['claim_attestation']
        self.assertTrue(verify(proof,HOME,'ak.keypackage_claim_attestation.v1'))
        self.assertEqual(proof['request_digest'],receipt['request_digest'])
        self.assertEqual(proof['claim_request_id'],receipt['claim_request_id'])
        target = self.claim['first_join_evidence']['reservation']['target']
        self.assertEqual(proof['authorization_event_ref'],target['authorization_event_ref'])
        self.assertEqual(proof['endpoint'],target['endpoint'])
        lookup = self.v['issue_lookup']
        result = lookup['response']
        checked = result['reservation_check']
        self.assertEqual(lookup['request']['relationship_basis']['reservation'],self.claim['first_join_evidence']['reservation'])
        self.assertTrue(verify(checked,HOME,'ak.mls_join_device_check.v1'))
        self.assertEqual(checked['request_digest'], digest(lookup['request']))
        self.assertEqual(result['device_keys'],[])
        kat, *_ = fixture('mls-keypackage-endpoint-kat')['cases']
        self.assertEqual(record['keypackage'],kat['keypackage'])
        actual = decode(record['keypackage'])
        self.assertEqual(proof['keypackage_ref'],'sha256:'+hashlib.sha256(actual).hexdigest())
        self.assertNotEqual(proof['keypackage_ref'],'sha256:'+hashlib.sha256(actual+b'!').hexdigest())
        self.assertEqual(checked['public_key_base64url'],kat['leaf_signature_key'])
        self.assertEqual(proof['leaf_signature_key_base64url'],checked['public_key_base64url'])
        issued = self.v['issued_receipt']
        issuer_key = verifier_key('did:webvh:z6mkfixturepsexample:source.example#service', bytes([3])*32)
        self.assertEqual(issued['commitment']['claim_attestation'],proof)
        self.assertEqual(issued['commitment']['reservation'], self.claim['first_join_evidence']['reservation'])
        self.assertTrue(verify(issued['commitment'],COMMITTER,'ak.mls_join_commitment.v1'))
        self.assertTrue(verify(issued,issuer_key,'ak.mls_join_admission_receipt.v1'))

    def test_decision_cuts_and_unique_allocation(self):
        # Reference decisions on the three independent cuts. Production atomicity
        # and recovery are exercised by the separate three-process suite.
        for case in self.v['decision_cases']:
            with self.subTest(case=case['name']):
                invitation, device = True, True
                grant, joined = False, False
                ledger = {}
                query = self.query
                admission = self.claim['first_join_evidence']['reservation']['admission_id']
                slot = self.claim['service_binding']['source_id'], admission
                for step in case['steps']:
                    if step == 'revoke_invite':
                        invitation = False
                    elif step == 'rotate_device':
                        device = False
                    elif step == 'query':
                        grant = invitation and verify_claim(query)
                    elif step in ('claim','replay','other_nonce'):
                        request = deepcopy(query['claim'])
                        if step == 'other_nonce':
                            request['claim_request_id'] = 'AAAAAAAAAAAAAAAAAAAAAg'
                        request_hash = digest(request)
                        if slot in ledger:
                            self.assertEqual(ledger[slot] == request_hash, step == 'replay')
                        elif device and grant and verify_claim(dict(query,claim=request)):
                            ledger[slot] = request_hash
                    elif step == 'restart':
                        ledger = dict(ledger)
                    elif step == 'admit':
                        joined = invitation and device and slot in ledger
                    else:
                        self.fail(step)
                self.assertEqual((grant,len(ledger),joined),(case['grant'],case['allocated'],case['joined']))

    def checked_assertion(self, assertion, nonce):
        reservation = self.claim['first_join_evidence']['reservation']
        ref = 'https://arkret.org/v1/schemas/realm-authority-bundle.schema.json#/$defs/current_assertion'
        self.assertTrue(Draft202012Validator({'$ref': ref}, registry=self.registry).is_valid(assertion))
        self.assertEqual(assertion['nonce'], nonce)
        self.assertEqual(assertion['realm_id'], reservation['realm_id'])
        self.assertEqual(assertion['current_generation'], reservation['governance_generation'])
        self.assertEqual(assertion['current_service_id'], self.v['governor_response']['grant']['issuer_station_id'])
        signature = assertion['signature']
        self.assertEqual(signature['context'], 'ak.realm_authority_current_assertion_signature.v1')
        self.assertEqual(signature['verification_method'], GOVERNOR['verification_method'])
        self.assertEqual(signature['signed_digest'], digest({k:v for k,v in assertion.items() if k != 'signature'}))
        envelope = {k:v for k,v in signature.items() if k != 'signature'}
        Ed25519PublicKey.from_public_bytes(decode(GOVERNOR['public_key_base64url'])).verify(
            decode(signature['signature']), signature['context'].encode() + b'\n' + jcs(envelope))
        return datetime.fromisoformat(assertion['expires_at'])

    def test_first_allocation_uses_both_exclusive_deadlines_at_cas(self):
        cuts = self.v['allocation_deadlines']
        grant = self.v['governor_response']['grant']
        for case in cuts['cases']:
            with self.subTest(case=case['name']):
                label = case['assertion']
                assertion = cuts['assertions'][label]
                nonce = base64.urlsafe_b64encode(bytes([{'short': 1, 'long': 2}[label]]) * 32).decode().rstrip('=')
                expires = self.checked_assertion(assertion, nonce)
                now = datetime.fromisoformat(case['cas_at'])
                self.assertEqual(int(valid_grant(self.query, grant, now) and now < expires), case['allocated'])

    def test_refresh_is_bound_to_new_query_and_original_claim(self):
        cuts = self.v['allocation_deadlines']
        grant = cuts['refreshed_grant']
        now = datetime.fromisoformat(grant['checked_at'])
        old_grant = self.v['governor_response']['grant']
        fresh_query = dict(self.query, request_id=grant['request_id'])
        self.assertNotEqual(fresh_query['request_id'], self.query['request_id'])
        self.assertFalse(valid_grant(self.query, grant, now))
        self.assertFalse(valid_grant(fresh_query, old_grant, now))
        self.assertLessEqual(datetime.fromisoformat(cuts['assertions']['short']['expires_at']), now)
        self.assertTrue(valid_grant(fresh_query, grant, now))
        self.assertLess(now, datetime.fromisoformat(cuts['assertions']['long']['expires_at']))
        self.assertEqual(grant['request_digest'], old_grant['request_digest'])
        ledger = {}
        originals = {'original': (self.query, old_grant), 'refresh': (fresh_query, grant)}
        for step in cuts['retry_sequence']:
            query, signed = originals[step['query']]
            claim = query['claim']
            slot = (claim['service_binding']['source_id'], claim['claim_request_id'])
            now = datetime.fromisoformat(step['at'])
            if slot in ledger:
                self.assertEqual(ledger[slot], (digest(claim), jcs(self.v['claim_outcome'])))
                decision = 'original'
            else:
                label = step['assertion']
                nonce = base64.urlsafe_b64encode(bytes([{'short': 1, 'refresh': 3}[label]]) * 32).decode().rstrip('=')
                expiry = self.checked_assertion(cuts['assertions'][label], nonce)
                if valid_grant(query, signed, now) and now < expiry:
                    ledger[slot] = (digest(claim), jcs(self.v['claim_outcome']))
                    decision = 'allocated'
                else:
                    decision = 'expired'
            self.assertEqual((decision, len(ledger)), (step['result'], step['allocations']))
