"""Mutation probes for per-object patch ownership and member-source closure."""

from __future__ import annotations

import copy
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from tools.artifact_lint import proof_context_schemas as gate
from tools.artifact_lint import redactable_fields as frontier_gate

EVENT_KINDS = gate.EVENT_KIND_REGISTRY
REDUCER_PATHS = gate.REDUCER_MANAGED_PATH_REGISTRY

STRAND_UPDATE = "ak.strand.update"


def _row(registry: dict, kind: str) -> dict:
    for row in registry["event_kinds"]:
        if row["event_kind"] == kind:
            return row
    raise AssertionError(f"{kind} is not a registered Event kind")


def _write(registry: dict, kind: str, family: str = "strand") -> dict:
    for write in _row(registry, kind).get("state_writes") or ():
        if write.get("state_family") == family:
            return write
    raise AssertionError(f"{kind} declares no write of {family}")


def _object_row(registry: dict, object_kind: str) -> dict:
    for row in registry["objects"]:
        if row["object_kind"] == object_kind:
            return row
    raise AssertionError(f"{object_kind} has no reducer-managed path row")


class _Harness(unittest.TestCase):
    """Run one gate with zero or more registries swapped for mutated copies."""

    check = None

    def _run(self, mutations: dict[Path, object] | None = None) -> list[str]:
        original = gate.load_json
        documents: dict[Path, object] = {}
        for path, mutate in (mutations or {}).items():
            document = copy.deepcopy(original(gate.Lint(), path))
            mutate(document)
            documents[path.resolve()] = document

        def load_json_with_mutation(lint, path):
            return documents.get(path.resolve(), original(lint, path))

        gate.load_json = load_json_with_mutation
        try:
            lint = gate.Lint()
            type(self).check(lint)
            return lint.errors
        finally:
            gate.load_json = original

    def _newly_reported(self, mutations: dict[Path, object]) -> list[str]:
        baseline = set(self._run())
        return sorted(set(self._run(mutations)) - baseline)

    def assertNewFailure(self, mutations: dict[Path, object], fragment: str) -> None:
        reported = self._newly_reported(mutations)
        self.assertTrue(reported, "the mutation reported nothing new")
        self.assertTrue(
            any(fragment in message for message in reported),
            f"no new error mentions {fragment!r}; got {reported}",
        )


class ReducerManagedPathSolveTest(_Harness):
    """The forbidden set is solved per object, from the registry's own rules."""

    check = staticmethod(gate.check_result_write_contracts)

    def test_the_live_registry_is_clean(self) -> None:
        self.assertEqual(self._run(), [])

    def test_object_specific_bans_do_not_spread_to_other_families(self) -> None:
        def forbid_fields_on_space(document: dict) -> None:
            _object_row(document, "space")["forbidden_patch_paths"].append({
                "path": "fields",
                "basis": "probe",
                "reason_code": "patch_path_reducer_managed",
                "owner_kind": "event_kind",
                "owner": "ak.space.update",
                "schema_enforced": False,
                "description": "Test one object's own patch surface.",
            })

        errors = self._newly_reported({REDUCER_PATHS: forbid_fields_on_space})
        self.assertTrue(any("ak.space.update" in item for item in errors), errors)
        self.assertFalse(any("ak.strand.update" in item for item in errors), errors)

    def test_reaching_under_a_banned_path_is_refused(self) -> None:
        """``created_by`` is reducer-managed, so ``created_by.account_id`` is not a way in.

        This projection's grammar is stricter still -- ``allowed_paths`` here are
        top-level member names -- so the dotted spelling is refused one layer
        earlier than the ownership solve. Both layers matter: the registry's own
        forbidden paths MAY be dotted, and the ownership solve is what has to
        cover those.
        """

        def reach_under_a_banned_path(document: dict) -> None:
            write = _write(document, STRAND_UPDATE)
            write["state_projection"]["allowed_paths"].append("created_by.account_id")

        self.assertNewFailure({EVENT_KINDS: reach_under_a_banned_path}, "allowed_paths")

    def test_a_banned_path_covers_its_descendants_and_not_its_namesakes(self) -> None:
        """The subtree test is a dotted-prefix test, not a substring test."""

        forbidden = {"created_by", "layout.columns"}
        self.assertTrue(gate._names_a_forbidden_path("created_by", forbidden))
        self.assertTrue(gate._names_a_forbidden_path("created_by.account_id", forbidden))
        self.assertTrue(
            gate._names_a_forbidden_path("layout.columns.width", forbidden)
        )
        self.assertFalse(gate._names_a_forbidden_path("created_byte", forbidden))
        self.assertFalse(gate._names_a_forbidden_path("layout", forbidden))

    def test_a_write_without_a_value_schema_cannot_resolve_its_target(self) -> None:
        """No fallback to a flat set, and no fallback to an empty one.

        Both fallbacks are silent in opposite directions: a flat set forbids
        names this object never reserved, an empty set forbids nothing at all.
        """

        def drop_the_value_schema(document: dict) -> None:
            _write(document, STRAND_UPDATE).pop("value_schema_ref")

        self.assertNewFailure({EVENT_KINDS: drop_the_value_schema}, "value_schema_ref")

    def test_the_family_and_the_value_schema_must_agree(self) -> None:
        def disagree(document: dict) -> None:
            _object_row(document, "strand")["state_family"] = "realm_profile"

        self.assertNewFailure({REDUCER_PATHS: disagree}, "state_family")


class ValueMemberClosureTest(_Harness):
    """Every member of a covered value has a source on every write."""

    check = staticmethod(gate.check_result_value_member_closure)

    def test_the_live_registry_is_clean(self) -> None:
        self.assertEqual(self._run(), [])

    def test_a_write_that_stops_maintaining_update_metadata_turns_red(self) -> None:
        """``always_maintained`` is what a required-members rule cannot say.

        ``updated_by`` is optional in the value schema, so a required-member
        accounting would never ask for it. Dropping its producer from one write
        leaves a family where the member is set once at create and then points
        at the wrong Actor after every later write -- while every other gate
        stays green.
        """

        def drop_the_producer(document: dict) -> None:
            write = _write(document, STRAND_UPDATE)
            write["derived_members"] = [
                item for item in write["derived_members"] if item.get("name") != "updated_by"
            ]

        self.assertNewFailure({EVENT_KINDS: drop_the_producer}, "updated_by")

    def test_an_unregistered_kind_may_not_produce_the_transition_time(self) -> None:
        """``state_changed_at`` belongs to the one registered transition carrier."""

        def add_a_second_producer(document: dict) -> None:
            _write(document, STRAND_UPDATE)["derived_members"].append(
                {"name": "state_changed_at", "derivation": "object_state_transition_time"}
            )

        self.assertNewFailure({EVENT_KINDS: add_a_second_producer}, "state_changed_at")

    def test_create_input_cannot_claim_a_reducer_managed_field(self) -> None:
        def author_creator(document: dict) -> None:
            write = _write(document, "ak.strand.create")
            write["state_projection"]["value_projection"]["members"].append({
                "name": "created_by",
                "field": "payload.object.created_by",
            })

        self.assertNewFailure({EVENT_KINDS: author_creator}, "created_by")

    def test_a_later_write_may_not_re_derive_a_create_locked_member(self) -> None:
        def re_derive_at_update(document: dict) -> None:
            write = _write(document, STRAND_UPDATE)
            write["retained_members"] = [
                name for name in write["retained_members"] if name != "created_at"
            ]
            write["derived_members"].append(
                {"name": "created_at", "derivation": "object_create_time"}
            )

        self.assertNewFailure({EVENT_KINDS: re_derive_at_update}, "created_at")

    def test_a_later_write_must_carry_a_create_locked_member(self) -> None:
        """Dropping the retention is not "the member is optional here".

        The value schema requires ``created_at``, and the update projection is a
        patch that cannot reach it, so a write that neither retains nor derives
        it describes a result the reducer cannot produce.
        """

        def stop_retaining(document: dict) -> None:
            write = _write(document, STRAND_UPDATE)
            write["retained_members"] = [
                name for name in write["retained_members"] if name != "created_at"
            ]

        self.assertNewFailure({EVENT_KINDS: stop_retaining}, "created_at")

    def test_a_member_may_not_hold_two_roles_on_one_write(self) -> None:
        def derive_and_retain(document: dict) -> None:
            _write(document, STRAND_UPDATE)["retained_members"].append("updated_by")

        self.assertNewFailure({EVENT_KINDS: derive_and_retain}, "updated_by")

    def test_a_declared_maintenance_rule_needs_a_value_schema(self) -> None:
        """The coverage frontier is declared, so it cannot be widened silently."""

        def declare_maintenance_without_a_value(document: dict) -> None:
            row = _object_row(document, "strand")
            row.pop("value_schema_ref")
            row["value_schema_open_gap_owner"] = "probe"

        self.assertNewFailure(
            {REDUCER_PATHS: declare_maintenance_without_a_value}, "value_schema_ref"
        )


class ValueMemberFrontierTest(unittest.TestCase):
    """Mutation coverage for both measured/unmeasured frontier branches."""

    def _new_errors(self, mutate) -> list[str]:
        original = frontier_gate.load_json
        path = frontier_gate.REDUCER_MANAGED_REGISTRY_PATH.resolve()

        def run(with_mutation: bool) -> set[str]:
            document = copy.deepcopy(original(frontier_gate.Lint(), path))
            if with_mutation:
                mutate(document)

            def load(lint, requested):
                if requested.resolve() == path:
                    return document
                return original(lint, requested)

            frontier_gate.load_json = load
            try:
                lint = frontier_gate.Lint()
                frontier_gate.check_reducer_managed_path_registry(lint)
                return set(lint.errors)
            finally:
                frontier_gate.load_json = original

        return sorted(run(True) - run(False))

    def test_measured_family_cannot_keep_a_gap_owner(self) -> None:
        def reopen(document: dict) -> None:
            _object_row(document, "space")["value_schema_open_gap_owner"] = "probe"

        errors = self._new_errors(reopen)
        self.assertTrue(any("MUST NOT also name a gap owner" in item for item in errors), errors)

    def test_unmeasured_family_must_name_its_gap_owner(self) -> None:
        def silence(document: dict) -> None:
            _object_row(document, "space").pop("value_member_maintenance")

        self.assertTrue(any("does not measure this family" in item for item in self._new_errors(silence)))
