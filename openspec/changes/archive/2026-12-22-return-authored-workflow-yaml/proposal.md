# Return the stored workflow YAML in Python

## Why

The API returns authored YAML for `workflows.get(id, format="yaml")`. The generated Python client tries to read JSON and raises `ApiError` on a successful response.

## What Changes

The public sync and async clients return the YAML string as stored. Default and explicit JSON requests still return `WorkflowResponse`. No server or schema change is required.

## Impact

This patch affects Python callers requesting YAML. Extraction Agents and the GroundX harness use default or JSON workflow reads and need no migration. The public wrapper, tests, changelog and OpenSpec files are protected by `.fernignore`.

Open questions: none.
