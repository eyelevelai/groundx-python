## 1. SDK evidence

- [x] Agree the optional evidence shape with the Cashbot and Extraction Agents
  OpenSpec plans. Validate a synthetic Cashbot-produced X-Ray through the
  hand-written models.
- [x] Extend existing route and record correlation to retain only requested
  evidence. Verify identical normal output and required-route diagnostics.
- [x] Move the generic final-path/default walker and container validation into
  one SDK serializer. Verify legacy encoding, a missing field and a supplied
  empty value in a focused regression.
- [x] Extend one existing fast reassembly test if it catches loss of evidence.
  Run expanded grouped, relationship, cross-level and producer/SDK round
  trips explicitly locally. Keep existing protected tests and CI jobs.

## 2. Handoff

- [x] Verify the worker can attach source evidence before its own row merges.
- [ ] Hand off version, merged source and test evidence to the human SDK
  release owner. Confirm the released version before worker rollout.

The SDK extraction and protected replay suites passed with the candidate. The
worker consumed real Cashbot compiler and X-Ray writer output for both terminal
save paths. The test-only fixtures were run locally.
