## Where evidence belongs

`src/groundx/extract/custom_outputs.py` is identical across SDK 4.1.6 and
`d1181564` for the affected code. `_custom_route_values()` sees supplied
empty values before the repeated route filter drops them. Record that
observation using the same route, container identity and record key used
to assemble the value. Read Cashbot's sparse observations for losses in flat
replies. Extend the hand-written `XRayDocument`/chunk models in
`src/groundx/extract/classes/groundx.py` so model validation retains the
optional version and evidence.

Attach observations to the existing assembled record during correlation,
dedupe and relationship placement. Return the evidence separately from
`final_output` for the opted-in save caller. Include a document-level
collection observation when a step explicitly returned an empty list, or
when the relationship created an empty list from missing input. Carry only
facts needed for requested default paths. The worker consumes evidence at
hydration, before its own reordering or merges. Existing diagnostic
`final_record_provenance` paths are positional and cannot serve as row IDs
after that point.

Keep ordinary route selection, `final_output`, diagnostics, required-field
checks and match inputs intact. Evidence does not create a row or turn an
invalid observation into a valid one. If multiple observations cannot be
attributed to the selected row with the existing correlation, leave that
evidence unresolved. Avoid another parser, matcher, or public result
serialization path.

## Generic final JSON

Add an SDK function `serialize_final_output(output, rules, presence,
indent=None)`. Take a freshly assembled JSON tree, compiled final-path rules
and presence resolved against that tree. Move the generic path walking and
validation now in the draft worker's `apply_output_containers()` into this
implementation. Keep compatibility for older container rules. The SDK needs
no `Statement`, meter/charge policy, prompt manager or Celery state.

Visit parents before children. Apply a default only to a confirmed missing
field. Preserve supplied values, including allowed null and explicit empties.
Keep declared container validation and generic unmatched-array omission from
the prior worker behavior. Encode the caller's fresh output tree with its
existing indentation and sorted keys. Copy inserted default values so callers
can reuse their rules. SDK reassembly keeps its existing output and behavior.

```mermaid
sequenceDiagram
    participant X as Typed X-Ray
    participant R as Existing SDK reassembly
    participant W as Extraction worker
    X->>R: Custom outputs and optional source evidence
    R->>R: Existing correlation and matching
    R-->>W: Existing result plus optional save evidence
    W->>W: Attach evidence before typed merges and QA
    W->>R: Completed JSON tree, compiled rules and resolved presence
    R-->>W: Final serialized JSON
```

Verify identical standard output on the existing protected replay. The
Extraction Agents owner tests with an SDK build from the reviewed source
before pinning the released version. The human release owner publishes via
`eyelevel-fern-config` after SDK merge per `CONTRIBUTING.md`.
