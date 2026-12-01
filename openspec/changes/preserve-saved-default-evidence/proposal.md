## Why

The worker fills container defaults in saved JSON. Field defaults already exist
in the loaded workflow and need the same behavior.

## What Changes

- Resolve defaults from the existing workflow definition with its compiled
  paths, relationships, and field types.
- Preserve supplied empty values and omissions through existing reassembly.
- Use the worker's final output rule pass in the SDK.

## Impact

Extraction Agents calls the SDK after custom assembly. Cashbot supplies
observations that would otherwise be lost. This requires no workflow
migration or flag. Roll back by restoring the previous SDK and worker.
