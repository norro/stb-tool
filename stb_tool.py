#!/usr/bin/env python3
"""Inspect supported Familienbande STB files."""

from __future__ import annotations

import argparse
from dataclasses import dataclass
import hashlib
import json
from pathlib import Path
import re
import struct

__version__ = '0.1.0'
MAGIC = b'\x05Linux\x0a02.07.2005'
PREFIX = ('given_name', 'name_1', 'name_2', 'surname', 'name_4',
          'birth_date', 'birth_place', 'baptism_date', 'baptism_place')
ID_RE = re.compile(r'[0-9A-F]{36}')


class STBError(ValueError):
    pass


def require(condition, message):
    if not condition:
        raise STBError(message)


def packed_text(text):
    raw = text.encode('utf-8')
    return struct.pack('>I', len(raw)) + raw


@dataclass(frozen=True)
class Token:
    kind: str
    value: object

    def encode(self):
        if self.kind == 'text':
            return packed_text(self.value)
        if self.kind == 'uint':
            return struct.pack('>I', self.value)
        return self.value


class Document:
    """Parse the complete person records and retain opaque header and trailer data."""
    def __init__(self, data):
        self.data = data
        self.pos = 0
        self.tokens = {}
        self.people = {}
        self.references = []
        require(data.startswith(MAGIC), 'Unsupported Familienbande format signature.')
        require(len(data) >= len(MAGIC) + 4, 'Truncated header.')
        self.raw('header_signature', len(MAGIC))
        self.count = self.uint('person_count')
        require(1 <= self.count <= 10000, 'Invalid person count.')
        self.read_header_tail()
        for index in range(1, self.count + 1):
            self.person(index)
        # The trailer contains settings and sources. Verification checks that
        # its bytes are preserved exactly.
        trailer = data[self.pos:]
        require(len(trailer) >= 100 and b'Merkerdaten' in trailer,
                'Missing or unrecognized trailer.')
        self.raw('trailer_opaque', len(trailer))
        for owner, role, target in self.references:
            require(target == 0 or target in self.people,
                    f'Invalid person reference {owner}/{role}: {target}')
        ids = [p['id'] for p in self.people.values()]
        require(len(set(ids)) == len(ids), 'Duplicate person ID.')
        require(self.serialize() == data, 'Byte-for-byte round trip failed.')

    def read_header_tail(self):
        start = self.pos
        # The newer Linux header contains two byte-length-prefixed strings
        # between a 23-byte prefix and a 17-byte suffix.
        record_start = None
        first_length = start + 23
        if self.data[start:start + 12] == b'\xff' * 12 and first_length < len(self.data):
            second_length = first_length + 1 + self.data[first_length]
            if second_length < len(self.data):
                record_start = second_length + 1 + self.data[second_length] + 17
        record_prefix = struct.pack('>II', 1, 0)
        if record_start is not None and self.data[record_start:record_start + 8] == record_prefix:
            self.raw('header_rest_opaque', record_start - start)
        else:
            require(len(self.data) >= start + 72, 'Truncated header.')
            self.raw('header_rest_opaque', 72)

    def raw(self, key, length):
        require(self.pos + length <= len(self.data), f'Truncated field: {key}')
        start = self.pos
        self.pos += length
        self.tokens[key] = Token('raw', self.data[start:self.pos])

    def uint(self, key):
        require(self.pos + 4 <= len(self.data), f'Truncated integer: {key}')
        value = struct.unpack_from('>I', self.data, self.pos)[0]
        self.pos += 4
        self.tokens[key] = Token('uint', value)
        return value

    def text(self, key):
        start = self.pos
        require(start + 4 <= len(self.data), f'Missing text length: {key}')
        length = struct.unpack_from('>I', self.data, start)[0]
        require(length <= 1_000_000 and start + 4 + length <= len(self.data),
                f'Invalid text length: {key}')
        raw = self.data[start + 4:start + 4 + length]
        try:
            value = raw.decode('utf-8')
        except UnicodeDecodeError as exc:
            raise STBError(f'Invalid UTF-8: {key}') from exc
        require('\x00' not in value, f'NUL byte in text: {key}')
        self.pos = start + 4 + length
        self.tokens[key] = Token('text', value)
        return value

    def texts(self, prefix, count):
        for index in range(count):
            self.text(f'{prefix}.{index}')

    def ref(self, owner, role, key):
        target = self.uint(key)
        self.references.append((owner, role, target))

    def person(self, index):
        pre = f'p{index}'
        require(self.uint(f'{pre}.index') == index, 'Invalid person record order.')
        require(self.uint(f'{pre}.reserved') == 0, 'Unknown record type.')
        fields = {name: self.text(f'{pre}.{name}') for name in PREFIX}
        count = self.uint(f'{pre}.partner_count')
        require(count <= 20, 'Invalid partner count.')
        for j in range(count):
            part = f'{pre}.partner{j}'
            self.ref(index, f'partner{j}', f'{part}.reference')
            self.uint(f'{part}.unknown')
            self.texts(f'{part}.text', 31)
        identity = self.text(f'{pre}.id')
        require(ID_RE.fullmatch(identity), 'Invalid person ID.')
        self.texts(f'{pre}.after_id', 6)
        self.uint(f'{pre}.after_id_flag')
        self.texts(f'{pre}.detail', 9)
        self.text(f'{pre}.note')
        self.uint(f'{pre}.sex_or_flag')
        self.ref(index, 'parent_slot1', f'{pre}.parent1')
        self.uint(f'{pre}.parent1_flag')
        self.ref(index, 'parent_slot2', f'{pre}.parent2')
        self.uint(f'{pre}.parent2_flag')
        self.uint(f'{pre}.unknown1')
        self.uint(f'{pre}.unknown2')
        images = self.uint(f'{pre}.image_count')
        require(images <= 10000, 'Invalid image count.')
        for j in range(images):
            self.texts(f'{pre}.image{j}', 3)
        self.uint(f'{pre}.image_flag1')
        self.uint(f'{pre}.image_flag2')
        children = self.uint(f'{pre}.child_count')
        require(children <= 10000, 'Invalid child count.')
        for j in range(children):
            self.ref(index, f'child{j}', f'{pre}.child{j}')
        self.texts(f'{pre}.extra_event', 42)
        for j in range(4):
            self.uint(f'{pre}.extra_flag{j}')
        self.texts(f'{pre}.timestamp', 25)
        self.uint(f'{pre}.end_flag1')
        self.uint(f'{pre}.end_flag2')
        self.people[index] = dict(id=identity, prefix=pre, **fields)

    def serialize(self):
        return b''.join(token.encode() for token in self.tokens.values())

    def summary(self):
        """Return structural results for the parsed file without person details."""
        return {
            'persons': self.count,
            'references': len(self.references),
            'sha256': hashlib.sha256(self.data).hexdigest(),
            'bytes': len(self.data),
            'roundtrip': True,
            'reference_targets_valid': True,
            'opaque_regions_validated': False,
        }

    def person_details(self, identity):
        """Return selected fields for a person ID, optionally prefixed with $."""
        identity = identity.removeprefix('$')
        for person in self.people.values():
            if person['id'] == identity:
                prefix = person['prefix']
                return dict(
                    person,
                    note=self.tokens[f'{prefix}.note'].value,
                    baptism_source=self.tokens[f'{prefix}.extra_event.9'].value,
                )
        raise STBError('No matching person ID.')


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--version', action='version', version=f'%(prog)s {__version__}')
    commands = parser.add_subparsers(dest='command', required=True)
    inspect = commands.add_parser('inspect', help='Validate a tree and print a JSON report')
    inspect.add_argument('source', type=Path, help='Familienbande .STB file')
    inspect.add_argument('--person-id', help='Include fields for the specified person ID')
    args = parser.parse_args(argv)

    try:
        document = Document(args.source.read_bytes())
        result = document.summary()
        if args.person_id is not None:
            result['person'] = document.person_details(args.person_id)
    except (STBError, OSError) as exc:
        parser.exit(2, f'ERROR: {exc}\n')

    # ASCII-safe JSON works even with a legacy console or redirected stdout.
    print(json.dumps(result, indent=2))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
