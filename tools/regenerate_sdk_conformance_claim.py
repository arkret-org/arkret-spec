#!/usr/bin/env python3
"""Bind SDK claim cases to a committed contract and re-sign the test inputs.

After editing the contract, commit it first and pass its full commit hash to
``--specification-revision``. Use ``--source-repo PATH`` to resolve the fixture's
commits in a local checkout. The source check uses local Git objects only.
Check mode verifies the released pins and fixture reproducibility even in a
source archive or shallow checkout; an explicit source repo requires history.
Case overrides preserve isolated revision, digest and signature negatives.
"""

from __future__ import annotations

import argparse
import base64
import copy
import hashlib
import json
import os
import re
import subprocess
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from cryptography.hazmat.primitives import serialization  # noqa: E402
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey  # noqa: E402

from tools.artifact_lint.core import canonical_json  # noqa: E402

CONTRACT_PATH = "spec/v1/artifacts/profiles/conformance-profiles.json"
CONTRACT = ROOT / CONTRACT_PATH
CLAIM_FIXTURE = (
    ROOT / "spec" / "v1" / "artifacts" / "fixtures" / "sdk-conformance-claim-fixture.json"
)
KEY_FIXTURE = (
    ROOT / "tools" / "sdk-conformance-signing-key.json"
)
CLAIM_DOMAIN = b"arkret-sdk-conformance-claim-v1\n"
GENERATED_BY = "tools/regenerate_sdk_conformance_claim.py"
_BASE58_ALPHABET = "123456789ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz"


def _b64u_decode(value: str) -> bytes:
    try:
        return base64.urlsafe_b64decode(value + "=" * (-len(value) % 4))
    except Exception as exc:
        raise ValueError("published conformance seed is not valid base64url") from exc


def _b64u(value: bytes) -> str:
    return base64.urlsafe_b64encode(value).decode("ascii").rstrip("=")


def _did_key_public_bytes(value: Any) -> bytes:
    if not isinstance(value, str) or not value.startswith("did:key:z"):
        raise ValueError("positive claim proof.kid must be an Ed25519 did:key URL")
    multibase = value.split("did:key:", 1)[1].split("#", 1)[0]
    number = 0
    for char in multibase[1:]:
        index = _BASE58_ALPHABET.find(char)
        if index < 0:
            raise ValueError("positive claim proof.kid is not valid base58btc")
        number = number * 58 + index
    decoded = number.to_bytes((number.bit_length() + 7) // 8, "big")
    leading = len(multibase[1:]) - len(multibase[1:].lstrip("1"))
    decoded = b"\x00" * leading + decoded
    if not decoded.startswith(b"\xed\x01") or len(decoded) != 34:
        raise ValueError("positive claim proof.kid does not carry an Ed25519 public key")
    return decoded[2:]


def _published_signing_key(key_fixture: dict[str, Any]) -> Ed25519PrivateKey:
    test_key = key_fixture.get("test_key")
    if not isinstance(test_key, dict):
        raise ValueError("published key fixture has no test_key object")
    seed_text = test_key.get("private_key_seed")
    if not isinstance(seed_text, str):
        raise ValueError("published key fixture has no private_key_seed")
    seed = _b64u_decode(seed_text)
    if len(seed) != 32:
        raise ValueError("published conformance Ed25519 seed must be 32 bytes")
    signing_key = Ed25519PrivateKey.from_private_bytes(seed)
    public_key = signing_key.public_key().public_bytes(
        serialization.Encoding.Raw,
        serialization.PublicFormat.Raw,
    )
    published_public = test_key.get("public_key")
    if not isinstance(published_public, str) or _b64u_decode(published_public) != public_key:
        raise ValueError("published conformance seed does not derive the fixture public key")
    return signing_key


def rebuild(
    contract_document: dict[str, Any],
    claim_fixture: dict[str, Any],
    key_fixture: dict[str, Any],
) -> tuple[dict[str, Any], list[str]]:
    """Return a rebuilt claim fixture and the names of changed positive cases."""
    contract = contract_document.get("sdk_conformance_contract")
    if not isinstance(contract, dict):
        raise ValueError("conformance-profiles.json has no sdk_conformance_contract object")
    if not isinstance(contract.get("contract_digest_computation"), str):
        raise ValueError("sdk_conformance_contract does not declare contract_digest_computation")

    revision = claim_fixture.get("runner", {}).get("specification_revision")
    if not isinstance(revision, str) or not re.fullmatch(r"(?!0{40}$)[0-9a-f]{40}", revision):
        raise ValueError("runner.specification_revision must pin a full Git commit")
    cases = claim_fixture.get("schema_validation_cases")
    if not isinstance(cases, list):
        raise ValueError("claim fixture schema_validation_cases must be an array")
    if not any(isinstance(case, dict) and case.get("expect_valid") for case in cases):
        raise ValueError("claim fixture has no expect_valid case to regenerate")

    signing_key = _published_signing_key(key_fixture)
    public_key = signing_key.public_key().public_bytes(
        serialization.Encoding.Raw,
        serialization.PublicFormat.Raw,
    )
    digest = "sha256:" + hashlib.sha256(canonical_json(contract).encode("utf-8")).hexdigest()
    rebuilt = copy.deepcopy(claim_fixture)
    rebuilt["runner"]["contract_digest"] = digest
    changed: list[str] = []

    positive_template = next(
        case for case in rebuilt["schema_validation_cases"]
        if isinstance(case, dict) and case.get("expect_valid")
    )["instance"]
    template_issuer = copy.deepcopy(positive_template["issuer"])
    template_kid = positive_template["proof"]["kid"]

    for case in rebuilt["schema_validation_cases"]:
        if not isinstance(case, dict):
            continue
        name = case.get("name", "<unnamed>")
        instance = case.get("instance")
        if not isinstance(instance, dict):
            raise ValueError(f"positive claim case {name} has no instance object")
        issuer = instance.get("issuer")
        proof = instance.get("proof")
        if not isinstance(issuer, dict) or not isinstance(proof, dict):
            raise ValueError(f"positive claim case {name} has no issuer/proof object")
        before = (
            instance.get("specification_revision"),
            instance.get("contract_digest"),
            proof.get("signature"),
        )
        instance["issuer"] = copy.deepcopy(template_issuer)
        proof["kid"] = template_kid
        proof["signature_algorithm"] = "Ed25519"
        overrides = case.get("regeneration_overrides", {})
        if not isinstance(overrides, dict) or set(overrides) - {
            "contract_digest", "signature", "specification_revision",
        }:
            raise ValueError(f"claim case {name} has unsupported regeneration_overrides")
        instance["specification_revision"] = overrides.get("specification_revision", revision)
        digest_override = overrides.get("contract_digest")
        signature_override = overrides.get("signature")
        if digest_override is not None and not isinstance(digest_override, str):
            raise ValueError(f"claim case {name} contract_digest override must be a string")
        if signature_override is not None and not isinstance(signature_override, str):
            raise ValueError(f"claim case {name} signature override must be a string")
        if digest_override is not None:
            instance["contract_digest"] = digest_override
        elif case.get("contract_binding_expect_valid", True):
            instance["contract_digest"] = digest
        elif instance.get("contract_digest") == digest:
            instance["contract_digest"] = "sha256:" + "1" * 64
        if _did_key_public_bytes(proof["kid"]) != public_key:
            raise ValueError(f"published conformance seed does not derive {name} proof.kid")
        body = {key: value for key, value in instance.items() if key != "proof"}
        proof["signature"] = _b64u(
            signing_key.sign(CLAIM_DOMAIN + canonical_json(body).encode("utf-8"))
        )
        if signature_override is not None:
            proof["signature"] = signature_override
        after = (instance["specification_revision"], instance["contract_digest"], proof["signature"])
        if before != after:
            changed.append(str(name))

    rebuilt["generated_by"] = GENERATED_BY
    return rebuilt, changed


def _read_json(path: Path) -> dict[str, Any]:
    value = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(value, dict):
        raise ValueError(f"{path} must contain a JSON object")
    return value


def contract_source_matches(
    repo: Path, revision: str, contract: dict[str, Any], *, packaged_check: bool,
) -> bool | None:
    """None means only the released fixture pin can be checked in this checkout."""
    if not re.fullmatch(r"(?!0{40}$)[0-9a-f]{40}", revision):
        raise ValueError("specification_revision must pin a full Git commit")
    if packaged_check and not (repo / ".git").exists():
        return None
    command = ["git", "--no-replace-objects", "-C", str(repo)]
    env = {**os.environ, "GIT_NO_LAZY_FETCH": "1"}

    def git(*args: str) -> subprocess.CompletedProcess[bytes]:
        return subprocess.run([*command, *args], capture_output=True, env=env, check=False)

    kind = git("cat-file", "-t", revision)
    if (
        kind.returncode
        and packaged_check
        and git("rev-parse", "--is-shallow-repository").stdout.strip() == b"true"
    ):
        return None
    if kind.returncode or kind.stdout.strip() != b"commit":
        raise ValueError(
            f"missing SDK contract commit {revision} in {repo}; "
            "supply a local checkout containing it with --source-repo"
        )
    source = git("show", f"{revision}:{CONTRACT_PATH}")
    if source.returncode:
        raise ValueError(f"{CONTRACT_PATH} is missing at commit {revision}")
    historical = json.loads(source.stdout)["sdk_conformance_contract"]
    return canonical_json(historical) == canonical_json(contract)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="fail instead of writing")
    parser.add_argument("--contract", type=Path, default=CONTRACT)
    parser.add_argument("--fixture", type=Path, default=CLAIM_FIXTURE)
    parser.add_argument("--key-fixture", type=Path, default=KEY_FIXTURE)
    parser.add_argument("--source-repo", type=Path, help="local spec checkout containing the pinned commits; requires Git source verification")
    parser.add_argument("--specification-revision", help="pin the fixture to an existing commit containing the current SDK contract")
    args = parser.parse_args(argv)

    fixture = _read_json(args.fixture)
    contract = _read_json(args.contract)
    revision = args.specification_revision or fixture["runner"].get("specification_revision", "")
    try:
        revisions = {revision: True}
        for case in fixture["schema_validation_cases"]:
            if case.get("semantic_outcome") == "reject_specification_revision":
                mismatched = case.get("regeneration_overrides", {}).get("specification_revision")
                if not isinstance(mismatched, str) or mismatched == revision:
                    raise ValueError("revision-negative case must pin a different specification_revision")
                revisions[mismatched] = False
        packaged_check = args.check and args.source_repo is None and args.specification_revision is None
        for source_revision, expected_match in revisions.items():
            matches = contract_source_matches(
                args.source_repo or ROOT, source_revision, contract["sdk_conformance_contract"],
                packaged_check=packaged_check,
            )
            if matches is None:
                print(
                    f"Historical Git object {source_revision} unavailable; "
                    "checking released fixture metadata and package contents only."
                )
            elif matches != expected_match:
                relation = "match" if expected_match else "differ from"
                raise ValueError(f"contract at commit {source_revision} must {relation} the supplied SDK contract")
    except (ValueError, OSError) as exc:
        print(exc, file=sys.stderr)
        return 1
    fixture["runner"]["specification_revision"] = revision
    rebuilt, changed = rebuild(
        contract,
        fixture,
        _read_json(args.key_fixture),
    )
    rendered = json.dumps(rebuilt, ensure_ascii=False, indent=2) + "\n"
    current = args.fixture.read_text(encoding="utf-8")
    if args.check:
        if current != rendered:
            print(
                f"SDK conformance claim fixture is stale: {changed or ['rendering or metadata']}",
                file=sys.stderr,
            )
            return 1
        print("SDK conformance claim fixture is current")
        return 0

    args.fixture.write_text(rendered, encoding="utf-8", newline="\n")
    print(f"regenerated {len(changed)} claim case(s): {changed}" if changed else "no change")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
