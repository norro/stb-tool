# STB Tool - v0.1.1

[![CI status on main](https://github.com/norro/stb-tool/actions/workflows/ci.yml/badge.svg?branch=main&event=push)](https://github.com/norro/stb-tool/actions/workflows/ci.yml?query=branch%3Amain+event%3Apush)

STB Tool inspects native [Familienbande](https://www.familienbande-genealogie.de/)
`.STB` family-tree files. It checks person records, unique IDs, and
relationship targets, then checks that reserializing the parsed file
reproduces the original bytes. Inspection is read-only and runs locally.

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
