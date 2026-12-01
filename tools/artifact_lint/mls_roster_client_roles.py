"""Pin the roster role split and execute original signature/key binding vectors."""

from __future__ import annotations

import base64
import copy
import json

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

from .core import ARTIFACTS, Lint, load_json

try:
    from ..mls_scope import verify_claim_scope
except ImportError:
    from mls_scope import verify_claim_scope


def signing_bytes(value: dict, domain: str) -> bytes:
    unsigned = {key: item for key, item in value.items() if key != "signature"}
    return domain.encode() + json.dumps(
        unsigned, ensure_ascii=False, sort_keys=True, separators=(",", ":")
    ).encode()


def verify_signature(value: dict, key: dict, domain: str) -> bool:
    if value["signature"]["kid"] != key["verification_method"]:
        return False
    try:
        public = base64.urlsafe_b64decode(key["public_key_base64url"] + "=")
        signature = base64.urlsafe_b64decode(value["signature"]["signature"] + "==")
        Ed25519PublicKey.from_public_bytes(public).verify(signature, signing_bytes(value, domain))
        return True
    except (InvalidSignature, ValueError):
        return False


def check_mls_roster_client_roles(lint: Lint) -> None:
    path = ARTIFACTS / "registry/contract-registry.json"
    contract = load_json(lint, path)
    boundary = contract["did_evidence_boundary_registry"]
    rules = boundary.get("mls_roster_verification_contract", {})
    roles = rules.get("roles", {})
    client = roles.get("ordinary_client", {})
    if client.get("method_history_verifier") is not False or client.get("live_did_discovery") is not False:
        lint.fail(path, "ordinary MLS client must have neither method history nor live discovery")
    required = {"recipient_claim_attestation_signature", "roster_claim_id_uniqueness", "rfc9420_credential_leaf_and_proposal_binding", "recovery_original_endpoint_signature_origin_binding_and_rfc_path_leaf"}
    if not required <= set(client.get("checks", [])):
        lint.fail(path, "ordinary client must independently verify claim attestation signature, claim_id uniqueness and RFC leaf")
    for role in ("account_station", "governance_station", "independent_auditor"):
        if roles.get(role, {}).get("method_history_verifier") is not True:
            lint.fail(path, f"{role} must verify native historical authority")
        if "recovery_origin_station_exact_native_history_and_original_source_signature" not in roles.get(role, {}).get("checks", []):
            lint.fail(path, f"{role} must independently verify the original recovery origin source")
    for name in ("self_result_portable", "network_from_retained_commit_signer", "historical_closure_is_current_route"):
        if rules.get(name) is not False:
            lint.fail(path, f"roster boundary cannot enable {name}")
    retained = next((row for row in boundary["boundaries"] if row["boundary_id"] == "mls_roster_retained_claim_issuer_history"), {})
    if retained.get("route_evidence") != "authorized inline frozen closure only; no network request":
        lint.fail(path, "retained roster closure must not authorize network discovery")
    operations = {row["operation_id"]: row for row in contract["operation_registry"]["operations"]}
    if "ak.peer.mls.command.attest_add.v1" in operations:
        lint.fail(path, "retired post-commit attest_add operation must not remain registered")
    for surface, definition in (("self", "self_roster_read_response_body"), ("peer", "roster_read_response_body")):
        operation = operations[f"ak.{surface}.mls.read.roster_authority.v1"]
        if operation["response_schema_ref"] != f"schemas/mls-roster-authority.schema.json#/$defs/{definition}":
            lint.fail(path, f"{surface} roster carrier must retain its role boundary")
    selector = rules.get("member_selector", {})
    if selector.get("genesis_source") != "own_station_same_authorized_cut_immutable_accepted_provenance" or selector.get("requires_client_prejoin_genesis_or_complete_current_baseline") is not False:
        lint.fail(path, "member roster must authorize before deriving immutable Genesis without a client baseline")
    for surface, definition in (("self", "mls_member_roster_authority_read_request_body"), ("peer", "mls_roster_authority_read_request_body")):
        if operations[f"ak.{surface}.mls.read.roster_authority.v1"]["request_schema_ref"] != f"schemas/mls-roster-authority.schema.json#/$defs/{definition}":
            lint.fail(path, f"{surface} roster selector must retain its role boundary")
    profile_path = ARTIFACTS / "profiles/conformance-profiles.json"
    profiles = load_json(lint, profile_path)["profile_requirements"]
    for profile, role in (("full_client", "ordinary_client"), ("e2ee_client", "ordinary_client"), ("station", "account_station")):
        row = profiles[f"ak.profile.{profile}.v1"]
        if row.get("mls_roster_verification") != roles.get(role):
            lint.fail(profile_path, f"{profile} must match canonical roster responsibilities")
        if "ak.vector.mls.roster_client_roles.v1" not in row.get("required_vectors", []):
            lint.fail(profile_path, f"{profile} must require roster role vectors")
    schema_path = ARTIFACTS / "schemas/mls-roster-authority.schema.json"
    definitions = load_json(lint, schema_path)["$defs"]
    for name, fields in (
        ("mls_member_roster_authority_read_request_body", ["realm_id", "effective_scope", "mls_group_id", "target_commit_event_ref", "target_epoch", "caller_actor_id", "cursor"]),
        ("roster_add_record", ["kind", "commit_event_ref", "commit_stream_position", "epoch", "consumed_proposal_ordinal", "sender_actor_id", "proposal_wire_base64url", "claim_attestation", "claim_issuer_resolution"]),
        ("self_roster_read_response_body", ["roster", "manifest_signing_key", "add_signing_keys", "recovery_signing_keys"]),
        ("roster_add_signing_keys", ["record_digest", "claim_attestation_signing_key"]),
        ("roster_signing_key", ["verification_method", "public_key_base64url"]),
        ("roster_recovery_signing_key", ["record_digest", "public_key_base64url"]),
        ("roster_recovery_record", ["kind", "commit_event", "covering_commit", "producer_signer_fact", "recovery_source", "base_group_info_ref", "base_ratchet_tree_ref"]),
    ):
        row = definitions.get(name, {})
        if row.get("required") != [field for field in fields if field not in {"cursor", "recovery_signing_keys"}] or list(row.get("properties", {})) != fields or row.get("additionalProperties") is not False:
            lint.fail(schema_path, f"{name} must retain its exact closed required key bindings")
    native_path = ARTIFACTS / "schemas/authority-commit-operations.schema.json"
    native = load_json(lint, native_path)["$defs"]
    agent = native.get("agent_runtime_historical_signer_fact", {})
    agent_fields = ["kind", "event_ref", "actor_id", "verification_method", "public_key_base64url", "authorization_event_ref", "accepted_at"]
    if agent.get("required") != agent_fields or list(agent.get("properties", {})) != agent_fields or agent.get("additionalProperties") is not False:
        lint.fail(native_path, "Agent recovery fact must retain its single native canonical owner and exact source")
    if {"$ref": "#/$defs/agent_runtime_historical_signer_fact"} not in native.get("historical_producer_signer_fact", {}).get("oneOf", []):
        lint.fail(native_path, "Agent fact must be a real committed native signer branch")
    recovery = definitions.get("roster_recovery_record", {})
    commit_rules = recovery.get("properties", {}).get("commit_event", {}).get("allOf", [])
    if len(commit_rules) != 2 or commit_rules[0].get("$ref") != "./event-envelope.schema.json" or commit_rules[1].get("properties", {}).get("payload", {}).get("required") != ["recovery_binding"]:
        lint.fail(schema_path, "recovery roster requires the complete original Event and recovery binding")
    if {"$ref": "#/$defs/roster_recovery_record"} not in definitions.get("roster_record", {}).get("oneOf", []):
        lint.fail(schema_path, "recovery roster branch cannot disappear")
    fixture_path = ARTIFACTS / "fixtures/mls-roster-client-roles-fixture.json"
    fixture = load_json(lint, fixture_path)
    required_cases = {
        "legal_cross_station_no_client_history", "original_times_key_rotation", "wrong_station_core",
        "wrong_service_role", "truncated_or_tampered_native_history", "unknown_method_version",
        "historically_revoked_assertion_method", "retained_commit_signer_discovery_without_source",
        "inline_history_as_current_endpoint", "remote_self_shaped_keys", "boolean_only_result",
        "ordinary_profile_forced_native_verifier", "original_claim_attestation_signature_missing",
        "duplicate_claim_id_across_roster_rejected", "rejoin_add_requires_matching_membership_commit",
        "leaf_credential_or_proposal_mismatch", "self_projection_over_response_limit",
        "missing_registered_governance_locator",
        "historical_add_after_leaf_expiry", "new_add_at_leaf_expiry", "historical_add_bad_package_signature",
    }
    names = {row["name"] for row in fixture["cases"]}
    if not required_cases <= names:
        lint.fail(fixture_path, "required native/role/network/MLS named-suite cases missing")
    kat = fixture["signature_binding_kat"]
    claim_attestation = kat["claim_attestation"]
    claim_receipt = kat["claim_receipt"]
    if (
        claim_attestation["issuer_station_id"] != claim_receipt["destination_id"]
        or claim_attestation["source_station_id"] != claim_receipt["source_id"]
        or claim_attestation["claim_request_id"] != claim_receipt["claim_request_id"]
        or claim_attestation["request_digest"] != claim_receipt["request_digest"]
        or claim_attestation["claimed_at"] != claim_receipt["claimed_at"]
        or claim_attestation.get("target_membership_commit_id") != claim_receipt["request"].get("target_membership_commit_id")
    ):
        lint.fail(fixture_path, "claim_attestation must bind the exact original claim receipt coordinates and target_membership_commit_id")
    try:
        verify_claim_scope(claim_receipt["request"])
        if claim_receipt["request"]["effective_scope"] != claim_attestation["effective_scope"]:
            raise ValueError("claim and claim_attestation target scopes differ")
    except ValueError as error:
        lint.fail(fixture_path, f"claim target scope: {error}")
    for object_name, key_name, domain in (
        ("claim_receipt", "claim_attestation_signing_key", "ak.peer-keypackage-claim-receipt-v1\n"),
        ("claim_attestation", "claim_attestation_signing_key", "ak.keypackage_claim_attestation.v1\n"),
        ("manifest", "manifest_signing_key", "ak.mls_roster_authority_manifest.v1\n"),
    ):
        value, key = kat[object_name], kat[key_name]
        if not verify_signature(value, key, domain):
            lint.fail(fixture_path, f"{object_name} original signature KAT failed")
        wrong = copy.deepcopy(key)
        other = "manifest_signing_key" if key_name == "claim_attestation_signing_key" else "claim_attestation_signing_key"
        wrong["public_key_base64url"] = kat[other]["public_key_base64url"]
        if verify_signature(value, wrong, domain):
            lint.fail(fixture_path, f"{object_name} wrongly accepts the other historical key")
        tampered = copy.deepcopy(value)
        tampered["issued_at" if object_name == "manifest" else "claimed_at"] = "2026-09-29T00:00:01.000Z"
        if verify_signature(tampered, key, domain):
            lint.fail(fixture_path, f"{object_name} wrongly accepts tampered signed time")
        wrong["verification_method"] = "did:web:other.example#key1"
        if verify_signature(value, wrong, domain):
            lint.fail(fixture_path, f"{object_name} wrongly accepts another key selector")
