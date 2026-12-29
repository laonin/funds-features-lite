# Spec Delta

## Purpose

Enables installing the feature engine as a standard Python package and building, querying, backfilling, and auditing point-in-time feature stores from external CSV or JSONL datasets via a declarative JSON configuration.

## ADDED Requirements

### Requirement: Standard Python package installation
The repository SHALL be installable as a standard PEP 621 Python package exposing the public library API, packaged HTML report assets, and a console script entry point while keeping the zero-setup `run.py` launcher functional.

#### Scenario: Installed package and console entry point
- **WHEN** the project is installed into a Python 3.10 through 3.13 environment via `pip install .`
- **THEN** external Python modules can import the feature store API and invoke the `features-lite` console command to run the demo, build, query, backfill, and audit workflows with intact HTML report rendering.

### Requirement: Declarative external dataset build CLI
The CLI SHALL provide a `build` command accepting a UTF-8 JSON configuration file that declares an explicit entity cohort, external CSV or JSONL event tables, feature definitions, and UTC cutoffs, and SHALL atomically publish the resulting SQLite store and quality reports.

#### Scenario: Building and querying a custom domain dataset
- **WHEN** `build --config <file> --out <dir>` runs against valid cohort and CSV or JSONL event files with custom entity, event ID, timestamp, and measure column names
- **THEN** the CLI resolves relative paths against the configuration directory, preserves leading zeros on string identifiers, materializes all declared cutoffs with zero reconciliation mismatches, and persists dataset metadata so subsequent `query`, `backfill`, and `audit` commands operate on `--out` without requiring `--config` again.

#### Scenario: Rejecting malformed configuration or input data
- **WHEN** the JSON configuration or an input CSV or JSONL file contains unknown entities, duplicate event IDs, `available_at` earlier than `event_time`, floating-point or out-of-scale numeric values, or undeclared filter columns
- **THEN** the `build` command exits with code 2 and does not publish or overwrite artifacts in `--out`.
