# Spec Delta

## ADDED Requirements

### Requirement: Domain-agnostic dataset and typed column schemas
The platform SHALL accept custom event table schemas mapping arbitrary source column names to entity ID, event ID, event time, and visibility time, along with typed payload columns supporting signed 64-bit integers, fixed-scale decimals stored as exact scaled integers, and text attributes, while defaulting to the built-in synthetic funds schema when omitted.

#### Scenario: Custom table and exact fixed-scale decimal ingestion
- **WHEN** a custom dataset declares an event table with a fixed-scale decimal column and ingests string decimal amounts within the declared scale
- **THEN** the platform stores exact scaled 64-bit integer values, rejects floating-point inputs, excess fractional digits, or 64-bit integer overflow, and reconciles SQLite snapshots against the independent reference with zero mismatches.

#### Scenario: Backward-compatible synthetic funds default
- **WHEN** callers invoke the existing initialization, materialization, lookup, audit, or one-command demo workflows without supplying a custom dataset specification
- **THEN** the platform uses the built-in `deposits` and `withdrawals` schema and produces 100 synthetic accounts, 25 snapshots, 15,000 feature values, and zero reconciliation mismatches.

### Requirement: Extended aggregations and structured filters
The platform SHALL support `count`, `sum`, `min`, `max`, and `count_distinct` aggregations over declared measure columns, optional structured `eq`, `ne`, and `in` filter predicates evaluated without raw SQL fragments, and configurable empty-window defaults (`0` or `null` for `min` and `max`).

#### Scenario: Filtered aggregation with empty cohort preservation
- **WHEN** a feature applies structured `eq`, `ne`, or `in` predicates on declared columns and an entity has zero matching visible events in `[T-W, T)`
- **THEN** the entity still receives its configured empty-window value (`0` or `null`) without dropping the entity row, and invalid identifier names or undeclared filter columns are rejected before query execution.

#### Scenario: Sum overflow rejection
- **WHEN** a `sum` aggregation over `[T-W, T)` exceeds the signed 64-bit integer range
- **THEN** materialization or exact evaluation fails with an overflow error rather than silently promoting the result to floating point.

### Requirement: Cross-platform operating system compatibility
The platform SHALL execute consistently across Linux, Windows, and macOS on Python 3.10 through 3.13, safely closing database handles before replacing output artifacts, opening read-only SQLite URIs across paths containing spaces or non-ASCII characters, and avoiding console encoding crashes on non-UTF-8 terminals.

#### Scenario: Artifact replacement and special-character paths across OSes
- **WHEN** the demo or build workflow overwrites an existing output directory or queries a database stored under a path containing spaces or non-ASCII characters on Linux, Windows, or macOS
- **THEN** all connections close cleanly prior to replacement, read-only queries succeed without modifying the database, and CLI output completes without encoding errors.

## MODIFIED Requirements

### Requirement: Read-only serving
The CLI and library lookup SHALL return the latest coherent snapshot at or before T, or explicitly compute at T, preserving legitimate `null` values only for features configured with nullable empty-window semantics while rejecting missing rows or unexpected nulls on non-nullable features.

#### Scenario: Query between snapshots
- **WHEN** a query is between two materialized instants
- **THEN** the default returns the earlier instant and exact mode evaluates at T without writing.

#### Scenario: No history
- **WHEN** no eligible snapshot exists or the identifier is unknown
- **THEN** the CLI reports unavailability and never substitutes future data.

#### Scenario: Nullable empty-window feature lookup
- **WHEN** a `min` or `max` feature configured with `empty_value=null` has no visible events in `[T-W, T)`
- **THEN** both snapshot and exact lookup return `null` for that feature without raising an incomplete-snapshot error, whereas `null` stored for a non-nullable feature still raises an error.

### Requirement: Auditable quality
The report SHALL show null rates, population stability index, and independent reference comparisons, treating matching expected and stored `null` cells on nullable empty-window features as consistent while flagging missing rows, unexpected nulls, or value/type mismatches.

#### Scenario: Broken snapshot
- **WHEN** a value is missing, changed, or unexpectedly null for a non-nullable feature
- **THEN** the audit fails and identifies the affected key.

#### Scenario: Synthetic shift
- **WHEN** the seeded withdrawal burst occurs
- **THEN** drift is reported separately from consistency failures.

#### Scenario: Expected empty-window null parity
- **WHEN** a nullable `min` or `max` feature has an empty window in both the SQLite snapshot and the independent pandas reference
- **THEN** the audit records zero mismatches for that cell while excluding `null` cells from PSI binning.
