## ADDED Requirements

### Requirement: Preserve optional PDF workflow settings

The SDK SHALL submit extraction YAML unchanged and retain optional `doc-classify` and `doc-split` settings in server workflow readback. Absent steps MUST stay disabled.

#### Scenario: Conditional split

- **GIVEN** a complete authored workflow with both steps and `when: {source: doc-classify, field: combined, equals: "yes"}`
- **WHEN** the client submits the YAML and loads the saved extraction definition
- **THEN** the workflow retains the condition, string value, configured prompts, engine settings and server metadata version and hash

#### Scenario: Fixed steps without extraction

- **GIVEN** a structured workflow request with the fixed steps alone
- **WHEN** the generated client serializes the request
- **THEN** the wire keys are hyphenated and the client adds neither `extract` nor `metadataVersion`
- **AND** loading an extraction definition without extraction settings still raises `ValueError`

#### Scenario: Classification alone

- **GIVEN** a replacement workflow omitting the split step
- **WHEN** the server returns it without `doc-split`
- **THEN** readback preserves the classifier and does not restore a previous split condition
