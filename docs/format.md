# Supported STB profile

The reader recognizes an uncompressed Familienbande Linux profile,
identified by the signature
`05 4c 69 6e 75 78 0a 30 32 2e 30 37 2e 32 30 30 35`
and a big-endian person count. It reads the 72-byte legacy header and the
variable-length header found in Familienbande for Linux 26.11.12.
The variable-length header contains two byte-length-prefixed strings
between fixed-size sections. Person records have sequential indexes and
length-prefixed UTF-8 text. The reader expects 36-character uppercase
hexadecimal IDs and a trailer of at least 100 bytes containing `Merkerdaten`.

The parser checks record boundaries, UTF-8, unique IDs, and existence of
nonzero relationship targets. The relationship check includes parent slots,
partners, and children. The byte-for-byte round trip re-encodes parsed
fields and carries opaque header and trailer bytes through verbatim. It
provides no validation of the contents of those sections or of the
genealogical claims in a tree.

The CLI runs on any supported Python platform. File support depends on the
file contents and signature. Files with a different signature, record
layout, or trailer may be rejected.

## Compatibility fixture

The native fixture in `tests/fixtures` was produced with the 64-bit Linux
build of Familienbande 26.11.12. To reproduce it, import `family.ged` as UTF-8
and save the tree as an STB file. The file contains three fictional people,
two parents and one child. Familienbande can generate different person IDs
or timestamps on successive imports.

Tests also construct synthetic records directly for the 72-byte header,
other header lengths, and invalid input. Compatibility with other native
Familienbande builds is unverified.
