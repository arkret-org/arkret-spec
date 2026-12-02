"""Tests for deterministic SDK conformance claim regeneration."""

from __future__ import annotations

import copy
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from tools.artifact_lint.core import canonical_json
from tools.regenerate_sdk_conformance_claim import (
    CLAIM_DOMAIN,
    CLAIM_FIXTURE,
    CONTRACT,
    CONTRACT_PATH,
    KEY_FIXTURE,
    _b64u_decode,
    _did_key_public_bytes,
    contract_source_matches,
    main,
    rebuild,
)


def load(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def commit_contract(repo: Path, document: dict) -> str:
    tracked_path = repo / CONTRACT_PATH
    tracked_path.parent.mkdir(parents=True, exist_ok=True)
    tracked_path.write_text(json.dumps(document), encoding="utf-8")
    git = ["git", "-C", str(repo)]
    subprocess.run([*git, "add", CONTRACT_PATH], check=True, capture_output=True)
    subprocess.run(
        [*git, "-c", "user.name=Fixture Test", "-c", "user.email=fixture@example.invalid",
         "-c", "commit.gpgSign=false", "commit", "-m", "Fixture SDK contract"],
        check=True, capture_output=True,
    )
    return subprocess.check_output([*git, "rev-parse", "HEAD"], text=True).strip()


class SdkConformanceClaimRegeneratorTest(unittest.TestCase):
    def setUp(self) -> None:
        self.contract = load(CONTRACT)
        self.claim = load(CLAIM_FIXTURE)
        self.key_fixture = load(KEY_FIXTURE)

    def test_committed_positive_claim_is_reproducible(self) -> None:
        rebuilt, changed = rebuild(self.contract, self.claim, self.key_fixture)
        self.assertEqual(changed, [])
        self.assertEqual(rebuilt, self.claim)

    def test_claim_required_fields_and_verdict_enum_match_schema(self) -> None:
        schema = load(CONTRACT.parents[1] / "schemas/sdk-conformance-claim.schema.json")
        contract = self.contract["sdk_conformance_contract"]
        clause = schema["$defs"]["clause_claim"]
        self.assertCountEqual(contract["claim_required_fields"], schema["required"])
        self.assertCountEqual(contract["clause_claim_required_fields"], clause["required"])
        self.assertCountEqual(contract["allowed_results"], clause["properties"]["verdict"]["enum"])
        self.assertFalse(clause["additionalProperties"])

    def test_contract_edit_recomputes_all_current_bindings_and_preserves_wrong_binding(self) -> None:
        contract = copy.deepcopy(self.contract)
        contract["sdk_conformance_contract"]["regenerator_probe"] = "changed"

        rebuilt, changed = rebuild(contract, self.claim, self.key_fixture)
        positive = rebuilt["schema_validation_cases"][0]["instance"]
        body = {key: value for key, value in positive.items() if key != "proof"}
        signature = _b64u_decode(positive["proof"]["signature"])
        public_key = _did_key_public_bytes(positive["proof"]["kid"])

        self.assertEqual(len(changed), len(rebuilt["schema_validation_cases"]) - 1)
        self.assertNotEqual(
            positive["contract_digest"],
            self.claim["schema_validation_cases"][0]["instance"]["contract_digest"],
        )
        Ed25519PublicKey.from_public_bytes(public_key).verify(
            signature,
            CLAIM_DOMAIN + canonical_json(body).encode("utf-8"),
        )
        expected_digest = positive["contract_digest"]
        for case in rebuilt["schema_validation_cases"]:
            instance = case["instance"]
            overrides = case.get("regeneration_overrides", {})
            if "contract_digest" in overrides:
                self.assertEqual(instance["contract_digest"], overrides["contract_digest"], case["name"])
            elif case.get("contract_binding_expect_valid", True):
                self.assertEqual(instance["contract_digest"], expected_digest, case["name"])
            else:
                self.assertNotEqual(instance["contract_digest"], expected_digest, case["name"])
            proof = instance["proof"]
            if "signature" in overrides:
                self.assertEqual(proof["signature"], overrides["signature"], case["name"])
                continue
            body = {key: value for key, value in instance.items() if key != "proof"}
            Ed25519PublicKey.from_public_bytes(_did_key_public_bytes(proof["kid"])).verify(
                _b64u_decode(proof["signature"]),
                CLAIM_DOMAIN + canonical_json(body).encode("utf-8"),
            )

    def test_negative_case_regeneration_overrides_are_preserved(self) -> None:
        rebuilt, _ = rebuild(self.contract, self.claim, self.key_fixture)
        cases = {case["name"]: case for case in rebuilt["schema_validation_cases"]}
        zero = cases["zero_revision_and_digest_rejected"]
        self.assertEqual(
            zero["instance"]["contract_digest"],
            cases["valid_signed_artifact_bound_claim"]["instance"]["contract_digest"],
        )
        bad_signature = cases["bad_signature_semantic_rejected"]
        self.assertEqual(bad_signature["instance"]["proof"]["signature"], "AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA")

    def test_wrong_published_seed_is_refused_before_signing(self) -> None:
        key_fixture = copy.deepcopy(self.key_fixture)
        key_fixture["test_key"]["private_key_seed"] = "AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA"
        with self.assertRaisesRegex(ValueError, "does not derive the fixture public key"):
            rebuild(self.contract, self.claim, key_fixture)

    def test_check_and_write_use_temporary_files_and_lf(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            temp = Path(directory)
            repo = temp / "source"
            subprocess.run(["git", "init", str(repo)], check=True, capture_output=True)
            old = commit_contract(repo, self.contract)
            contract_path = temp / "conformance-profiles.json"
            fixture_path = temp / "sdk-conformance-claim-fixture.json"
            key_path = temp / "sdk-conformance-signing-key-fixture.json"
            contract = copy.deepcopy(self.contract)
            contract["sdk_conformance_contract"]["regenerator_probe"] = "changed"
            new = commit_contract(repo, contract)
            for revision, expected in ((new, True), (old, False)):
                self.assertEqual(contract_source_matches(
                    repo, revision, contract["sdk_conformance_contract"], packaged_check=False,
                ), expected)
            claim = copy.deepcopy(self.claim)
            for case in claim["schema_validation_cases"]:
                if case.get("semantic_outcome") == "reject_specification_revision":
                    case["regeneration_overrides"]["specification_revision"] = old
            contract_path.write_text(json.dumps(contract, indent=2) + "\n", encoding="utf-8", newline="\n")
            fixture_path.write_text(
                json.dumps(claim, ensure_ascii=False, indent=2) + "\n",
                encoding="utf-8",
                newline="\n",
            )
            key_path.write_text(
                json.dumps(self.key_fixture, ensure_ascii=False, indent=2) + "\n",
                encoding="utf-8",
                newline="\n",
            )
            args = [
                "--contract",
                str(contract_path),
                "--fixture",
                str(fixture_path),
                "--key-fixture",
                str(key_path),
                "--source-repo",
                str(repo),
            ]

            stale = fixture_path.read_bytes()
            self.assertEqual(main(["--specification-revision", old, *args]), 1)
            self.assertEqual(fixture_path.read_bytes(), stale)
            self.assertEqual(main(["--check", "--specification-revision", new, *args]), 1)
            self.assertEqual(main(["--specification-revision", new, *args]), 0)
            self.assertNotEqual(fixture_path.read_bytes(), stale)
            self.assertEqual(main(["--check", *args]), 0)
            self.assertNotIn(b"\r\n", fixture_path.read_bytes())
            rebuilt = load(fixture_path)
            positive = rebuilt["schema_validation_cases"][0]["instance"]
            self.assertEqual(positive["specification_revision"], new)
            wrong = next(case for case in rebuilt["schema_validation_cases"]
                         if case.get("semantic_outcome") == "reject_specification_revision")
            self.assertEqual(wrong["instance"]["specification_revision"], old)
            self.assertEqual(wrong["instance"]["contract_digest"], positive["contract_digest"])

            shallow = temp / "shallow"
            subprocess.run(["git", "clone", "--depth=1", repo.as_uri(), str(shallow)],
                           check=True, capture_output=True)
            for packaged in (shallow, temp):
                self.assertIsNone(contract_source_matches(
                    packaged, old, contract["sdk_conformance_contract"], packaged_check=True,
                ))
                with self.assertRaisesRegex(ValueError, "missing SDK contract commit"):
                    contract_source_matches(
                        packaged, old, contract["sdk_conformance_contract"], packaged_check=False,
                    )


if __name__ == "__main__":
    unittest.main()
