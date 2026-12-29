# Spec Delta

## ADDED Requirements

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
