# STB Tool - v0.1.0

STB Tool inspects native [Familienbande](https://www.familienbande-genealogie.de/)
`.STB` family-tree files. It checks person records, unique IDs, and
relationship targets, then checks that reserializing the parsed file
reproduces the original bytes. Inspection is read-only and runs locally.

## Install

Requires Python 3.9 or later. The tool uses the Python standard library.

From a checkout, run `python -m pip install .` in a virtual environment,
or `pipx install .` for an isolated command-line installation.

After the package is published on PyPI, use `pipx install stb-tool` or
`python -m pip install stb-tool`.

## Inspect a tree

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

## Use from Python

```python
from pathlib import Path

from stb_tool import Document, STBError

try:
    tree = Document(Path("tree.stb").read_bytes())
except STBError as error:
    print(error)
else:
    print(tree.summary()["persons"])
```

See the [format notes](docs/format.md) for the supported file profile and
the scope of each check.

## Development

Run `python -m unittest discover -s tests -v` from the checkout.
See [releasing](docs/releasing.md) for package builds and publishing.

[MIT license](LICENSE) · [Changelog](CHANGELOG.md)
