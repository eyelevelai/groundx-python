# Preserve combined PDF results in GroundX Python

## Why

The API already returns extraction objects and arrays. The optional Python extraction helpers assume one document per X-Ray. Applying them to a combined parent would merge fields and repeated records from different documents.

## What Changes

- Consume Fern's optional `doc-classify`, `doc-split` and `documentParts` fields. Keep YAML submission, workflow compilation ownership and the `documents.get_extract()` return type unchanged.
- Retain part descriptors on the hand-written X-Ray model. Reject a combined parent at the two single-document loaders before collecting candidates. Point callers to the saved server result.
- Extend the existing SDK examples and regression tests. No local split or additional API method.

## Capabilities

### New Capabilities

None.

### Modified Capabilities

- `custom-output-readback` preserves the parent metadata and prevents cross-document reassembly.
- `extraction-workflow-convenience` preserves optional workflow steps and server metadata.

## Impact

Additive minor release. The new `ValueError` applies only to the new split-parent input. Existing documents retain their behavior. [Design](design.md) and [tasks](tasks.md) distinguish preserved paths from Fern generation.

Coordinate `split-combined-pdfs` with `eyelevel-fern-config`, Cashbot, Studio Harness and Extraction Agents. Direct SDK users and Harness need the regenerated version for typed fields. The hosted worker's own X-Ray reader keeps its existing `groundx==4.2.2` pin usable. No dependency or package configuration changes. No open design questions.
