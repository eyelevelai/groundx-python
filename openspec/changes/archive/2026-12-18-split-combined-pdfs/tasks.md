## 1. Preserve existing workflow and result contracts

- [x] 1.1 Check fixed-step requests in `tests/custom/test_workflow_template.py` before and after generation. Verify the hyphenated keys, string `"yes"`, removal on replacement and absence of `metadataVersion` and `extract`.
- [x] 1.2 Extend `tests/extract/test_extraction_workflow_definitions.py` with the Cashbot workflow response. Check top-level and embedded step readback, exact server hash and unmodified YAML submission. Preserve existing compatibility rules.
- [x] 1.3 Reuse `EXTRACTION_RESULTS` in `tests/custom/test_document_extract_response.py` for two nested results with a repeated ID. Verify `get_xray` preserves `documentParts` before and after generation. Keep ordinary object and row coverage.

## 2. Protect single-document readback

- [x] 2.1 Extend `tests/extract/classes/test_groundx.py`, `tests/extract/classes/test_document.py` and `tests/extract/test_custom_output_reassembly.py` with one shared two-document example. Demonstrate lost descriptors and mixed candidates before changing loaders. Keep classification-only and isolated views working.
- [x] 2.2 Validate stored page and chunk ranges in `classes/groundx.py`. Test selected ranges on download and cache reads and reject broken offsets. Share the precondition in `custom_outputs.py` and `classes/document.py`. Verify no document mutation on rejection. Confirm worker views omit parent ranges.
- [x] 2.3 Run focused pytest cases, existing protected replay, typing, lint and line-ending checks. Leave live multi-service checks to the Studio Harness release run. Add no CI jobs.

## 3. Document and release

- [x] 3.1 Update `README.md` under Extraction Workflows and `CHANGELOG.md`. Link to Fern's example. Explain disabled defaults, one object per document in source order, existing flat arrays and the diagnostic-only X-Ray helpers. State which single-document helpers reject a combined parent.
- [x] 3.2 Verify the merged Fern source, published Python 4.2.3 package and Harness examples.
- [x] 3.3 Pin 4.2.3 in Extraction Agents and replay the worker tests.

## Local verification

The SDK PR changes only files covered by the existing `.fernignore`. [Fern #104](https://github.com/eyelevelai/eyelevel-fern-config/pull/104) generates the public types and workflows client. An isolated preview at `cedf065` passed the typed workflow and X-Ray checks. Extraction Agents loaded both statements separately with the current client and the preview.

The branch and installed preview wheel each passed 859 tests and 112 subtests. All three skipped tests passed in the separate aiohttp run. Both builds passed mypy and produced wheel and source distributions. Ruff on changed files and the line-ending check passed.

## Published package

[Fern 83df438](https://github.com/eyelevelai/eyelevel-fern-config/commit/83df438f1309528a375342b0cc1e4a712f831d47) generated [4.2.3](https://github.com/eyelevelai/groundx-python/tree/4.2.3) at `261e63c` after [#129](https://github.com/eyelevelai/groundx-python/pull/129) merged at `67d6832`. The [PyPI wheel](https://pypi.org/project/groundx/4.2.3/) matched the published SHA-256. All 859 default tests, 112 subtests and three aiohttp tests passed against the wheel.

The [Harness example](https://github.com/EyeLevel-ai/groundx-studio-harness/blob/1c7b582779eec3c2e3989b0600218a52a170945e/skills/groundx-api/references/06-workflows.md#combined-pdfs) sent both workflow steps and the split condition over mocked HTTP. The SDK returned typed `document_parts` and preserved the order of nested extraction results.

[Extraction Agents c2284a5](https://github.com/eyelevelai/extraction-agents/commit/c2284a5e8c04b6dbc71b7a9d2f69147a4a9cb863) pins 4.2.3. The local Python 3.11 run passed 2,168 tests and 190 subtests, including all six saved workflows. All 46 Redis tests passed separately using the Linux worker start method. [Container smoke](https://github.com/eyelevelai/extraction-agents/actions/runs/50231319565/job/154921789716) passed. Worker deployment remains with [Extraction Agents #258](https://github.com/eyelevelai/extraction-agents/pull/258).
