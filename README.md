# STB Tool - v0.2.0

[![CI status on main](https://github.com/norro/stb-tool/actions/workflows/ci.yml/badge.svg?branch=main&event=push)](https://github.com/norro/stb-tool/actions/workflows/ci.yml?query=branch%3Amain+event%3Apush)

STB Tool inspects and patches native [Familienbande](https://www.familienbande-genealogie.de/)
`.STB` family-tree files. It checks person records, unique IDs, and
relationship targets, then checks that reserializing the parsed file
reproduces the original bytes. Write operations apply JSON patches and
create verified copies. All operations run locally.

## Install

Requires Python 3.9 or later. The tool uses the Python standard library.

Install the CLI from [PyPI](https://pypi.org/project/stb-tool/) with pipx:

```sh
pipx install stb-tool
```

For use from Python, install it in your virtual environment with
`python -m pip install stb-tool`. From a source checkout, use
`python -m pip install .` or `pipx install .`.

## Command-line interface

`inspect` validates an STB file and prints a JSON report.

```sh
stb-tool inspect tree.stb
stb-tool inspect tree.stb --person-id '$000000000000000000000000000000000001'
stb-tool --version
```

You can also run `python -m stb_tool inspect tree.stb` or run
`python stb_tool.py inspect tree.stb` directly from a checkout.

The default JSON report contains counts, byte length, the input file's
SHA-256 checksum, and validation flags. The reference count includes empty
relationship slots. `--person-id` adds personal fields and notes. Treat
reports as sensitive and share them only when appropriate. Errors go to
standard error and return status 2.

## Writing changes with JSON patches

`apply` applies a JSON patch and creates a bundle directory with the
original file, a verified copy, the patch, and a verification report.
`verify` checks an existing copy against a patch without creating a bundle.

```sh
stb-tool apply tree.stb patch.json output_bundle/
stb-tool verify tree.stb patch.json output_bundle/verified_copy.STB
```

A patch has this structure:

```json
{
  "schema_version": 1,
  "source_sha256": "<sha256 of original file>",
  "person_id": "$000000000000000000000000000000000001",
  "reason": "Correct baptism date",
  "evidence": {
    "source": "Church register entry",
    "finding": "Date corrected from 01.01.1900 to 15.03.1900",
    "review_date": "2026-12-27"
  },
  "operation": "edit_field",
  "field": "baptism_date",
  "expected_old": "01.01.1900",
  "new_value": "15.03.1900"
}
```

Supported operations:

| Operation | Description |
|---|---|
| `edit_field` | Change `baptism_date`, `baptism_place`, or `note` for one person. |
| `add_person` | Add a new person without relationships, images, or events. |

Editable fields for `edit_field`: `baptism_date`, `baptism_place`, `note`.
Baptism dates use `DD.MM.YYYY` format. The `add_person` operation requires
a unique 36-character uppercase hexadecimal person ID. Include `created_at`
as an ISO 8601 timestamp with a time zone, such as `2026-12-27T12:00:00Z`.
The `person` object accepts `given_name`, `surname`, `sex`, `baptism_date`,
`baptism_place`, `baptism_source`, and `note`. Supply a given name or surname
and set `sex` to `male` or `female`. A baptism source requires a baptism date.

Every write operation verifies that:
- Exactly the intended change was made
- All other bytes remain unchanged
- Reversing the change restores the original bytes
- Relationship references remain valid

The bundle directory contains:
- `original.STB` - byte-identical copy of the source
- `verified_copy.STB` - the modified file
- `patch.json` - the applied patch
- `verification_report.json` - detailed verification results

Treat patches and reports as sensitive. They contain personal data.

## Python API

Import `Document` and `STBError` from `stb_tool`.

| Interface | Result |
|---|---|
| `Document(data)` | Parses and validates STB bytes. Raises `STBError` for invalid or unsupported data. |
| `tree.count` | Number of people. |
| `tree.people` | Dictionary of person records keyed by their numeric STB index. Each record includes its person ID, name fields, birth date and place, and baptism date and place. |
| `tree.person_details(person_id)` | One person's record plus note and baptism source. Accepts an optional leading `$` and raises `STBError` for an unknown ID. |
| `tree.references` | A list of `(owner_index, role, target_index)` tuples for partners, parents, and children. Target index `0` denotes an empty slot. |
| `tree.summary()` | Dictionary with counts, byte length, SHA-256 checksum, and validation flags. |
| `tree.serialize()` | Re-encodes the parsed document as bytes in memory. An unmodified document reproduces the input byte for byte. |
| `make_change(before, patch)` | Apply a patch dictionary to STB bytes and return the modified bytes. Raises `STBError` for invalid patches. |
| `validate_change(before, after, patch)` | Verify that `after` is `before` with exactly the patch's changes applied. Returns a verification report. |

```python
from pathlib import Path

from stb_tool import Document

tree = Document(Path("tree.stb").read_bytes())
print(tree.summary())

for index, person in tree.people.items():
    print(index, person["given_name"], person["surname"])

first = tree.people[1]
print(tree.person_details(first["id"]))
print(tree.references)
```

See the [format notes](docs/format.md) for the supported file profile and
the scope of each check.

## Development

CI tests Python 3.9 through 3.15 on Linux and Python 3.15 on macOS and
Windows. It also builds, installs, and tests the wheel and source distribution.

Run `python -m unittest discover -s tests -v` from the checkout.
See [releasing](docs/releasing.md) for package builds and publishing.

[MIT license](LICENSE) · [Changelog](CHANGELOG.md)
