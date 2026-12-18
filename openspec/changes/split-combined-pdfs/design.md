# GroundX Python readback

## Context

[`documents.get_extract`](https://github.com/eyelevelai/groundx-python/blob/660637932605c55237ffcc4a5ebb430246be96c3/src/groundx/documents/client.py#L632-L664) already accepts an array. Its result is authoritative. [`XRayDocument.get_extract`](https://github.com/eyelevelai/groundx-python/blob/660637932605c55237ffcc4a5ebb430246be96c3/src/groundx/extract/classes/groundx.py#L260-L272) serializes local diagnostic data. It has a different purpose.

## Goals / Non-Goals

Cashbot finds document boundaries. The SDK validates and selects the saved ranges. Extraction Agents runs the workflow for each document. Keep the existing API and workflow compiler.

## Decisions

1. **Workflow.** Fern generates the fields for `WorkflowSteps` and `DocumentXray`. Preserve [raw YAML submission](https://github.com/eyelevelai/groundx-python/blob/660637932605c55237ffcc4a5ebb430246be96c3/src/groundx/ingest.py#L517-L595). [Workflow readback](https://github.com/eyelevelai/groundx-python/blob/660637932605c55237ffcc4a5ebb430246be96c3/src/groundx/extract/workflows.py#L141-L190) prefers typed steps and falls back to embedded settings. Typed attributes use snake case. Keep hyphenated wire keys and preserve the exact embedded `extract`. The [compatibility reader](https://github.com/eyelevelai/groundx-python/blob/660637932605c55237ffcc4a5ebb430246be96c3/src/groundx/extract/prompt/utility.py#L1926-L1957) already carries fixed steps and the server's version 2 hash. Keep server metadata authoritative.
2. **Stored X-Ray.** Parse stored ranges with `DocumentPart` beside `DocumentPage` and `Chunk`. The extraction worker reads the file directly. It needs valid offsets and nonempty chunk ranges even before Fern generates the API client. Reuse `GroundXDocument.xray` for request loads. Validate contiguous page and chunk ranges once, allowing a shared cover. Select a view using the recorded offsets. Keep the source URL, page numbers and part outputs. Omit the parent classification and ranges. Preserve wire aliases in diagnostic output.
3. **Single-document readers.** Extend [`_GET_ALIASES`](https://github.com/eyelevelai/groundx-python/blob/660637932605c55237ffcc4a5ebb430246be96c3/src/groundx/extract/custom_outputs.py#L145-L164) with `documentParts` and `document_parts`. Use one private check via `_get` at the start of `reassemble_custom_outputs_from_xray` and [`Document.load_xray`](https://github.com/eyelevelai/groundx-python/blob/660637932605c55237ffcc4a5ebb430246be96c3/src/groundx/extract/classes/document.py#L274-L298). A non-null descriptor collection raises `ValueError` directing callers to `documents.get_extract()`. The public alias already delegates. Each worker view omits parent descriptors. A classifier result alone is ordinary input.

## Risks / Trade-offs

Older optional readers can silently combine fields. Upgrade before feeding split parents to local helpers. The hosted worker handles parent data before calling single-document helpers, using the updated SDK. On rollback, retain readers for saved documents.

[`.fernignore`](https://github.com/eyelevelai/groundx-python/blob/660637932605c55237ffcc4a5ebb430246be96c3/.fernignore) protects `src/groundx/extract/`, `tests/custom/`, `tests/extract/`, `README.md`, `CHANGELOG.md` and `openspec/`. Only those paths change here. The Fern release generates the public models, clients, exports and `reference.md` from `eyelevel-fern-config`. Test the stored X-Ray reader against both the current SDK and an isolated Fern preview.
