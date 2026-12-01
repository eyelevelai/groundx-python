## ADDED Requirements

### Requirement: The SDK applies authored defaults to final extraction JSON

The SDK SHALL resolve configured field and container defaults from the loaded
workflow and apply them after record placement and validation.

#### Scenario: Existing row has a missing field

- **GIVEN** an existing output row and a configured scalar, object, or array default
- **WHEN** a field in the row was omitted
- **THEN** the saved field receives its configured default
- **AND** valid supplied values retain their value and record placement.

#### Scenario: Required extraction is omitted

- **WHEN** complete X-Ray observations show a required source field was omitted
- **THEN** the required-field check fails before defaults are applied.
