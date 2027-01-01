# AGENTS.md

Table of contents. Read the route that matches the change; keep durable rules
in the linked docs, not in this entrypoint.

| Topic | Read when |
|---|---|
| [Contributor workflow](CONTRIBUTING.md) | You need setup, tests, release flow, PR guidance, validation, or rules for committed comments. |
| [Draft PRs and required CI](CONTRIBUTING.md#draft-prs-and-required-ci) | You are opening or updating a PR. |
| [`.fernignore`](.fernignore) | Before editing any SDK file. Only `.fernignore`-protected paths are safe to hand-edit here; use it for the generated-vs-hand-written boundary. |
| [File access and ingest](CONTRIBUTING.md#file-access-and-ingest) | You are changing initial policies, private upload, native links or protected transport. |
| [`src/groundx/ingest.py`](src/groundx/ingest.py) | You are changing the hand-written ingest helper. |
| [`src/groundx/extract/`](src/groundx/extract/) | You are changing the hand-written extract helper surface. |
| [Extraction storage settings](CONTRIBUTING.md#extraction-storage-settings) | Before changing `public_read`, bucket provisioning, storage reads, native image signing or URL reuse; separate deployment settings from customer file policies. |
| [Extraction placement contract](openspec/specs/extraction-placement/spec.md) | You are changing extraction YAML parsing, compilation parity, route placement, or GroundX Python's relationship-aware X-Ray/custom-output reassembly. |
| [Custom output readback contract](openspec/specs/custom-output-readback/spec.md) | You are changing custom-output readback, the relationship matcher, or the exported `select_relationship_parent` parent-selection primitive and its `<field>__conflicts` read-side convention. |
| [Extraction fixture replay](CONTRIBUTING.md#extraction-fixture-replay) | Registering a case in Studio Harness, refreshing a fixture, or running the full offline SDK replay of a promoted pack. |
| Workflow authoring path | You are creating, updating, or managing extraction workflows. Follow the canonical statement in the Studio Harness `groundx-extraction-workflows` skill, `references/4_sdk_integration.md` §6 ("One workflow authoring path"). |
| [Testing](CONTRIBUTING.md#testing) | You are choosing where to add or extend regression coverage. |
| [`eyelevel-fern-config`](https://github.com/eyelevelai/eyelevel-fern-config) | You need an API-shape, generated model, endpoint, package metadata, or SDK generation change. |
| [`scripts/check-line-endings.sh`](scripts/check-line-endings.sh) | You need to verify tracked files use LF line endings (run before pushing; also enforced in CI). |
| [Plan and code review](CONTRIBUTING.md) | Before approving or executing nontrivial plans or reviewing tickets and PRs, check source, callers and tests. Use the Studio Harness `engineering-review` skill when available. |
