# GroundX Python readback

## Context

[`documents.get_extract`](https://github.com/eyelevelai/groundx-python/blob/660637932605c55237ffcc4a5ebb430246be96c3/src/groundx/documents/client.py#L632-L664) already accepts an array. Its result is authoritative. [`XRayDocument.get_extract`](https://github.com/eyelevelai/groundx-python/blob/660637932605c55237ffcc4a5ebb430246be96c3/src/groundx/extract/classes/groundx.py#L260-L272) serializes local diagnostic data. It has a different purpose.

## Goals / Non-Goals

Preserve the server response. Keep Python's single-document reassembly separate from the hosted worker's splitting and reconciliation. No Python classifier, page slicing, new endpoint, local workflow compiler or SDK pin change in the worker.

## Decisions

1. **Workflow.** Fern generates the fields for `WorkflowSteps` and `DocumentXray`. Preserve [raw YAML submission](https://github.com/eyelevelai/groundx-python/blob/660637932605c55237ffcc4a5ebb430246be96c3/src/groundx/ingest.py#L517-L595). [Workflow readback](https://github.com/eyelevelai/groundx-python/blob/660637932605c55237ffcc4a5ebb430246be96c3/src/groundx/extract/workflows.py#L141-L190) prefers typed steps and falls back to embedded settings. Typed attributes use snake case. Keep hyphenated wire keys and preserve the exact embedded `extract`. The [compatibility reader](https://github.com/eyelevelai/groundx-python/blob/660637932605c55237ffcc4a5ebb430246be96c3/src/groundx/extract/prompt/utility.py#L1926-L1957) already carries fixed steps and the server's version 2 hash. Keep server metadata authoritative.
2. **Stored X-Ray.** The separate [`XRayDocument`](https://github.com/eyelevelai/groundx-python/blob/660637932605c55237ffcc4a5ebb430246be96c3/src/groundx/extract/classes/groundx.py#L166-L225) ignores unknown keys. Declare optional `documentParts` as a list of raw descriptor mappings, matching its existing storage conventions. Keep wire names and original offsets through download, cache and serialization. Leave validation and slicing with Extraction Agents.
3. **Single-document readers.** Extend [`_GET_ALIASES`](https://github.com/eyelevelai/groundx-python/blob/660637932605c55237ffcc4a5ebb430246be96c3/src/groundx/extract/custom_outputs.py#L145-L164) with `documentParts` and `document_parts`. Use one private check via `_get` at the start of `reassemble_custom_outputs_from_xray` and [`Document.load_xray`](https://github.com/eyelevelai/groundx-python/blob/660637932605c55237ffcc4a5ebb430246be96c3/src/groundx/extract/classes/document.py#L274-L298). A non-null descriptor collection raises `ValueError` directing callers to `documents.get_extract()`. The public alias already delegates. Each worker view omits parent descriptors. A classifier result alone is ordinary input.

## Risks / Trade-offs

Older optional readers can silently combine fields. Upgrade before feeding split parents to local helpers. The hosted worker handles parent data before calling single-document helpers, including with its existing pin. On rollback, retain readers for saved documents.

[`.fernignore`](https://github.com/eyelevelai/groundx-python/blob/660637932605c55237ffcc4a5ebb430246be96c3/.fernignore) protects `src/groundx/extract/`, `tests/custom/`, `tests/extract/`, `README.md`, `CHANGELOG.md` and `openspec/`. Regenerate public models, clients and `reference.md` from `eyelevel-fern-config`.
