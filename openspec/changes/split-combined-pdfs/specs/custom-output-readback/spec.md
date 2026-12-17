## ADDED Requirements

### Requirement: Preserve split metadata and protect single-document readback

The SDK SHALL preserve the optional `documentParts` array in both `documents.get_xray()` and `XRayDocument.download()`. Single-document loaders MUST reject a parent containing non-null part metadata before processing any field.

#### Scenario: Confirmed parent

- **GIVEN** an X-Ray with two document ranges sharing a field name
- **WHEN** `reassemble_custom_outputs_from_xray`, its wrapper `reassemble_custom_outputs` or `Document.load_xray` receives that parent in a supported input shape
- **THEN** it raises `ValueError` directing callers to `documents.get_extract()` before adding pages or candidates
- **AND** raw `documentParts` and generated `document_parts` have the same meaning

#### Scenario: Select one document

- **WHEN** the SDK loads a combined X-Ray from storage or cache
- **THEN** it validates contiguous page and chunk ranges through the end of the file, allowing an initial cover
- **AND** selecting a first page returns only that document's pages, chunks and outputs with original page numbers
- **AND** invalid ranges or an unknown first page fail before extraction

#### Scenario: Classification alone or isolated part

- **GIVEN** absent or null part metadata after classification alone, a scan confirming fewer than two documents, an unresolved split or an isolated part from the extraction worker
- **WHEN** existing loaders read the X-Ray
- **THEN** their return values and error handling are unchanged and the private classifier result adds no business field

### Requirement: Preserve authoritative extraction output

The SDK SHALL deliver `documents.get_extract(document_id)` as the server-supplied object or array of objects on sync, async and raw response paths.

#### Scenario: Source order and repeated identifiers

- **GIVEN** two independent results with nested records and an identical customer identifier
- **WHEN** the API returns both objects in page order
- **THEN** the client preserves both objects, their order and nested values without flattening or deduplication
- **AND** existing flat arrays and single-object responses retain their original meaning
