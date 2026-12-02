"""Cross-check HTTP success and pagination examples against their published bindings."""

import re
import unittest
from pathlib import Path

from tools.artifact_lint import core
from tools.artifact_lint.bindings import infer_openapi_success_shape


V1 = Path(__file__).resolve().parents[1] / "spec" / "v1"
ARTIFACTS = V1 / "artifacts"


class HttpReadContractsTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.conventions = (V1 / "zh/sync/api-conventions.md").read_text(encoding="utf-8")
        cls.paths = core.parse_yaml_file(ARTIFACTS / "openapi/arkret-service-api.openapi.yaml")["paths"]
        cls.registry = core.parse_json_file(ARTIFACTS / "registry/contract-registry.json")["operation_registry"]
        cls.operations = {row["operation_id"]: row for row in cls.registry["operations"]}

    def test_success_shapes_use_the_catalog_and_selected_http_response(self):
        self.assertIn("operation_registry.success_shape_kind_definitions", self.conventions)
        for operation_id, expected_kind in (
            ("ak.self.blob.resource.get.v1", "binary_stream"),
            ("ak.self.blob.resource.head.v1", "metadata_headers"),
            ("ak.server.read.describe.v1", "service_describe"),
            ("ak.edge.push.command.unregister_device.v1", "empty_response"),
        ):
            with self.subTest(operation_id=operation_id):
                row = self.operations[operation_id]
                method, path = row["http"].split()
                responses = self.paths[path][method.lower()]["responses"]
                success = next(body for status, body in responses.items() if str(status).startswith("2"))
                self.assertIn(expected_kind, self.registry["success_shape_kind_definitions"])
                self.assertEqual(row["success_shape_kind"], expected_kind)
                self.assertEqual(infer_openapi_success_shape(method.lower(), success.get("content")), expected_kind)

    def test_documented_next_cursor_is_sent_to_the_registered_query_parameter(self):
        examples = dict(re.findall(r"`(ak\.[\w.]+\.v1)`[^`\n]*`(\w+)=<next_cursor>`", self.conventions))
        for operation_id, parameter in (
            ("ak.self.space.read.list.v1", "cursor"),
            ("ak.self.device_messages.read.list.v1", "after"),
        ):
            with self.subTest(operation_id=operation_id):
                self.assertEqual(examples[operation_id], parameter)
                row = self.operations[operation_id]
                method, path = row["http"].split()
                parameters = self.paths[path][method.lower()]["parameters"]
                query = {p["name"] for p in parameters if p.get("in") == "query"}
                self.assertEqual(query & {"before", "after", "cursor"}, {parameter})
                filename, pointer = row["response_schema_ref"].split("#")
                page = core.resolve_json_pointer(core.parse_json_file(ARTIFACTS / filename), "#" + pointer)
                self.assertIn("next_cursor", page["properties"])
                self.assertIn("has_more", page["required"])


if __name__ == "__main__":
    unittest.main()
