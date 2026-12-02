"""Mutations for internal operation-set membership."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from tools.artifact_lint.bindings import (
    check_internal_operation_set_subset,
)
from tools.artifact_lint.core import Lint


OP_ONE = "ak.self.probe.command.one.v1"
OP_TWO = "ak.peer.probe.read.two.v1"
PATH = Path("probe/operation-registry.json")

class OperationReferenceSurfaceEqualityTest(unittest.TestCase):
    def test_internal_operation_set_must_be_registry_subset(self) -> None:
        lint = Lint()
        check_internal_operation_set_subset(
            lint,
            PATH,
            {OP_ONE},
            {"public_metadata_operations": {OP_ONE, OP_TWO}},
        )
        self.assertTrue(any("unregistered operation_id" in error for error in lint.errors), lint.errors)


if __name__ == "__main__":
    unittest.main()
