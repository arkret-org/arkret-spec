"""Verify link proof KATs, closed secret boundaries and complete IVS withdrawal."""
from __future__ import annotations

import base64
import copy
import hashlib
import json
from pathlib import Path

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey, Ed25519PublicKey
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat
from jsonschema import Draft202012Validator
from referencing import Registry, Resource

ROOT=Path(__file__).resolve().parents[1]
ART=ROOT/'spec/v1/artifacts'
PREFIX='ak.realm_invite_link.'

def read(path):return json.loads(path.read_text(encoding='utf-8'))
def jcs(value):return json.dumps(value,ensure_ascii=False,sort_keys=True,separators=(',',':')).encode()
def b64(value):return base64.urlsafe_b64encode(value).decode().rstrip('=')
def decode(value):
    raw=base64.urlsafe_b64decode(value+'='*((-len(value))%4))
    assert b64(raw)==value,'noncanonical base64url'
    return raw

def sha256(value):
    return 'sha256:' + hashlib.sha256(jcs(value)).hexdigest()


def verify_binding(proof, public_key, binding):
    header, empty, signature = proof['jws'].split('.')
    assert decode(header) == jcs({'alg': 'Ed25519'}) and empty == ''
    public_key.verify(decode(signature), (header + '.' + b64(jcs(binding))).encode())


def matches_claim_gate(policy, event, gates):
    rule, = policy['gates']
    return (len(gates) == 1 and gates[0]['gate_id'] == rule['gate_id']
            and gates[0]['kind'] == rule['kind'] and gates[0]['realm_id'] == event['realm_id']
            and gates[0]['policy_digest'] == sha256(policy)
            and gates[0]['applicant_actor_id'] == event['actor_id']
            and gates[0]['issuer_id'] in rule['trusted_issuer_ids']
            and set(rule['required_claims']) <= set(gates[0]['claims']))


def check_restricted_acceptance(case, registry, link_key):
    event = case['event']
    payload = event['payload']
    validator = Draft202012Validator(
        {'$ref': 'https://arkret.org/v1/schemas/realm-invite-link.schema.json#/$defs/accept_payload'},
        registry=registry)
    validator.validate(payload)
    for proofs in (None, [{}], payload['gate_proofs'] * 17):
        assert not validator.is_valid(dict(payload, gate_proofs=proofs))
    validator.validate({k: v for k, v in payload.items() if k != 'gate_proofs'})

    link_binding = {k: payload[k] for k in ('realm_invite_link_id', 'request_id', 'subject_account_id')}
    link_binding.update(realm_id=event['realm_id'], audience='arkret.realm_invite_link.accept')
    link_bytes = b'ak.realm_invite_link.accept_proof.v1\n' + jcs(link_binding)
    assert 'sha256:' + hashlib.sha256(link_bytes).hexdigest() == payload['link_proof']['transcript_digest']
    link_key.verify(decode(payload['link_proof']['signature']), link_bytes)

    gate, = payload['gate_proofs']
    rule, = case['policy']['gates']
    assert gate['gate_id'] == rule['gate_id'] and gate['kind'] == rule['kind']
    assert set(rule['required_claims']) <= set(gate['claims'])
    assert gate['issuer_id'] in rule['trusted_issuer_ids']
    assert gate['policy_digest'] == sha256(case['policy']) and gate['realm_id'] == event['realm_id']
    assert gate['applicant_actor_id'] == event['actor_id'] == dict(kind='account', account_id=payload['subject_account_id'])
    variants = {
        'original': [gate], 'missing': [], 'duplicate_gate_id': [gate, gate],
        'wrong_realm': [dict(gate, realm_id='ak:realm:' + 'B' * 44)],
        'wrong_applicant_station': [dict(gate, applicant_actor_id=dict(
            kind='account', account_id=dict(payload['subject_account_id'], station_id=gate['issuer_id'])))],
        'wrong_policy': [dict(gate, policy_digest=sha256({}))],
        'wrong_issuer': [dict(gate, issuer_id=payload['subject_account_id']['principal_id'])],
        'missing_claim': [dict(gate, claims=['guest'])],
    }
    assert set(variants) == {c['mutation'] for c in case['binding_cases']}
    for item in case['binding_cases']:
        assert matches_claim_gate(case['policy'], event, variants[item['mutation']]) == item['valid']
    proof, = gate['proofs']
    assert proof['verification_method'] == case['issuer_verification_method']
    assert proof['payload_digest'] == sha256({k: v for k, v in gate.items() if k != 'proofs'})
    gate_binding = {k: gate[k] for k in ('gate_id', 'realm_id', 'applicant_actor_id', 'policy_digest')}
    gate_binding.update(context='ak.join_gate_proof.v1', **{k: proof[k] for k in
                        ('payload_digest', 'verification_method', 'created_at')})
    verify_binding(proof, Ed25519PublicKey.from_public_bytes(decode(case['issuer_public_key'])), gate_binding)

    body = {k: v for k, v in event.items() if k not in ('event_id', 'producer_proof')}
    digest = hashlib.sha256(jcs(body)).digest()
    assert event['event_id'] == 'ak:event:' + b64(bytes([1]) + digest)
    producer = event['producer_proof']
    assert producer['event_digest'] == 'sha256:' + digest.hex()
    event_binding = {k: producer[k] for k in ('event_digest', 'created_at', 'verification_method')}
    event_binding.update(context='ak.event_proof.v1', actor_id=event['actor_id'])
    verify_binding(producer, Ed25519PublicKey.from_public_bytes(decode(case['applicant_public_key'])), event_binding)
    assert sha256(event) == case['reservation_event_digest']
    changed = copy.deepcopy(event)
    del changed['payload']['gate_proofs']
    assert sha256(changed) != case['reservation_event_digest']

    directed = case['directed_event']
    directed_validator = Draft202012Validator(
        {'$ref': 'https://arkret.org/v1/schemas/event-payload.schema.json#/$defs/invite_accept_payload'},
        registry=registry)
    directed_validator.validate(directed['payload'])
    assert directed['payload']['gate_proofs'] == payload['gate_proofs']
    assert directed['payload']['invitee_account_id'] == event['actor_id']['account_id']
    assert matches_claim_gate(case['policy'], directed, directed['payload']['gate_proofs'])
    assert not directed_validator.is_valid(dict(directed['payload'], gate_proofs=None))
    directed_body = {k: v for k, v in directed.items() if k not in ('event_id', 'producer_proof')}
    directed_proof = directed['producer_proof']
    directed_hash = hashlib.sha256(jcs(directed_body)).digest()
    assert directed['event_id'] == 'ak:event:' + b64(bytes([1]) + directed_hash)
    assert directed_proof['event_digest'] == 'sha256:' + directed_hash.hex()
    fields = {k: directed_proof[k] for k in ('event_digest', 'created_at', 'verification_method')}
    verify_binding(directed_proof, Ed25519PublicKey.from_public_bytes(decode(case['applicant_public_key'])),
                   dict(context='ak.event_proof.v1', actor_id=directed['actor_id'], **fields))

    for cut in case['cuts']:
        used = cut['prior_uses']
        admitted = cut['replay']
        if not admitted and cut['claim_check'] == 'valid' and cut['member_check'] == 'valid' and used < 1:
            used += 1
            admitted = True
        assert (admitted, used) == (cut['expected_join'], cut['expected_uses']), cut['name']


def check_invitation_membership(case):
    def eligible(event, rule, state):
        actor = event['actor_id']
        realm = event['realm_id']
        row_actor = copy.deepcopy(actor)
        row_realm = realm
        if state == 'foreign_account':
            row_actor['account_id']['station_id'] = case['issuer_verification_method']
        if state == 'foreign_realm':
            row_realm = 'other'
        rows = {}
        if state != 'uncommitted':
            rows[(row_realm, jcs(row_actor))] = state if state in ('leave', 'ban') else 'knock'
        current = rows.get((realm, jcs(actor)), 'leave')
        required = 'knock' if rule == 'knock_restricted' else 'leave'
        return current == required and state not in ('revoked', 'proof_no_longer_valid')

    assert case['directed_event']['payload']['previous_state'] == 'pending'
    for event in (case['event'], case['directed_event']):
        link = event['kind'] == PREFIX + 'accept'
        for row in case['membership_cases']:
            grant = eligible(event, row['rule'], row['grant_cut'])
            assert grant == row['expected_grant'], row['name']
            accepted = {}
            uses = set()
            writes = []

            def submit(state):
                key = sha256(event)
                if key in accepted:
                    return 'restore'
                if not grant or not eligible(event, row['rule'], state):
                    return 'reject'
                accepted[key] = event['event_id']
                writes.append('join')
                if link:
                    uses.add(jcs(event['actor_id']))
                else:
                    writes.extend(('accepted', 'release_slot'))
                return 'accept'

            if row['expected_result'] == 'restore':
                assert submit(row['grant_cut']) == 'accept'
            assert submit(row['member_cut']) == row['expected_result'], row['name']
            success = row['expected_result'] != 'reject'
            assert writes == ((['join'] if link else ['join', 'accepted', 'release_slot']) if success else [])
            assert len(uses) == int(link and success)


def main():
    fixture=read(ART/'fixtures/realm-invite-link-proof-kat-fixture.json')
    schemas={p.name:read(p) for p in (ART/'schemas').glob('*.json')}
    resources=Registry().with_resources((v['$id'],Resource.from_contents(v)) for v in schemas.values() if '$id' in v)
    proof_schema={'$ref':'https://arkret.org/v1/schemas/realm-invite-link.schema.json#/$defs/proof'}
    proof_validator=Draft202012Validator(proof_schema,registry=resources)
    token_validator=Draft202012Validator(schemas['realm-invite-link-token.schema.json'],registry=resources)
    link_defs=schemas['realm-invite-link.schema.json']['$defs']
    for name,field,legacy in [
        ('limits','max_use_count_per_link','max_uses_per_link'),
        ('create_payload','max_use_count','max_uses'),
        ('definition_value','max_use_count','max_uses'),
        ('view','max_use_count','max_uses'),
    ]:
        shape=link_defs[name]
        assert field in shape['required'] and legacy not in shape['properties']
        assert shape['properties'][field]['x-arkret-member-role']=='count'
    projection=next(r for r in read(ART/'registry/contract-registry.json')['event_kind_registry']['event_kinds']
                    if r['event_kind']==PREFIX+'create')['state_writes'][0]['state_projection']['value_projection']['members']
    assert {'name':'max_use_count','field':'payload.max_use_count'} in projection
    payload={
        'public_key':fixture['public_key'],
        'expires_at':'2026-09-13T00:00:00.000Z',
        'max_use_count':1,
    }
    create_validator=Draft202012Validator({'$ref':schemas['realm-invite-link.schema.json']['$id']+'#/$defs/create_payload'},registry=resources)
    create_validator.validate(payload)
    for changed in [
        {**{k:v for k,v in payload.items() if k!='max_use_count'},'max_uses':1},
        {**payload,'max_uses':1},
        {**payload,'max_use_count':0},
        {**payload,'max_use_count':None},
    ]:
        assert list(create_validator.iter_errors(changed)),'create accepted old, duplicate or invalid count field'
    limits_validator=Draft202012Validator({'$ref':schemas['realm-invite-link.schema.json']['$id']+'#/$defs/limits'},registry=resources)
    limits={'max_lifetime_seconds':2592000,'max_use_count_per_link':1000}
    limits_validator.validate(limits)
    for changed in [
        {'max_lifetime_seconds':2592000,'max_uses_per_link':1000},
        {**limits,'max_uses_per_link':1000},
    ]:
        assert list(limits_validator.iter_errors(changed)),'limits accepted old or duplicate count field'
    view={
        'realm_invite_link_id':fixture['accepted_proof_cases'][0]['binding']['realm_invite_link_id'],
        'realm_id':fixture['accepted_proof_cases'][0]['binding']['realm_id'],
        'inviter_account_id':fixture['accepted_proof_cases'][0]['binding']['subject_account_id'],
        'expires_at':payload['expires_at'],
        'max_use_count':1,
        'use_count':0,
        'status':'active',
        'create_event_id':fixture['accepted_proof_cases'][0]['binding']['realm_invite_link_id'].replace('ak:realm_invite_link:','ak:event:'),
        'evaluated_at':'2026-09-12T00:00:00.000Z',
    }
    view_validator=Draft202012Validator({'$ref':schemas['realm-invite-link.schema.json']['$id']+'#/$defs/view'},registry=resources)
    view_validator.validate(view)
    for changed in [
        {**{k:v for k,v in view.items() if k!='evaluated_at'},'as_of':view['evaluated_at']},
        {**view,'as_of':view['evaluated_at']},
    ]:
        assert list(view_validator.iter_errors(changed)),'view accepted old or duplicate instant field'
    key=Ed25519PrivateKey.from_private_bytes(decode(fixture['private_key_seed']))
    public=Ed25519PublicKey.from_public_bytes(decode(fixture['public_key']))
    assert b64(key.public_key().public_bytes(Encoding.Raw,PublicFormat.Raw))==fixture['public_key']
    check_restricted_acceptance(fixture["restricted_link_acceptance"], resources, public)
    check_invitation_membership(fixture["restricted_link_acceptance"])
    bindings=[]
    for case in fixture['accepted_proof_cases']:
        body=case['binding'];proof=case['proof'];bindings.append(body)
        data=case['context'].encode()+b'\n'+jcs(body)
        assert data.decode()==case['signing_bytes_utf8']
        assert proof['transcript_digest']=='sha256:'+hashlib.sha256(data).hexdigest()
        assert b64(key.sign(data))==proof['signature']
        proof_validator.validate(proof);public.verify(decode(proof['signature']),data)
        for path in ['realm_id','realm_invite_link_id','request_id','audience','principal_id','station_id']:
            changed=copy.deepcopy(body)
            target=changed['subject_account_id'] if path in {'principal_id','station_id'} else changed
            target[path]+='x'
            try:public.verify(decode(proof['signature']),case['context'].encode()+b'\n'+jcs(changed))
            except InvalidSignature:pass
            else:raise AssertionError('proof accepted changed '+path)
        changed=copy.deepcopy(proof);changed['unexpected']=True
        assert list(proof_validator.iter_errors(changed)),'proof admits unknown fields'
        changed=copy.deepcopy(proof);changed['signature']+='='
        assert list(proof_validator.iter_errors(changed)),'proof admits padded encoding'
    assert bindings[0]['audience']!=bindings[1]['audience']
    accept,preview=fixture['accepted_proof_cases']
    try:public.verify(decode(accept['proof']['signature']),preview['signing_bytes_utf8'].encode())
    except InvalidSignature:pass
    else:raise AssertionError('accept proof became preview proof')
    token=fixture['token'];token_validator.validate(token)
    changed=copy.deepcopy(token);changed['unexpected']=True
    assert list(token_validator.iter_errors(changed)),'token admits unknown fields'
    changed=copy.deepcopy(token);changed['secret_seed']+='='
    assert list(token_validator.iter_errors(changed)),'token admits padded seed'
    # This declared client fragment must have no network, Event or current consumer.
    needle='realm-invite-link-token.schema.json'
    for name,document in schemas.items():
        if name!=needle:assert needle not in json.dumps(document),f'private credential referenced by {name}'
    openapi=(ART/'openapi/arkret-service-api.openapi.yaml').read_text(encoding='utf-8')
    assert needle not in openapi,'private credential exposed by OpenAPI'
    contract=read(ART/'registry/contract-registry.json')
    events={r['event_kind']:r for r in contract['event_kind_registry']['event_kinds']}
    operations=contract['operation_registry']['operations']
    assert not any('third_party_invite' in row['operation_id'] for row in operations)
    assert 'ak.invite.claim' not in events and 'ak.invite.third_party' not in events
    for suffix in ['create','revoke','accept']:
        row=events[PREFIX+suffix]
        assert row['effect_ownership']=={'kind':'typed_state_writer'}
        assert 'realm-invite-link.schema.json' in row['payload_schema_ref']
    assert {w['state_family'] for w in events[PREFIX+'accept']['state_writes']}=={'realm_invite_link_use','member_state'}
    assert contract['event_kind_registry']['transition_contracts']['invite_lifecycle']['states']==['pending','accepted','rejected','revoked','expired']
    for family in ['definition','lifecycle','use']:
        assert 'current_realm_invite_link_'+family in schemas['current-state.schema.json']['$defs']
    assert not (ROOT/'spec/v1/zh/sync/third-party-invites.md').exists()
    print('Realm invite link contract: two purpose KATs, exact account binding, closed private fragment and retired IVS surface verified; native admission is a separate gate')
    return 0

if __name__=='__main__':raise SystemExit(main())
