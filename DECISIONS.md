# Decisions

## 2026-12-26 - Package the inspector under the MIT license

The `stb-tool` distribution provides the CLI and an importable Python
module. Publish a wheel and source distribution using PyPI Trusted
Publishing.

**Why:** Standard Python packaging supports isolated CLI installation,
programmatic use, and publishing without a long-lived API token.

## 2026-12-25 - Start with read-only STB inspection

The first release focuses on structural validation of native STB files.
Familienbande's GEDCOM export is available for exchanging genealogy data.

**Why:** Structural inspection helps check original files and backups.
Writing STB files needs application-level validation of the resulting data.

## 2026-12-25 - Use synthetic data for public validation

Use invented people, dates, and places in examples and tests.

**Why:** Reproducible tests can exercise the parser without exposing family
data or depending on any specific tree's metadata.
