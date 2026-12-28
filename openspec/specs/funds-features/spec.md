# funds-features Specification

## Purpose
Provides versioned, causal point-in-time feature materialization, read-only snapshot and exact-time serving, and independent quality auditing over synthetic fund events.

## Requirements

### Requirement: Declarative registry
The platform SHALL persist versioned feature definitions and reject conflicting definitions.

#### Scenario: Parallel versions
- **WHEN** the same feature has two registered versions
- **THEN** both values are independently addressable and never overwrite each other.

### Requirement: Causal materialization
The platform SHALL compute over [T-W,T) and only events whose available_at is at most T.

#### Scenario: Late arrival and boundaries
- **WHEN** a record occurs exactly at T-W, another at T, and another arrives after T
- **THEN** only the first contributes if already visible. A retry yields the same snapshot.

### Requirement: Read-only serving
The CLI SHALL return the latest coherent snapshot at or before T, or explicitly compute at T.

#### Scenario: Query between snapshots
- **WHEN** a query is between two materialized instants
- **THEN** the default returns the earlier instant and exact mode evaluates at T without writing.

#### Scenario: No history
- **WHEN** no eligible snapshot exists or the identifier is unknown
- **THEN** the CLI reports unavailability and never substitutes future data.

### Requirement: Auditable quality
The report SHALL show null rates, population stability index and independent reference comparisons.

#### Scenario: Broken snapshot
- **WHEN** a value is missing, changed, or null
- **THEN** the audit fails and identifies the affected key.

#### Scenario: Synthetic shift
- **WHEN** the seeded withdrawal burst occurs
- **THEN** drift is reported separately from consistency failures.
