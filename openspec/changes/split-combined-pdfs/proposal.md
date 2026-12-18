# Preserve combined PDF results in GroundX Python

## Why

The API already returns extraction objects and arrays. The optional Python extraction helpers assume one document per X-Ray. Applying them to a combined parent would merge fields and repeated records from different documents.

## What Changes

- Leave public workflow and X-Ray models to [Fern](https://github.com/eyelevelai/eyelevel-fern-config/pull/104). Keep YAML submission, workflow compilation ownership and the `documents.get_extract()` return type unchanged.
- Read `documentParts` alongside `documentPages` in stored X-Ray files. Validate the ranges once and select each document by first page. Reject a combined parent at the two single-document loaders before collecting candidates. Point callers to the saved server result.
- Extend the existing SDK examples and regression tests. No local split or additional API method.

## Capabilities

### New Capabilities

None.

### Modified Capabilities

- `custom-output-readback` preserves the parent metadata and prevents cross-document reassembly.
- `extraction-workflow-convenience` preserves optional workflow steps and server metadata.

## Impact

Additive minor release. The new `ValueError` applies only to the new split-parent input. Existing documents retain their behavior. [Design](design.md) and [tasks](tasks.md) distinguish preserved paths from Fern generation.

Coordinate `split-combined-pdfs` with `eyelevel-fern-config`, Cashbot, Studio Harness and Extraction Agents. Direct SDK users and Harness need the regenerated version for typed fields. Extraction Agents needs the new SDK before deployment. No open design questions.
