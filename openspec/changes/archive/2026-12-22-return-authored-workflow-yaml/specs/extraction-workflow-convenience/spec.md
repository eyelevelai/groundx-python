## ADDED Requirements

### Requirement: Return stored workflow source in Python

`GroundX` and `AsyncGroundX` SHALL return a string for `workflows.get(id, format="yaml")` when the API returns authored YAML. The SDK SHALL preserve request options and leave JSON reads on the generated workflow client.

#### Scenario: Read stored YAML

- **WHEN** the API returns HTTP 200 with `application/x-yaml` or `application/yaml`
- **THEN** the caller receives the original text including comments, whitespace and line endings

#### Scenario: Read workflow settings

- **WHEN** the caller omits the format or selects `json`
- **THEN** the caller receives a `WorkflowResponse`

#### Scenario: Source is unavailable

- **WHEN** the server rejects a YAML request or returns a non-YAML body
- **THEN** the SDK raises `ApiError` with the response status and body without fetching another representation
