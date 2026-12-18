# custom-output-readback Specification

## Purpose
Define how the Python SDK reads custom outputs from X-Ray, reassembles records and keeps results for separate documents apart.

## Requirements
### Requirement: Scalar candidate readback is provisional and transport-only

For each singular routed field, the SDK SHALL keep the first observed unique
candidate in `selected` and `final_output`, and SHALL keep every later unique
candidate in `alternatives` in observation order. When alternatives exist,
`selected` and `final_output` are provisional inputs to downstream
reconciliation, not SDK-resolved values.

Candidate identity SHALL use only outer trimming and case-insensitive comparison
for string candidates, or exact type-sensitive JSON equality for other values.
Known extracted-field envelopes compare by their inner `value` and retain the
first envelope. Duplicate observations merge all unique source pages in
first-seen order. Value meaning, default-like text, page presence, confidence,
and other envelope metadata SHALL NOT select, replace, filter, order, or
deduplicate candidates.

#### Scenario: Multiple singular values remain available

- **GIVEN** one singular route observes distinct values in multiple output containers
- **WHEN** the SDK reassembles custom output
- **THEN** the first value remains in `selected` and `final_output`
- **AND** every later unique value appears in `alternatives` in observation order
- **AND** downstream reconciliation receives the complete candidate evidence.

#### Scenario: Duplicate values merge provenance without replacement

- **GIVEN** equivalent candidate values occur on different source pages
- **WHEN** the SDK reassembles custom output
- **THEN** the first value or extracted-field envelope remains retained
- **AND** its source pages contain every unique observed page in first-seen order.

### Requirement: Custom output readback treats records-wrapped rows as generic v1 output

The SDK SHALL treat `_records[]` inside custom output maps as a supported
generic repeated-output container when route metadata is present.

#### Scenario: Records-wrapped rows route to a generic repeated final group

- **GIVEN** a v1 extraction workflow has a custom step with output routes for a
  repeated final group
- **AND** X-Ray contains `customChunkOutputs.<step>._records[]`
- **WHEN** the SDK loads custom outputs through route metadata
- **THEN** it writes one final record per `_records[]` item
- **AND** it does not require the final group to be named `meters` or `charges`.

#### Scenario: Scalar outputs beside records remain routable

- **GIVEN** one custom step output contains both a top-level scalar key and
  `_records[]`
- **AND** route metadata maps the scalar key to a scalar final field
- **AND** route metadata maps keys inside `_records[]` to a repeated final group
- **WHEN** the SDK loads the custom output
- **THEN** both the scalar field and repeated records are present in final output.

#### Scenario: SDK typed X-Ray aliases remain routable

- **GIVEN** a typed SDK `DocumentXray` object exposes custom output maps with
  snake_case aliases such as `custom_chunk_outputs`
- **AND** route metadata still names the canonical wire map such as
  `customChunkOutputs`
- **WHEN** the SDK reassembles custom output
- **THEN** it reads the typed SDK aliases as the same custom output source
- **AND** the routed values are present in final output.

#### Scenario: Repeated routes prefer records-wrapped rows

- **GIVEN** a `keys` or `summary` custom step output contains both `_records[]`
  and direct sibling values for the same repeated output keys
- **WHEN** the SDK reassembles repeated route output
- **THEN** `_records[]` is used as the repeated row source
- **AND** direct sibling values do not overwrite or duplicate the records.

#### Scenario: Singular routes ignore records-wrapped rows

- **GIVEN** an `instruct` custom step output contains direct scalar/object keys
  and an unrelated `_records[]` key
- **WHEN** the SDK reassembles singular route output
- **THEN** the direct scalar/object keys are used
- **AND** `_records[]` is not treated as the source for that singular field.

### Requirement: Repeated step kinds create repeated direct final groups

The SDK SHALL treat direct final groups assigned to `keys` or `summary` custom
step kinds as repeated top-level final groups.

#### Scenario: Keys kind marks a top-level repeated final group

- **GIVEN** v1 authored YAML declares a custom step with `kind: keys`
- **AND** a direct final group uses `workflow_step` to assign itself to that
  custom step
- **AND** custom output routes target two-segment paths such as
  `/line_items/description`
- **WHEN** repeated custom output rows are reassembled
- **THEN** the SDK treats the final group as a top-level array
- **AND** one final object is emitted per repeated source row.

#### Scenario: Summary kind also marks a top-level repeated final group

- **GIVEN** v1 authored YAML declares a custom step with `kind: summary`
- **AND** a direct final group uses `workflow_step` to assign itself to that
  custom step
- **WHEN** repeated custom output rows are reassembled
- **THEN** the SDK treats the final group as a top-level array
- **AND** `summary` is not treated as a singular summary object.

#### Scenario: Repeatedness comes from step kind rather than group name

- **GIVEN** a v1 authored workflow declares a direct final group named
  `doctors`, `line_items`, or another non-Arcadia name
- **AND** that group is assigned to a custom step with `kind: keys` or
  `kind: summary`
- **WHEN** repeated custom output rows are reassembled
- **THEN** the SDK emits a top-level array for that group
- **AND** it does not require the group to be named `meters` or `charges`.

#### Scenario: Instruct kind stays singular

- **GIVEN** v1 authored YAML declares a custom step with `kind: instruct`
- **WHEN** custom output routes target two-segment paths under that group
- **THEN** the SDK preserves existing singular-group behavior
- **AND** it does this even if the final group name looks plural.

#### Scenario: Invalid kind fails clearly

- **GIVEN** v1 authored YAML declares an unsupported custom step kind value
- **WHEN** the SDK prepares the extraction YAML
- **THEN** preparation fails with an error naming the custom step and invalid
  kind value.

### Requirement: Repeated custom output is not duplicated by producer-level copies

The SDK SHALL avoid duplicate final rows when section-level or document-level
custom outputs are copied onto multiple chunks in X-Ray.

#### Scenario: Section outputs copied across chunks emit one set of records

- **GIVEN** a v1 workflow has a `section` custom step with repeated output
  routes
- **AND** the X-Ray exposes identical `customSectionOutputs.<step>` data on
  multiple chunks from the same section
- **WHEN** the SDK reassembles custom output
- **THEN** it emits one final row per source record
- **AND** it does not emit duplicate rows for every chunk copy.

#### Scenario: Document outputs copied across chunks emit one set of records

- **GIVEN** a v1 workflow has a `document` custom step with repeated output
  routes
- **AND** the X-Ray exposes identical `customDocumentOutputs.<step>` data on
  multiple chunks or at the document root
- **WHEN** the SDK reassembles custom output
- **THEN** it emits one final row per source record
- **AND** it does not emit duplicate rows for every chunk copy.

### Requirement: Relationship metadata can create nested list output

The SDK SHALL support generic parent/child list relationships through
metadata rather than hardcoded final group names.

#### Scenario: Child records attach to matching parent records

- **GIVEN** a v1 workflow reassembles one parent final group and one child final
  group as arrays
- **AND** `workflow.output_relationships` declares the parent group, child group,
  parent output field, and `match_attrs`
- **WHEN** the SDK reassembles custom output
- **THEN** child records whose present non-blank match fields equal the parent's
  same present non-blank fields are placed in the parent output field
- **AND** the behavior does not depend on final groups named `meters` or
  `charges`.

#### Scenario: Match semantics are Arcadia-compatible

- **GIVEN** relationship metadata declares multiple `match_attrs`
- **AND** parent and child records include extracted-field wrappers, strings,
  integers, floats, blanks, and missing values
- **WHEN** the SDK applies relationship metadata
- **THEN** extracted-field wrappers are compared by their `value`
- **AND** strings ignore capitalization and every whitespace character
- **AND** only `{0, o}`, `{1, i, l}`, and `{8, b}` are OCR-equivalent
- **AND** punctuation, unmapped characters, and remaining length stay significant
- **AND** integers and floats compare by numeric value
- **AND** blank or missing fields do not participate
- **AND** the parent and child only match when they have the same non-empty set
  of present match fields
- **AND** date-style strings receive no special normalization.

Comparison keys are transient and never replace source or output values. Legacy
`identity_match.exact_attrs` remains readable but has no runtime effect. If the
shared comparison creates multiple parent matches, the tie resolves to the
first parent in stable input order.

#### Scenario: Match attrs without a present key do not match

- **GIVEN** relationship metadata declares `match_attrs`
- **AND** a child and parent both have no non-blank values for those fields
- **WHEN** the SDK applies relationship metadata
- **THEN** the child does not match that parent.

#### Scenario: Unmatched child records are preserved

- **GIVEN** relationship metadata declares `unmatched_child_group`
- **AND** a child record does not match any parent record across all configured
  `match_attrs`
- **WHEN** the SDK applies relationship metadata
- **THEN** the child record remains in the configured unmatched child group.

#### Scenario: Missing relationship list groups become empty lists

- **GIVEN** relationship metadata declares parent and child list groups
- **AND** custom output produces no non-empty records for one or both groups
- **AND** the destination collection has no configured default
- **WHEN** the SDK applies relationship metadata
- **THEN** the absent relationship groups are treated as empty lists
- **AND** no invalid relationship output diagnostic is emitted.

#### Scenario: Defaulted collections distinguish a missing step from an empty result

- **GIVEN** a compiled parent, nested child, unmatched child or standalone collection declares a default
- **AND** the X-Ray has no reported custom-output failure
- **WHEN** its source step is absent from every applicable X-Ray output map
- **THEN** readback leaves the collection absent for final output defaulting
- **AND** a returned empty step produces an empty collection for every applicable parent
- **AND** returned child rows use the ordinary relationship matcher and stable order.

#### Scenario: Undeclared ties attach to the first stable parent

- **GIVEN** one child record matches more than one parent record
- **AND** the relationship declares no `multiple_match_strategy`
- **WHEN** the SDK applies relationship metadata
- **THEN** the child attaches to the first matching parent in input order
- **AND** no ambiguity diagnostic is emitted
- **AND** the behavior equals a declared `multiple_match_strategy: first_stable`
  (2026-08-17 ruling: absence defaults to `first_stable`, the original Arcadia
  tie behavior).

#### Scenario: Runtime-only strategy metadata does not change selection

- **GIVEN** one child record matches more than one parent record
- **AND** the relationship explicitly declares a `multiple_match_strategy`
  other than `first_stable` (rejected at YAML authoring time, but possible on
  an unvalidated runtime packet)
- **WHEN** the SDK applies relationship metadata
- **THEN** the child still attaches to the first matching parent in input order
- **AND** no ambiguity diagnostic is emitted
- **AND** authoring validation remains responsible for rejecting the foreign
  strategy before persistence.

#### Scenario: A declared strategy resolves an exact tie

- **GIVEN** one child record matches more than one parent record
- **AND** the relationship declares `multiple_match_strategy: first_stable`
- **WHEN** the SDK applies relationship metadata
- **THEN** the child attaches to the first matching parent in input order
- **AND** no ambiguity diagnostic is emitted.

#### Scenario: Passthrough metadata does not weaken matching

- **GIVEN** relationship metadata declares `parent_passthrough_attrs` that
  overlap `match_attrs`
- **AND** no parent matches the child on the full populated match-key shape
- **WHEN** the SDK applies relationship metadata
- **THEN** the SDK performs no fallback comparison
- **AND** the child remains unmatched
- **AND** `parent_passthrough_attrs` never changes parent selection.

#### Scenario: Chained relationships create arrays inside arrays

- **GIVEN** relationship metadata declares one child group nested under a parent
  group
- **AND** another relationship declares a grandchild group nested under that
  child group
- **WHEN** the SDK applies relationship metadata
- **THEN** the final output can contain a list inside another list item.

#### Scenario: Relationship view is the SDK final output

- **GIVEN** a v1 workflow reassembles parent and child final groups as arrays
- **AND** `workflow.output_relationships` declares how to nest child records
- **WHEN** the SDK reassembles custom output
- **THEN** `final_output` contains the nested relationship-applied view
- **AND** `relationship_output` matches `final_output`
- **AND** `workflow_output` preserves the pre-relationship route output for
  diagnostics.

#### Scenario: Relationship metadata selects the shared v1 output shape

- **GIVEN** a v1 workflow has relationship metadata
- **WHEN** the SDK reassembles custom output
- **THEN** the SDK returns relationship-applied `final_output`
- **AND** the SDK returns matching `relationship_output`
- **AND** generic v1 and Arcadia v1 callers can consume the same SDK
  `final_output` shape.

### Requirement: Parent selection is one exported SDK primitive

The SDK SHALL expose relationship parent selection as exactly one public
primitive and SHALL use that same primitive for every workflow it reassembles.
No caller and no workflow SHALL get a second matcher, a per-workflow variant, or
a copied selection algorithm.

The public surface is:

```python
from groundx.extract import select_relationship_parent, RelationshipParentSelection

selection = select_relationship_parent(parents, child, relationship)
```

- `parents` is an ordered sequence of parent records (mappings), `child` is one
  child record, and `relationship` is the relationship packet.
- The packet is accepted in persisted snake_case or dispatched camelCase
  spelling. Only `match_attrs`/`matchAttrs` affects parent selection;
  snake_case wins when both spellings are present. Other relationship metadata
  is ignored by the matcher.
- The return value is the frozen dataclass
  `RelationshipParentSelection(parent, ambiguous)`. `parent` is the selected
  parent record object itself, identity-preserving so a caller can map it back
  to its own domain object, or `None`. `ambiguous` is always `False` because
  exact ties select the first parent in stable input order.
- The primitive is total: it never raises for unsupported value types.
- Both names are exported from `groundx.extract`.

#### Scenario: Consumers call the selection primitive directly

- **GIVEN** a consumer holds its own parent and child records and a relationship
  packet
- **WHEN** it calls `select_relationship_parent(parents, child, relationship)`
- **THEN** it receives a `RelationshipParentSelection`
- **AND** `parent` is the selected parent record object or `None`
- **AND** `ambiguous` is `False`
- **AND** the consumer needs no reassembly, X-Ray, or `Document` state to select.

#### Scenario: One primitive serves every workflow

- **GIVEN** pure Arcadia legacy, authored Arcadia v1, authored mechanically
  renamed generic v1, and any other canonical v1 relationship packet
- **WHEN** the SDK selects a parent for a child record
- **THEN** every case is served by the one exported primitive
- **AND** reassembly's `_apply_relationships` delegates to it rather than
  matching inline
- **AND** the selection outcome depends only on `match_attrs` and the record
  values, never on other relationship metadata, group names, final field names,
  workflow identity, or compiler provenance.

#### Scenario: Renamed generic workflows select identically

- **GIVEN** two relationship packets differ only by a one-to-one rename of their
  group names and match-attr names
- **WHEN** the same records are selected through both under that rename
- **THEN** the selected parent and the ambiguity result are the same.

#### Scenario: Retained parent conflicts do not change selection

- **GIVEN** a parent record carries retained conflict state for a match field
- **AND** that state is supplied as the record sibling key `<field>__conflicts`
  holding a list of conflicting values
- **WHEN** the SDK selects a parent
- **THEN** the conflict sibling does not affect the comparison
- **AND** selection uses only the populated `match_attrs` values.

#### Scenario: Empty routed values retain non-empty conflict siblings

- **GIVEN** a repeated custom-output record has an empty routed field value and
  a non-empty `<field>__conflicts` sibling
- **WHEN** the SDK reassembles custom output
- **THEN** it omits the empty field value
- **AND** it retains the conflict sibling on the same final record
- **AND** parent selection ignores that sibling.

### Requirement: Relationship metadata is prepared and persisted with workflow metadata

The SDK SHALL preserve `workflow.output_relationships` through prompt
preparation, persistence, reload, and schema hashing.

#### Scenario: Authored relationship metadata persists into workflow extract

- **GIVEN** authored v1 YAML defines `workflow.output_relationships`
- **WHEN** the SDK prepares the extraction workflow
- **THEN** the normalized relationship metadata is included under
  `_groundx_persisted_extract.workflow.output_relationships`
- **AND** the metadata can be reloaded without the original source YAML.

#### Scenario: Relationship metadata changes workflow identity

- **GIVEN** two authored v1 workflows differ only by relationship metadata
- **WHEN** the SDK computes workflow schema hashes
- **THEN** the hashes differ.

#### Scenario: Invalid relationship metadata fails preparation

- **GIVEN** authored v1 YAML defines relationship metadata without a parent
  group, child group, parent output field, or non-empty match attrs
- **WHEN** the SDK prepares the extraction workflow
- **THEN** preparation fails with an error naming the invalid relationship.

#### Scenario: Final-group relationship metadata converts when parent is explicit

- **GIVEN** authored v1 YAML has a child final group with `match_attrs`
- **AND** that child group has existing relationship metadata such as
  `passthrough.from` naming the parent group
- **WHEN** the SDK prepares the extraction workflow
- **THEN** the prepared workflow contains canonical
  `workflow.output_relationships`
- **AND** `parent_group` comes from `passthrough.from`
- **AND** `child_group`, `parent_output_field`, and `unmatched_child_group`
  default to the child group name unless explicitly authored otherwise.

#### Scenario: Final-group match attrs without parent are not guessed

- **GIVEN** authored v1 YAML has a final group with `match_attrs`
- **AND** no direct `workflow.output_relationships` entry or unambiguous parent
  metadata exists
- **WHEN** the SDK prepares the extraction workflow
- **THEN** the SDK does not invent a relationship for that group.

### Requirement: Custom output reassembly helper is a reusable SDK API

The SDK SHALL expose custom-output reassembly through a reusable helper rather
than requiring consumers to depend on `Document` internals.

#### Scenario: Consumers call the SDK helper directly

- **GIVEN** a consumer has an X-Ray mapping or SDK `XRayDocument` object
- **AND** the consumer has a persisted workflow extract containing
  `workflow.custom_steps`, `workflow.output_routes`, and `workflow.leaf_fields`
- **WHEN** the consumer calls `reassemble_custom_outputs(...)`
- **THEN** the helper returns a plain result object with final output and
  diagnostics
- **AND** the result includes a separate relationship output when relationship
  metadata is applied
- **AND** it does not mutate `Document` state or require private `Document`
  methods.

#### Scenario: One implementation serves all v1 callers

- **GIVEN** SDK `Document.load_xray`, harness diagnostic X-Ray reconstruction,
  and an internal service v1 runtime all need to reassemble custom outputs
- **WHEN** they process the same X-Ray custom output and persisted workflow
  extract metadata
- **THEN** they call the same SDK reassembly implementation
- **AND** caller adapters do not duplicate `_records[]`, `keys` / `summary`,
  route-correlation, or section/document dedupe rules.

### Requirement: Existing repeated-output shapes remain supported

The SDK SHALL preserve existing supported custom-output readback shapes while
adding `_records[]` and top-level repeated final-group support.

#### Scenario: Explicit wildcard paths still create repeated nested rows

- **GIVEN** route metadata targets an explicit wildcard path such as
  `/invoice/charges/*/amount`
- **WHEN** custom output contains repeated values
- **THEN** the SDK emits repeated nested rows exactly as before.

#### Scenario: Direct scalar output still routes to scalar final fields

- **GIVEN** custom output contains `customChunkOutputs.<step>.<output_key>`
- **AND** route metadata maps that output key to a scalar final path
- **WHEN** the SDK loads custom outputs
- **THEN** the scalar final field is preserved.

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
