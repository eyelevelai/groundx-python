## 1. Preserve existing workflow and result contracts

- [x] 1.1 Exercise the Fern preview in `tests/custom/test_workflow_template.py`. Check optional `WorkflowSteps` aliases, typed `when` with string `"yes"`, omission on replacement and fixed-only writes without client-supplied version or extraction.
- [x] 1.2 Extend `tests/extract/test_extraction_workflow_definitions.py` with the Cashbot workflow response. Check typed and embedded step readback, exact server hash and unmodified YAML submission. Preserve existing compatibility rules.
- [x] 1.3 Reuse `EXTRACTION_RESULTS` in `tests/custom/test_document_extract_response.py` for two nested results with a repeated ID. Verify typed `document_parts` on `get_xray` using the same mocked transport. Keep ordinary object and row coverage.

## 2. Protect single-document readback

- [x] 2.1 Extend `tests/extract/classes/test_groundx.py`, `tests/extract/classes/test_document.py` and `tests/extract/test_custom_output_reassembly.py` with one shared two-document example. Demonstrate lost descriptors and mixed candidates before changing loaders. Keep classification-only and isolated views working.
- [x] 2.2 Validate generated descriptors in `classes/groundx.py`. Test selected ranges on download and cache reads and reject broken offsets. Share the precondition in `custom_outputs.py` and `classes/document.py`. Verify no document mutation on rejection. Confirm worker views omit parent ranges.
- [x] 2.3 Run focused pytest cases, existing protected replay, typing, lint and line-ending checks. Leave live multi-service checks to the Studio Harness release run. Add no CI jobs.

## 3. Document and release

- [x] 3.1 Update `README.md` under Extraction Workflows and `CHANGELOG.md`. Link to Fern's example. Explain disabled defaults, one object per document in source order, existing flat arrays and the diagnostic-only X-Ray helpers. State which single-document helpers reject a combined parent.
- [ ] 3.2 After merge, the Fern release owner confirms the next minor version, records the merged source revision and verifies the generated package for direct SDK users and Harness examples. Pin the published SDK in Extraction Agents and replay the worker tests before release.

## Local verification

The SDK suite passed 859 tests and 112 subtests with three skips. The wheel and source distribution built locally. Mypy, Ruff on changed files and the line-ending check passed. Published package verification remains with the release owner.
