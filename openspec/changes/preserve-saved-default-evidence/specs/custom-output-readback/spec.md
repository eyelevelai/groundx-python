## ADDED Requirements

### Requirement: Reassembly can retain evidence for saved defaults

The SDK SHALL optionally carry the presence of supplied values and generated
empty collections alongside the existing reassembly result for opted-in
default paths. Ordinary result values, diagnostics and relationship matching
SHALL retain their existing semantics.

#### Scenario: A supplied empty value retains its evidence

- **GIVEN** a versioned X-Ray and a requested default path whose repeated route supplies an empty value
- **WHEN** the SDK assembles and places that record
- **THEN** the save caller receives the observation correlated with that record
- **AND** the normal output and diagnostics are unchanged.

#### Scenario: A document-level empty collection carries no parent identity

- **GIVEN** a relationship's child step returns a successful empty record list
- **WHEN** the SDK reassembles the relationship
- **THEN** its save evidence identifies the explicit empty result
- **AND** it supplies no fabricated parent identity.

### Requirement: One SDK serializer applies final workflow defaults

The SDK SHALL provide a generic final-output serializer that applies compiled
workflow defaults and validates containers from the completed output tree.
It SHALL preserve supplied values and place defaults only at confirmed
missing fields under existing parents.

#### Scenario: Final serialization preserves supplied values

- **GIVEN** a completed output tree with authored defaults and resolved presence
- **WHEN** a caller requests final JSON
- **THEN** confirmed missing fields receive the configured defaults
- **AND** supplied values stay intact.
