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

### Requirement: Cross-version Python 3 runtime compatibility
The platform SHALL execute consistently across Python 3.10, 3.11, 3.12, and 3.13, isolating any bootstrapped environment per Python minor version and enforcing identical timestamp validation and demo acceptance invariants.

#### Scenario: Demo and tests across supported Python versions
- **WHEN** the test suite and default one-command demo run on Python 3.10, 3.11, 3.12, or 3.13
- **THEN** all unit tests pass and the demo produces 100 synthetic accounts, 25 snapshots, 15,000 feature values, and zero reconciliation mismatches.

#### Scenario: Switching Python minor versions on the same checkout
- **WHEN** the launcher runs without pre-installed dependencies under one supported Python minor version and is subsequently invoked under a different supported Python minor version
- **THEN** each invocation executes under its own matching Python minor version rather than reusing an incompatible interpreter.

#### Scenario: Consistent timestamp spelling across runtimes
- **WHEN** a non-extended or timezone-less timestamp string is submitted on any supported Python version
- **THEN** the platform rejects the input consistently across Python 3.10 through 3.13.
