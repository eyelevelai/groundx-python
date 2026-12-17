import typing
import unittest

import pytest
import requests

pytest.importorskip("PIL")

from io import BytesIO
from pathlib import Path
from unittest.mock import patch

from ..prompt._fixtures import COMBINED_XRAY, SAMPLE_YAML_1, SAMPLE_YAML_2, TestSource
from PIL import Image

from groundx.extract.classes.document import Document, DocumentRequest
from groundx.extract.classes.field import ExtractedField
from groundx.extract.classes.groundx import XRayDocument
from groundx.extract.classes.group import Group
from groundx.extract.classes.testing import TestXRay
from groundx.extract.prompt.manager import PromptManager

CUSTOM_WORKFLOW_YAML = """
extraction_policy_version: v1

workflow:
  custom_steps:
    - name: line_item_labels
      level: chunk
      kind: keys

line_items:
  workflow_step: line_item_labels
  fields:
    description:
      workflow_output_key: label
      prompt:
        identifiers:
          - Description
        instructions: Return the printed line-item description.
        type: str
"""


CUSTOM_REPEATED_WORKFLOW_YAML = """
extraction_policy_version: v1

workflow:
  custom_steps:
    - name: charge_labels
      level: chunk
      kind: keys

invoice:
  workflow_step: charge_labels
  fields:
    charges:
      - fields:
          description:
            workflow_output_key: charge_description
            prompt:
              instructions: Return the repeated charge description.
              type: str
          amount:
            workflow_output_key: charge_amount
            prompt:
              instructions: Return the repeated charge amount.
              type: float
"""


CUSTOM_REPEATED_SECTION_WORKFLOW_YAML = """
extraction_policy_version: v1

workflow:
  custom_steps:
    - name: section_charge_labels
      level: section
      kind: summary

invoice:
  workflow_step: section_charge_labels
  fields:
    charges:
      - fields:
          description:
            workflow_output_key: charge_description
            prompt:
              instructions: Return the repeated charge description.
              type: str
          amount:
            workflow_output_key: charge_amount
            prompt:
              instructions: Return the repeated charge amount.
              type: float
"""


CUSTOM_REPEATED_DOCUMENT_WORKFLOW_YAML = """
extraction_policy_version: v1

workflow:
  custom_steps:
    - name: document_charge_labels
      level: document
      kind: summary

invoice:
  workflow_step: document_charge_labels
  fields:
    charges:
      - fields:
          description:
            workflow_output_key: charge_description
            prompt:
              instructions: Return the repeated charge description.
              type: str
          amount:
            workflow_output_key: charge_amount
            prompt:
              instructions: Return the repeated charge amount.
              type: float
"""


CUSTOM_COMPLETE_PATH_WORKFLOW_YAML = """
extraction_policy_version: v1

workflow:
  custom_steps:
    - name: root_fields_step
      level: chunk
      kind: instruct
    - name: grouped_fields_step
      level: chunk
      kind: instruct
    - name: repeated_fields_step
      level: chunk
      kind: keys

root_fields:
  workflow_step: root_fields_step
  output_scope: document_root
  fields:
    root_scalar:
      workflow_output_key: root_scalar
      prompt:
        instructions: Return the root scalar.
        type: str
    root_object:
      fields:
        root_nested:
          workflow_output_key: root_nested
          prompt:
            instructions: Return the nested root value.
            type: str

grouped_fields:
  workflow_step: grouped_fields_step
  fields:
    grouped_object:
      fields:
        grouped_nested:
          workflow_output_key: grouped_nested
          prompt:
            instructions: Return the grouped nested value.
            type: str

repeated_fields:
  workflow_step: repeated_fields_step
  fields:
    repeated_object:
      fields:
        repeated_nested:
          workflow_output_key: repeated_nested
          prompt:
            instructions: Return each repeated nested value.
            type: str
"""


def DR(**data: typing.Any) -> DocumentRequest:
    return DocumentRequest.model_validate(data)


def _make_doc(prompt_manager: PromptManager) -> Document:
    return Document.from_request(
        cache_dir=Path("./cache"),
        base_url="",
        req=_make_request(),
        prompt_manager=prompt_manager,
    )


def _make_request() -> DocumentRequest:
    return DR(documentID="D", fileName="F", modelID=1, processorID=1, taskID="T")


class TestDocument(unittest.TestCase):
    def test_injected_prompt_coerces_value_before_serialization(self) -> None:
        source = TestSource(SAMPLE_YAML_1)
        manager = PromptManager(cache_source=source, config_source=source)

        doc = Document.model_validate(
            {"fields": {"statement_date": {"value": True}}},
            context={"prompt_manager": manager},
        )

        field = doc.fields["statement_date"]
        self.assertIsInstance(field, ExtractedField)
        assert isinstance(field, ExtractedField)
        self.assertEqual(field.get_value(), "true")
        self.assertEqual(field.model_dump(exclude_none=False)["value"], "true")

    def setUp(self) -> None:
        patcher = patch("groundx.extract.classes.document.GroundXDocument.xray", autospec=True)
        self.mock_xray = patcher.start()
        self.addCleanup(patcher.stop)
        self.mock_xray.return_value = TestXRay("http://test.co", [])

    def test_load_xray_rejects_combined_parent_before_modifying_document(self) -> None:
        source = TestSource(SAMPLE_YAML_1)
        manager = PromptManager(cache_source=source, config_source=source)
        doc = Document()
        before = doc.model_dump()
        with self.assertRaisesRegex(ValueError, "documents.get_extract"):
            doc.load_xray(_make_request(), XRayDocument.model_validate(COMBINED_XRAY), manager)
        self.assertEqual(doc.model_dump(), before)

    def test_init_name(self) -> None:
        source = TestSource(SAMPLE_YAML_1)
        manager = PromptManager(cache_source=source, config_source=source)

        st1: Document = _make_doc(manager)
        self.assertEqual(st1.invoice_name, "F")
        st2: Document = Document.from_request(
            base_url="",
            cache_dir=Path("./cache"),
            req=DR(documentID="D", fileName="F.pdf", modelID=1, processorID=1, taskID="T"),
            prompt_manager=manager,
        )
        self.assertEqual(st2.invoice_name, "F.pdf")
        st3: Document = Document.from_request(
            cache_dir=Path("./cache"),
            base_url="",
            req=DR(documentID="D", fileName="F.", modelID=1, processorID=1, taskID="T"),
            prompt_manager=manager,
        )
        self.assertEqual(st3.invoice_name, "F.")

    def test_inject_context_1(self) -> None:
        source = TestSource(SAMPLE_YAML_1)
        manager = PromptManager(cache_source=source, config_source=source)

        ef1 = manager.group_field("statement", "statement_date")
        if not ef1:
            self.fail("statement_date is None")
        g1 = manager.group_load("meters")
        if not g1:
            self.fail("meters is None")
        ef2 = manager.group_field("meters", "meter_number")
        if not ef2:
            self.fail("meter_number is None")

        doc = Document(
            fields={
                "meters": Group(
                    fields={
                        "meter_number": ExtractedField(
                            prompt=ef2.prompt,
                            value="456",
                        ),
                    },
                    prompt=g1.prompt,
                ),
                "statement_date": ExtractedField(
                    prompt=ef1.prompt,
                    value="123",
                ),
            },
        )
        doc.prompt_manager = manager

        self.maxDiff = None
        self.assertEqual(
            Document.model_validate(
                {
                    "fields": {
                        "statement_date": {
                            "value": "123",
                        },
                        "meters": {
                            "fields": {
                                "meter_number": {
                                    "value": "456",
                                },
                            },
                        },
                    },
                },
                context={
                    "prompt_manager": manager,
                },
            ),
            doc,
        )

    def test_inject_context_2(self) -> None:
        source = TestSource(SAMPLE_YAML_2)
        manager = PromptManager(cache_source=source, config_source=source)

        ef1 = manager.group_field("statement", "statement_date")
        if not ef1:
            self.fail("statement_date is None")
        g1 = manager.group_load("statement.meters")
        if not g1:
            self.fail("meters is None")
        ef2 = manager.group_field("statement.meters", "meter_number")
        if not ef2:
            self.fail("meter_number is None")

        doc = Document(
            fields={
                "meters": Group(
                    fields={
                        "meter_number": ExtractedField(
                            prompt=ef2.prompt,
                            value="456",
                        ),
                    },
                    prompt=g1.prompt,
                ),
                "statement_date": ExtractedField(
                    prompt=ef1.prompt,
                    value="123",
                ),
            },
        )
        doc.prompt_manager = manager

        self.maxDiff = None
        self.assertEqual(
            Document.model_validate(
                {
                    "fields": {
                        "statement_date": {
                            "value": "123",
                        },
                        "meters": {
                            "fields": {
                                "meter_number": {
                                    "value": "456",
                                },
                            },
                        },
                    },
                },
                context={
                    "prompt_manager": manager,
                },
            ),
            doc,
        )

    def test_model_dump_1(self) -> None:
        source = TestSource(SAMPLE_YAML_1)
        manager = PromptManager(cache_source=source, config_source=source)

        doc = Document(
            fields={
                "meters": Group(
                    fields={
                        "meter_number": ExtractedField(
                            value="456",
                        ),
                    },
                ),
                "statement_date": ExtractedField(
                    value="123",
                ),
            },
        )
        doc.prompt_manager = manager

        st1 = Document.model_validate(
            {
                "fields": {
                    "statement_date": {
                        "value": "123",
                    },
                    "meters": {
                        "fields": {
                            "meter_number": {
                                "value": "456",
                            },
                        },
                    },
                },
            },
            context={
                "prompt_manager": manager,
            },
        )

        self.maxDiff = None
        self.assertEqual(
            st1.model_dump(
                serialize_as_any=True,
                exclude_none=True,
                exclude={
                    "fields": {
                        "__all__": {
                            "prompt": True,
                            "fields": {"__all__": {"prompt": True}},
                        }
                    }
                },
            ),
            doc.model_dump(serialize_as_any=True, exclude_none=True),
        )

    def test_document_preserves_fixed_and_custom_readback_fields(self) -> None:
        seen: typing.List[typing.Tuple[str, typing.Any]] = []

        class CaptureDocument(Document):
            def add(self, k: str, value: typing.Any) -> typing.Union[str, None]:
                seen.append((k, value))
                return None

        source = TestSource(SAMPLE_YAML_1)
        manager = PromptManager(cache_source=source, config_source=source)
        xray = XRayDocument.model_validate(
            {
                "chunks": [
                    {
                        "chunkKeywords": '{"fixed_chunk":"yes"}',
                        "sectionSummary": '{"fixed_section":"yes"}',
                        "fileSummary": '{"fixed_file":"yes"}',
                        "customChunkOutputs": {"line_item_labels": {"label": {"custom_chunk": "Water service"}}},
                        "customSectionOutputs": {"section_codes": {"code": {"custom_section": "UTILITY"}}},
                    }
                ],
                "customDocumentOutputs": {"document_flags": {"needs_review": {"custom_document": False}}},
                "documentPages": [],
                "sourceUrl": "https://example.com/doc.pdf",
            }
        )

        doc = CaptureDocument()
        doc.load_xray(
            req=_make_request(),
            xray=xray,
            prompt_manager=manager,
        )

        self.assertIn(("fixed_chunk", "yes"), seen)
        self.assertIn(("fixed_section", "yes"), seen)
        self.assertIn(("fixed_file", "yes"), seen)
        self.assertIn(("custom_chunk", "Water service"), seen)
        self.assertIn(("custom_section", "UTILITY"), seen)
        self.assertIn(("custom_document", False), seen)

    def test_document_routes_custom_outputs_to_final_workflow_paths(self) -> None:
        source = TestSource(CUSTOM_WORKFLOW_YAML)
        manager = PromptManager(cache_source=source, config_source=source)
        xray = XRayDocument.model_validate(
            {
                "chunks": [
                    {
                        "customChunkOutputs": {
                            "line_item_labels": {
                                "label": "Water service",
                                "_workflowResult": {"status": "completed", "value": {"flag": False}},

                            }
                        },
                    }
                ],
                "documentPages": [],
                "sourceUrl": "https://example.com/doc.pdf",
            }
        )

        doc = Document()
        doc.load_xray(
            req=_make_request(),
            xray=xray,
            prompt_manager=manager,
        )

        self.assertEqual(set(doc.fields), {"line_items"})
        self.assertIn("line_items", doc.fields)
        line_items = doc.fields["line_items"]
        self.assertIsInstance(line_items, list)
        if isinstance(line_items, list):
            self.assertEqual(len(line_items), 1)
            item = line_items[0]
            self.assertIsInstance(item, Group)
            if isinstance(item, Group):
                description = item.fields["description"]
                self.assertIsInstance(description, ExtractedField)
                if isinstance(description, ExtractedField):
                    self.assertEqual(description.value, "Water service")

    def test_document_routes_repeated_custom_outputs_to_one_row(self) -> None:
        source = TestSource(CUSTOM_REPEATED_WORKFLOW_YAML)
        manager = PromptManager(cache_source=source, config_source=source)
        xray = XRayDocument.model_validate(
            {
                "chunks": [
                    {
                        "customChunkOutputs": {
                            "charge_labels": {
                                "charge_description": "Water service",
                                "charge_amount": 12.34,
                            }
                        },
                    }
                ],
                "documentPages": [],
                "sourceUrl": "https://example.com/doc.pdf",
            }
        )

        doc = Document()
        doc.load_xray(
            req=_make_request(),
            xray=xray,
            prompt_manager=manager,
        )

        invoice = doc.fields["invoice"]
        self.assertIsInstance(invoice, Group)
        if isinstance(invoice, Group):
            charges = invoice.fields["charges"]
            self.assertIsInstance(charges, list)
            if isinstance(charges, list):
                self.assertEqual(len(charges), 1)
                charge = charges[0]
                self.assertIsInstance(charge, Group)
                if isinstance(charge, Group):
                    self.assertEqual(
                        charge.fields["description"],
                        ExtractedField(value="Water service"),
                    )
                    self.assertEqual(
                        charge.fields["amount"],
                        ExtractedField(value=12.34),
                    )

    def test_document_reassembles_complete_compiled_destination_trees(self) -> None:
        source = TestSource(CUSTOM_COMPLETE_PATH_WORKFLOW_YAML)
        manager = PromptManager(cache_source=source, config_source=source)
        xray = XRayDocument.model_validate(
            {
                "chunks": [
                    {
                        "customChunkOutputs": {
                            "root_fields_step": {
                                "root_scalar": "root scalar",
                                "root_nested": "root nested",
                            },
                            "grouped_fields_step": {
                                "grouped_nested": "grouped nested",
                            },
                            "repeated_fields_step": {
                                "_records": [
                                    {"repeated_nested": "first"},
                                    {"repeated_nested": "second"},
                                ]
                            },
                        }
                    }
                ],
                "documentPages": [],
                "sourceUrl": "https://example.com/doc.pdf",
            }
        )

        doc = Document()
        doc.load_xray(
            req=_make_request(),
            xray=xray,
            prompt_manager=manager,
        )

        root_scalar = doc.fields["root_scalar"]
        self.assertIsInstance(root_scalar, ExtractedField)
        if isinstance(root_scalar, ExtractedField):
            self.assertEqual(root_scalar.value, "root scalar")

        root_object = doc.fields["root_object"]
        self.assertIsInstance(root_object, Group)
        if isinstance(root_object, Group):
            root_nested = root_object.fields["root_nested"]
            self.assertIsInstance(root_nested, ExtractedField)
            if isinstance(root_nested, ExtractedField):
                self.assertEqual(root_nested.value, "root nested")

        grouped_fields = doc.fields["grouped_fields"]
        self.assertIsInstance(grouped_fields, Group)
        if isinstance(grouped_fields, Group):
            grouped_object = grouped_fields.fields["grouped_object"]
            self.assertIsInstance(grouped_object, Group)
            if isinstance(grouped_object, Group):
                grouped_nested = grouped_object.fields["grouped_nested"]
                self.assertIsInstance(grouped_nested, ExtractedField)
                if isinstance(grouped_nested, ExtractedField):
                    self.assertEqual(grouped_nested.value, "grouped nested")

        repeated_fields = doc.fields["repeated_fields"]
        self.assertIsInstance(repeated_fields, list)
        if isinstance(repeated_fields, list):
            self.assertEqual(len(repeated_fields), 2)
            repeated_values: typing.List[typing.Any] = []
            for row in repeated_fields:
                if not isinstance(row, Group):
                    continue
                repeated_object = row.fields.get("repeated_object")
                if not isinstance(repeated_object, Group):
                    continue
                repeated_nested = repeated_object.fields.get("repeated_nested")
                if isinstance(repeated_nested, ExtractedField):
                    repeated_values.append(repeated_nested.value)
            self.assertEqual(repeated_values, ["first", "second"])

    def test_document_routes_direct_list_custom_outputs_to_rows(self) -> None:
        source = TestSource(CUSTOM_REPEATED_WORKFLOW_YAML)
        manager = PromptManager(cache_source=source, config_source=source)
        xray = XRayDocument.model_validate(
            {
                "chunks": [
                    {
                        "customChunkOutputs": {
                            "charge_labels": [
                                {
                                    "charge_description": "Water service",
                                    "charge_amount": 12.34,
                                },
                                {
                                    "charge_description": "Sewer service",
                                    "charge_amount": 5.67,
                                },
                            ]
                        },
                    }
                ],
                "documentPages": [],
                "sourceUrl": "https://example.com/doc.pdf",
            }
        )

        doc = Document()
        doc.load_xray(
            req=_make_request(),
            xray=xray,
            prompt_manager=manager,
        )

        invoice = doc.fields["invoice"]
        self.assertIsInstance(invoice, Group)
        if isinstance(invoice, Group):
            charges = invoice.fields["charges"]
            self.assertIsInstance(charges, list)
            if isinstance(charges, list):
                self.assertEqual(len(charges), 2)
                first = charges[0]
                second = charges[1]
                self.assertIsInstance(first, Group)
                self.assertIsInstance(second, Group)
                if isinstance(first, Group) and isinstance(second, Group):
                    self.assertEqual(
                        first.fields["description"],
                        ExtractedField(value="Water service"),
                    )
                    self.assertEqual(
                        first.fields["amount"],
                        ExtractedField(value=12.34),
                    )
                    self.assertEqual(
                        second.fields["description"],
                        ExtractedField(value="Sewer service"),
                    )
                    self.assertEqual(
                        second.fields["amount"],
                        ExtractedField(value=5.67),
                    )

    def test_document_routes_records_wrapped_custom_outputs_to_rows(self) -> None:
        source = TestSource(CUSTOM_REPEATED_WORKFLOW_YAML)
        manager = PromptManager(cache_source=source, config_source=source)
        xray = XRayDocument.model_validate(
            {
                "chunks": [
                    {
                        "customChunkOutputs": {
                            "charge_labels": {
                                "_records": [
                                    {
                                        "charge_description": "Water service",
                                        "charge_amount": 12.34,
                                    },
                                    {
                                        "charge_description": "Sewer service",
                                        "charge_amount": 5.67,
                                    },
                                ]
                            }
                        },
                    }
                ],
                "documentPages": [],
                "sourceUrl": "https://example.com/doc.pdf",
            }
        )

        doc = Document()
        doc.load_xray(
            req=_make_request(),
            xray=xray,
            prompt_manager=manager,
        )

        invoice = doc.fields["invoice"]
        self.assertIsInstance(invoice, Group)
        if isinstance(invoice, Group):
            charges = invoice.fields["charges"]
            self.assertIsInstance(charges, list)
            if isinstance(charges, list):
                self.assertEqual(len(charges), 2)
                first = charges[0]
                second = charges[1]
                self.assertIsInstance(first, Group)
                self.assertIsInstance(second, Group)
                if isinstance(first, Group) and isinstance(second, Group):
                    self.assertEqual(
                        first.fields["description"],
                        ExtractedField(value="Water service"),
                    )
                    self.assertEqual(
                        first.fields["amount"],
                        ExtractedField(value=12.34),
                    )
                    self.assertEqual(
                        second.fields["description"],
                        ExtractedField(value="Sewer service"),
                    )
                    self.assertEqual(
                        second.fields["amount"],
                        ExtractedField(value=5.67),
                    )

    def test_document_dedupes_section_records_copied_to_multiple_chunks(self) -> None:
        source = TestSource(CUSTOM_REPEATED_SECTION_WORKFLOW_YAML)
        manager = PromptManager(cache_source=source, config_source=source)
        copied_section_outputs = {
            "section_charge_labels": {
                "_records": [
                    {
                        "charge_description": "Water service",
                        "charge_amount": 12.34,
                    },
                ]
            }
        }
        xray = XRayDocument.model_validate(
            {
                "chunks": [
                    {
                        "chunkId": "chunk-1",
                        "customSectionOutputs": copied_section_outputs,
                    },
                    {
                        "chunkId": "chunk-2",
                        "customSectionOutputs": copied_section_outputs,
                    },
                ],
                "documentPages": [],
                "sourceUrl": "https://example.com/doc.pdf",
            }
        )

        doc = Document()
        doc.load_xray(
            req=_make_request(),
            xray=xray,
            prompt_manager=manager,
        )

        invoice = doc.fields["invoice"]
        self.assertIsInstance(invoice, Group)
        if isinstance(invoice, Group):
            charges = invoice.fields["charges"]
            self.assertIsInstance(charges, list)
            if isinstance(charges, list):
                self.assertEqual(len(charges), 1)
                charge = charges[0]
                self.assertIsInstance(charge, Group)
                if isinstance(charge, Group):
                    self.assertEqual(
                        charge.fields["description"],
                        ExtractedField(value="Water service"),
                    )
                    self.assertEqual(
                        charge.fields["amount"],
                        ExtractedField(value=12.34),
                    )

    def test_document_routes_document_outputs_copied_to_chunks_once(self) -> None:
        source = TestSource(CUSTOM_REPEATED_DOCUMENT_WORKFLOW_YAML)
        manager = PromptManager(cache_source=source, config_source=source)
        copied_document_outputs = {
            "document_charge_labels": {
                "_records": [
                    {
                        "charge_description": "Water service",
                        "charge_amount": 12.34,
                    },
                ]
            }
        }
        xray = XRayDocument.model_validate(
            {
                "chunks": [
                    {
                        "chunkId": "chunk-1",
                        "customDocumentOutputs": copied_document_outputs,
                    },
                    {
                        "chunkId": "chunk-2",
                        "customDocumentOutputs": copied_document_outputs,
                    },
                ],
                "documentPages": [],
                "sourceUrl": "https://example.com/doc.pdf",
            }
        )

        doc = Document()
        doc.load_xray(
            req=_make_request(),
            xray=xray,
            prompt_manager=manager,
        )

        invoice = doc.fields["invoice"]
        self.assertIsInstance(invoice, Group)
        if isinstance(invoice, Group):
            charges = invoice.fields["charges"]
            self.assertIsInstance(charges, list)
            if isinstance(charges, list):
                self.assertEqual(len(charges), 1)
                charge = charges[0]
                self.assertIsInstance(charge, Group)
                if isinstance(charge, Group):
                    self.assertEqual(
                        charge.fields["description"],
                        ExtractedField(value="Water service"),
                    )
                    self.assertEqual(
                        charge.fields["amount"],
                        ExtractedField(value=12.34),
                    )


class TestDocumentRequest(unittest.TestCase):
    def test_expired_image_grant_requires_fresh_presentation(self) -> None:
        import json
        from tempfile import TemporaryDirectory
        from unittest.mock import Mock

        import urllib3

        from groundx.extract.classes.groundx import GroundXDocument

        gateway = "https://files.test/xray.json?view=links"
        old = "https://store.test/page.png?X-Amz-Signature=expired-secret"
        fresh = "https://store.test/page.png?X-Amz-Signature=fresh-secret"
        buffer = BytesIO()
        Image.new("RGB", (2, 3), color="red").save(buffer, format="PNG")
        responses = []
        for url, status, body in (
            (gateway, 200, json.dumps({"chunks": [], "sourceUrl": old}).encode()),
            (old, 403, b"expired"),
            (gateway, 200, json.dumps({"chunks": [], "sourceUrl": fresh}).encode()),
            (fresh, 200, buffer.getvalue()),
        ):
            response = requests.Response()
            response.status_code = status
            response.url = url
            response.raw = urllib3.HTTPResponse(body=BytesIO(body), preload_content=False)
            responses.append(response)
        upload = Mock()
        auth: typing.Dict[str, typing.Any] = {
            "api_key": "private-api-key",
            "trusted_file_roots": ("https://files.test",),
        }
        with TemporaryDirectory() as directory, patch("requests.get", side_effect=responses) as get:
            gx = GroundXDocument(base_url="https://legacy.test", document_id="D", task_id="T")
            first = gx.xray(cache_dir=Path(directory), xray_url=gateway, upload=upload, **auth)
            request = _make_request()
            with self.assertRaises(RuntimeError):
                request.load_images([first.sourceUrl], upload=upload, **auth)
            refreshed = gx.xray(cache_dir=Path(directory), xray_url=gateway, upload=upload, **auth)
            images = request.load_images([refreshed.sourceUrl], upload=upload, **auth)
            self.assertEqual([image.size for image in images], [(2, 3)])
            self.assertEqual([call.args[0] for call in get.call_args_list], [gateway, old, gateway, fresh])
            self.assertEqual(get.call_args_list[1].kwargs["headers"], {})
            self.assertEqual(get.call_args_list[3].kwargs["headers"], {})
            self.assertFalse((Path(directory) / "D-xray.json").exists())
        upload.get_object.assert_not_called()

    def test_native_image_grant_uses_exact_get_without_storage_or_head(self) -> None:
        from unittest.mock import Mock

        import urllib3

        for url in ("https://files.test/page.png?X-Amz-Signature=native-secret&X-Amz-Credential=user%2Fscope", "https://files.test/_groundx/file-link/native-secret"):
            buffer = BytesIO()
            Image.new("RGB", (2, 3), color="red").save(buffer, format="PNG")
            response = requests.Response()
            response.status_code = 200
            response.url = url
            response.raw = urllib3.HTTPResponse(body=BytesIO(buffer.getvalue()), preload_content=False)
            upload = Mock()
            with (
                patch("requests.get", return_value=response) as get,
                patch("requests.head") as head,
                patch("builtins.print") as log,
            ):
                try:
                    images = _make_request().load_images(
                        [url],
                        upload=upload,
                        api_key="private-api-key",
                        customer_key="customer-context",
                        trusted_file_roots=("https://files.test",),
                    )
                except TypeError as error:
                    self.fail(f"Page reader cannot consume protected or native links: {error}")
            self.assertEqual([image.size for image in images], [(2, 3)])
            self.assertEqual(get.call_args.args, (url,))
            self.assertEqual(get.call_args.kwargs.get("headers"), {} if "?" in url else {"X-API-Key": "private-api-key", "X-Customer-Key": "customer-context"})
            upload.get_object.assert_not_called()
            head.assert_not_called()
            self.assertNotIn("native-secret", repr(log.call_args_list))
            self.assertNotIn("private-api-key", repr(log.call_args_list))
            self.assertTrue(response.raw.closed)

    def test_protected_image_uses_owner_headers_without_storage_shortcut(self) -> None:
        from unittest.mock import Mock

        import urllib3

        url = "https://files.test/owned/page.png"
        buffer = BytesIO()
        Image.new("RGB", (2, 3), color="blue").save(buffer, format="PNG")
        response = requests.Response()
        response.status_code = 200
        response.url = url
        response.raw = urllib3.HTTPResponse(body=BytesIO(buffer.getvalue()), preload_content=False)
        upload = Mock()
        with patch("requests.get", return_value=response) as get:
            try:
                images = _make_request().load_images(
                    [url],
                    upload=upload,
                    api_key="private-api-key",
                    trusted_file_roots=("https://files.test/owned",),
                )
            except TypeError as error:
                self.fail(f"Page reader cannot consume protected links: {error}")
        self.assertEqual([image.size for image in images], [(2, 3)])
        self.assertEqual(get.call_args.kwargs.get("headers"), {"X-API-Key": "private-api-key"})
        upload.get_object.assert_not_called()

    def test_load_images_cached(self) -> None:
        urls: typing.List[str] = [
            "http://example.com/page1.png",
            "http://example.com/page2.png",
        ]

        red_img = Image.new("RGB", (10, 10), color="red")
        buf = BytesIO()
        red_img.save(buf, format="PNG")

        st = _make_request()
        st.page_images = [red_img, red_img]
        st.page_image_dict = {
            urls[0]: 0,
            urls[1]: 1,
        }
        st.load_images(urls)
        self.assertEqual(len(st.page_images), 2)
        self.assertEqual(len(st.page_image_dict), 2)

    def test_load_images_download(self) -> None:
        urls = ["http://example.com/page1.png", "http://example.com/page2.png"]

        red_img = Image.new("RGB", (10, 10), color="red")
        buf = BytesIO()
        red_img.save(buf, format="PNG")
        img_bytes = buf.getvalue()

        class TestResp:
            content = img_bytes

            def raise_for_status(self) -> None:
                pass

        with patch("requests.get", return_value=TestResp()):
            st = _make_request()
            st.load_images(urls)

            self.assertEqual(len(st.page_images), 2)
            self.assertEqual(len(st.page_image_dict), 2)
            for img in st.page_images:
                self.assertIsInstance(img, Image.Image)
                self.assertEqual(img.size, (10, 10))

    def test_load_images_uses_bounded_http_timeout(self) -> None:
        urls = ["http://example.com/page1.png"]

        red_img = Image.new("RGB", (10, 10), color="red")
        buf = BytesIO()
        red_img.save(buf, format="PNG")
        img_bytes = buf.getvalue()

        class TestResp:
            content = img_bytes

            def raise_for_status(self) -> None:
                pass

        with patch("requests.get", return_value=TestResp()) as get:
            st = _make_request()
            st.load_images(urls)

        self.assertEqual(get.call_args.kwargs["timeout"], (5.0, 30.0))

    def test_load_images_uses_bounded_object_store_timeout(self) -> None:
        from types import SimpleNamespace

        from groundx.extract.services.upload import Upload

        red_img = Image.new("RGB", (10, 10), color="red")
        buf = BytesIO()
        red_img.save(buf, format="PNG")

        class RecordingUpload:
            storage_key = Upload.storage_key

            def __init__(self) -> None:
                self.kwargs: typing.Dict[str, float] = {}
                self.settings = SimpleNamespace(upload=SimpleNamespace(bucket="eyelevel", url="https://files.test/prefix", url_aliases=["https://old.test/prefix"]))
                self.paths: typing.List[str] = []

            def get_object(self, _path: str, **kwargs: float) -> bytes:
                self.kwargs = kwargs
                self.paths.append(_path)
                return buf.getvalue()

        upload = RecordingUpload()
        st = _make_request()
        with patch("requests.get") as get:
            images = st.load_images(
                ["s3://eyelevel/layout/page1.png", "https://old.test/prefix/layout/page1.png"],
                upload=typing.cast(typing.Any, upload),
            )

        self.assertEqual(len(images), 2)
        self.assertEqual(upload.paths, ["s3://eyelevel/layout/page1.png", "s3://eyelevel/layout/page1.png"])
        self.assertEqual(
            upload.kwargs,
            {
                "connect_timeout_seconds": 5.0,
                "read_timeout_seconds": 20.0,
                "total_timeout_seconds": 25.0,
            },
        )
        get.assert_not_called()

    def test_load_images_timeout_is_bounded(self) -> None:
        urls = ["http://example.com/page1.png"]

        with (
            patch("requests.get", side_effect=requests.Timeout("stalled")) as get,
            patch("groundx.extract.services.http.time.sleep"),
        ):
            st = _make_request()
            with self.assertRaises(RuntimeError) as cm:
                st.load_images(urls)

        self.assertEqual(get.call_count, 2)
        self.assertIn("after 2 attempts", str(cm.exception))

    def test_load_images_error(self) -> None:
        urls = ["http://example.com/page1.png", "http://example.com/page2.png"]

        st = _make_request()
        st.load_images(urls, should_sleep=False)
        self.assertEqual(len(st.page_images), 0)
        self.assertEqual(len(st.page_image_dict), 0)
