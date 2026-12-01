## Why

The SDK's reassembled output loses distinctions needed to apply an authored
default. The repeated-route filter drops supplied null and empty values, and
relationship assembly generates empty arrays. Extraction Agents needs the
distinction after matching and QA.

## What Changes

- Expose optional save evidence for opted-in defaults through the existing
  route traversal, row correlation and relationship matcher.
- Accept Cashbot's optional X-Ray evidence through the hand-written X-Ray
  models. Leave standard reassembly and public final values intact.
- Provide one generic final-output serializer for path traversal, saved
  defaults, container validation and JSON encoding.

## Impact

Cashbot owns the compiled rules and X-Ray evidence in
`compile-saved-output-defaults`. Extraction Agents supplies the completed
output tree, rules and resolved evidence to the SDK serializer after its
custom processing. Existing SDK reassembly callers retain the same standard
result. No data migration. Disabling the opted-in workflow revision rolls
back use of the new rule. Open design questions: none for this scope.
