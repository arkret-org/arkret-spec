"""Shared Pin writer and authorized Current/Snapshot regression checks."""

import base64
import hashlib
import json
import unittest
from pathlib import Path

from tools.artifact_lint.core import schema_validator


ART = Path(__file__).resolve().parents[1] / "spec/v1/artifacts"
WRITERS = {"ak.pin.add", "ak.pin.remove", "ak.pin.reorder"}


def identifier(kind, seed):
    token = base64.urlsafe_b64encode(b"\x01" + hashlib.sha256(seed.encode()).digest()).decode()
    return f"ak:{kind}:{token}"


class PinCurrentTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.current = schema_validator(ART / "schemas/current-state.schema.json", "#/$defs/current_pin")

    def test_three_writers_produce_one_commit_ordered_roster(self):
        catalog = json.loads((ART / "registry/contract-registry.json").read_text(encoding="utf-8"))
        writers = {
            row["event_kind"]: [write for write in row.get("state_writes", []) if write["state_family"] == "pin"]
            for row in catalog["event_kind_registry"]["event_kinds"]
        }
        self.assertEqual({kind for kind, writes in writers.items() if writes}, WRITERS)
        for kind in WRITERS:
            with self.subTest(kind=kind):
                write, = writers[kind]
                self.assertEqual(write["state_selector"], {"kind": "composite", "components": [
                    {"kind": "canonical_json", "field": "payload.pin_scope"}
                ]})
                self.assertEqual(write["state_projection"], {"kind": "set", "value_projection": {
                    "kind": "object", "members": [{"name": "entries", "derivation": "pin_effective_entries"}]
                }})
                self.assertEqual(write["value_schema_ref"], "schemas/current-state.schema.json#/$defs/pin_value")

    def test_visible_roster_is_readable_without_source_events_or_keys(self):
        realm = identifier("realm", "pin-scope")
        stream = {"kind": "realm", "realm_id": realm}
        revision = {"commit_id": identifier("realm_commit", "reorder"), "stream_position": 12}
        row = {"selector": {"kind": "pin", "pin_scope": {"kind": "realm", "id": realm}},
               "source_stream_ref": stream, "revision": revision}
        entry = {"target_ref": identifier("message", "visible-target"), "rank": "b0"}
        source = {"event_id": identifier("event", "add-with-note"),
                  "commit_id": identifier("realm_commit", "add-with-note"),
                  "stream_ref": stream, "stream_position": 10}
        for entries in ([entry], [dict(entry, note_source=source)], []):
            self.current.validate(dict(row, value={"entries": entries}))
        for value in ({"assertions": []}, {"entries": [entry, entry]},
                      {"entries": [dict(entry, note="private text")]},
                      {"entries": [dict(entry, note_source=source["event_id"])]}):
            with self.subTest(value=value):
                self.assertFalse(self.current.is_valid(dict(row, value=value)))

    def test_admission_fixture_exposes_effective_rank_at_each_accepted_cut(self):
        fixture = json.loads((ART / "fixtures/shared-pin-admission-fixture.json").read_text(encoding="utf-8"))
        cases = {case["case_id"]: case for case in fixture["cases"]}
        trace = cases["accepted_order_effective_roster"]
        self.assertEqual(trace["accepted_kinds"], ["ak.pin.add", "ak.pin.reorder", "ak.pin.remove"])
        self.assertEqual(trace["expected_ranks_after_each_write"], [["a0"], ["b0"], []])
        self.assertEqual(trace["expected_entries"], [])
        self.assertEqual(trace["expected_revision"], "last_accepted_commit")
        for label in ("stale_rank", "reorder_before_add", "reorder_after_remove"):
            self.assertEqual(cases[label]["expected_committed_writes"], 0)
            self.assertEqual(cases[label]["expected_error_code"], "failed_precondition")


if __name__ == "__main__":
    unittest.main()
