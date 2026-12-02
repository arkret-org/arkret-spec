"""Bind Calendar RSVP privacy cases to the MLS activation contract."""

import unittest
from pathlib import Path

from tools.artifact_lint import core


ARTIFACTS = Path(__file__).resolve().parents[1] / "spec/v1/artifacts"


class CalendarRsvpActivationTest(unittest.TestCase):
    def test_schema_valid_plaintext_uses_the_content_write_rejection(self):
        calendar = core.parse_json_file(ARTIFACTS / "fixtures/calendar-rsvp-fixture.json")
        visibility = core.parse_json_file(ARTIFACTS / "fixtures/visibility-policy-fixture.json")
        cases = {case["name"]: case for case in calendar["semantic_cases"]}
        failures = {case["name"]: case for case in visibility["cases"]}
        examples = {case["name"]: case for case in calendar["schema_validation_cases"]}
        plaintext = examples["rsvp_privacy_plaintext_response_instance_valid"]
        filename, pointer = plaintext["schema_ref"].split("#")
        validator = core.schema_validator(ARTIFACTS / filename, "#" + pointer)
        validator.validate({**plaintext["instance"], "occurrence": None})
        malformed = examples["rsvp_privacy_encrypted_response_wrong_content_type_rejected"]
        self.assertFalse(validator.is_valid(malformed["instance"]))
        self.assertEqual(malformed["expected_reason_code"], "schema_violation")

        self.assertEqual(cases["rsvp_privacy_plaintext_branch_requires_dual_authorization"]["semantic_outcome"], "accept")
        rejected = cases["rsvp_privacy_plaintext_branch_rejected_under_e2ee_floor"]
        self.assertEqual(rejected["semantic_outcome"], "reject")
        observed = {"outcome": rejected["expected_error_code"], "reason": rejected["expected_reason_code"]}
        self.assertEqual(observed, failures["plaintext_write_after_activation_rejected"]["expected"])
        self.assertNotEqual(observed["reason"], failures["mls_activation_irreversible"]["expected"]["reason"])


if __name__ == "__main__":
    unittest.main()
