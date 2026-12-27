# Changelog

## 0.2.0 - 2026-12-27

- Add `apply` and `verify` commands for JSON-patch-based writes.
- Support `edit_field` for baptism date, baptism place, and note.
- Support `add_person` for adding people without relationships.
- Create verified bundles with original, modified copy, patch, and report.
- Verify that only intended bytes change and reversal restores the original.

## 0.1.1 - 2026-12-26

- Run Python 3.9 CI on Ubuntu 24.04, where GitHub provides that interpreter.

## 0.1.0 - 2026-12-26

- Inspect supported Familienbande STB files and report record counts, file
  checksums, and structural validation results as JSON.
- Include selected fields for a person when an ID is supplied.
- Package the read-only CLI and Python module under the MIT license.
- Verify native STB compatibility with a synthetic Familienbande 26.11.12 tree.
