#!/usr/bin/env python3
"""Inspect and patch supported Familienbande STB files. Patches create new copies.

Edit a single field or add a person without relationships. Every write operation
verifies the resulting file.
"""
from __future__ import annotations

import argparse
from dataclasses import dataclass
from datetime import date, datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import struct
import tempfile

__version__ = '0.2.0'
MAGIC = b'\x05Linux\x0a02.07.2005'
PREFIX = ('given_name', 'name_1', 'name_2', 'surname', 'name_4',
          'birth_date', 'birth_place', 'baptism_date', 'baptism_place')
ALLOWED = {'baptism_date', 'baptism_place', 'note'}
NEW_PERSON_TEXT_FIELDS = {'given_name', 'surname', 'baptism_date',
                          'baptism_place', 'baptism_source', 'note'}
SEX_CODES = {'male': 0, 'female': 1}
TIMESTAMP_EPOCH = datetime(1904, 1, 1, tzinfo=timezone.utc)
ID_RE = re.compile(r'[0-9A-F]{36}')


class STBError(ValueError):
    pass


def require(condition, message):
    if not condition:
        raise STBError(message)


def sha(data):
    return hashlib.sha256(data).hexdigest()


def packed_text(text):
    raw = text.encode('utf-8')
    return struct.pack('>I', len(raw)) + raw


@dataclass(frozen=True)
class Token:
    start: int
    end: int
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
        self.tokens[key] = Token(start, self.pos, 'raw', self.data[start:self.pos])

    def uint(self, key):
        require(self.pos + 4 <= len(self.data), f'Truncated integer: {key}')
        start = self.pos
        value = struct.unpack_from('>I', self.data, self.pos)[0]
        self.pos += 4
        self.tokens[key] = Token(start, self.pos, 'uint', value)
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
        self.tokens[key] = Token(start, self.pos, 'text', value)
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

    def values(self):
        return {key: (token.kind, token.value) for key, token in self.tokens.items()}

    def field_key(self, identity, field):
        require(field in ALLOWED, f'Field cannot be edited: {field}')
        normalized = identity.removeprefix('$')
        matches = [p for p in self.people.values() if p['id'] == normalized]
        require(len(matches) == 1, 'Expected exactly one person with this ID.')
        return f"{matches[0]['prefix']}.{field}"

    def summary(self):
        """Return structural results for the parsed file without person details."""
        return {
            'persons': self.count,
            'references': len(self.references),
            'sha256': sha(self.data),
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


def check_patch_header(doc, patch):
    require(isinstance(patch, dict), 'The patch must be a JSON object.')
    version = patch.get('schema_version')
    require(type(version) is int and version == 1, 'Unknown patch version.')
    require(patch.get('source_sha256') == sha(doc.data), 'Source checksum does not match.')
    for key in ('person_id', 'reason'):
        require(isinstance(patch.get(key), str), f'Missing required text: {key}')
    evidence = patch.get('evidence', {})
    require(isinstance(evidence, dict) and all(isinstance(evidence.get(k), str)
            and evidence[k].strip() for k in ('source', 'finding', 'review_date')),
            'Evidence must include a source, finding, and review date.')
    review_date = evidence['review_date']
    require(re.fullmatch(r'\d{4}-\d{2}-\d{2}', review_date),
            'The review date must use YYYY-MM-DD.')
    try:
        date.fromisoformat(review_date)
    except ValueError as exc:
        raise STBError('The review date must be a valid calendar date.') from exc
    require(patch['reason'].strip(), 'Missing reason.')
    operation = patch.get('operation', 'edit_field')
    require(operation in ('edit_field', 'add_person'), 'Unknown patch operation.')
    return operation


def check_text(value):
    require(isinstance(value, str) and '\x00' not in value, 'Invalid replacement text.')
    try:
        length = len(value.encode('utf-8'))
    except UnicodeEncodeError as exc:
        raise STBError('Invalid replacement text.') from exc
    require(length <= 100000, 'Invalid replacement text.')


def check_baptism_date(value):
    if value:
        require(re.fullmatch(r'\d{2}\.\d{2}\.\d{4}', value),
                'The new baptism date must use DD.MM.YYYY.')
        try:
            datetime.strptime(value, '%d.%m.%Y')
        except ValueError as exc:
            raise STBError('The new baptism date must be a valid calendar date.') from exc


def parse_existing_date(value):
    for pattern in ('%d.%m.%Y', '%d %b %Y', '%Y-%m-%d'):
        try:
            return datetime.strptime(value.strip(), pattern).date()
        except ValueError:
            continue
    return None


def check_field_patch(doc, patch):
    for key in ('field', 'expected_old', 'new_value'):
        require(isinstance(patch.get(key), str), f'Missing required text: {key}')
    key = doc.field_key(patch['person_id'], patch['field'])
    require(doc.tokens[key].value == patch['expected_old'], 'The existing value does not match the patch.')
    value = patch['new_value']
    require(value != patch['expected_old'], 'The patch would make no change.')
    check_text(value)
    if patch['field'] == 'baptism_date':
        check_baptism_date(value)
    return key


def check_add_person_patch(doc, patch):
    allowed_keys = {'schema_version', 'operation', 'source_sha256', 'person_id',
                    'reason', 'evidence', 'created_at', 'person'}
    require(patch.keys() <= allowed_keys, 'Unsupported keys in the add-person patch.')
    require(doc.count < 10000, 'Maximum person count reached.')
    identity = patch['person_id'].removeprefix('$')
    require(ID_RE.fullmatch(identity), 'The new person ID must contain 36 hexadecimal characters.')
    require(all(p['id'] != identity for p in doc.people.values()), 'This person ID already exists.')
    person = patch.get('person')
    require(isinstance(person, dict) and person.keys() <= NEW_PERSON_TEXT_FIELDS | {'sex'},
            'Unsupported fields in the new person record.')
    text_fields = {key: person.get(key, '') for key in NEW_PERSON_TEXT_FIELDS}
    for value in text_fields.values():
        check_text(value)
    require(text_fields['given_name'].strip() or text_fields['surname'].strip(),
            'A given name or surname is required.')
    sex = person.get('sex')
    require(isinstance(sex, str) and sex in SEX_CODES, 'Sex must be male or female.')
    check_baptism_date(text_fields['baptism_date'])
    require(not text_fields['baptism_source'] or text_fields['baptism_date'],
            'A baptism source requires a baptism date.')
    new_date = parse_existing_date(text_fields['baptism_date'])
    for existing in doc.people.values():
        same_name = all(existing[k].strip().casefold() == text_fields[k].strip().casefold()
                        for k in ('given_name', 'surname'))
        if same_name:
            old_date = parse_existing_date(existing['baptism_date'])
            require(new_date and old_date and new_date != old_date,
                    'Possible duplicate based on name and baptism date.')
    created_at = patch.get('created_at')
    require(isinstance(created_at, str), 'Missing creation timestamp.')
    if created_at.endswith('Z'):
        created_at = created_at[:-1] + '+00:00'
    try:
        stamp = datetime.fromisoformat(created_at)
    except ValueError as exc:
        raise STBError('Invalid ISO 8601 creation timestamp.') from exc
    require(stamp.tzinfo is not None and stamp >= TIMESTAMP_EPOCH,
            'The creation timestamp must include a time zone and be in 1904 or later.')
    # Keep the native scientific notation with enough digits for whole seconds.
    timestamp = format((stamp - TIMESTAMP_EPOCH).total_seconds(), '.15e')
    return identity, text_fields, SEX_CODES[sex], timestamp


def encode_new_person(index, identity, fields, sex_code, timestamp):
    """Encode a person record without relationships, images, or additional events."""
    empty = packed_text('')
    zero = struct.pack('>I', 0)
    prefix = b''.join(packed_text(fields.get(key, '')) for key in PREFIX)
    events = [''] * 42
    for index_of_event in range(0, 42, 6):
        events[index_of_event] = '-1'
    events[9] = fields['baptism_source']
    return b''.join((
        struct.pack('>II', index, 0), prefix, zero,  # Index, name fields, and partner count
        packed_text(identity), empty * 6, zero, empty * 9, packed_text(fields['note']),
        struct.pack('>I', sex_code), zero * 6,  # Sex, parent slots, and flags
        zero * 4,  # Image count, image flags, and child count
        b''.join(packed_text(value) for value in events), zero * 4,
        packed_text(timestamp) * 25, zero * 2,
    ))


def validate_added_person(left, right, patch):
    identity, fields, sex_code, timestamp = check_add_person_patch(left, patch)
    index = left.count + 1
    require(right.count == index, 'The result must contain exactly one additional person.')
    person = right.people[index]
    require(person['id'] == identity, 'The new person ID does not match.')
    prefix = person['prefix']
    for key, expected in fields.items():
        token = 'extra_event.9' if key == 'baptism_source' else key
        require(right.tokens[f'{prefix}.{token}'].value == expected,
                f'The new value does not match: {key}.')
    require(right.tokens[f'{prefix}.sex_or_flag'].value == sex_code,
            'The sex value does not match.')
    old_tail = left.tokens['trailer_opaque'].start
    new_tail = right.tokens['trailer_opaque'].start
    inserted = right.data[old_tail:new_tail]
    require(inserted == encode_new_person(index, identity, fields, sex_code, timestamp),
            'The new person record contains unexpected data.')
    count = left.tokens['person_count']
    require(left.data[:count.start] == right.data[:count.start]
            and left.data[count.end:old_tail] == right.data[count.end:old_tail]
            and left.data[old_tail:] == right.data[new_tail:],
            'Bytes changed outside the new person record and person count.')
    require(left.data == right.data[:count.start] + count.encode()
            + right.data[count.end:old_tail] + right.data[new_tail:],
            'Reversing the change did not restore the original.')
    require(right.references == left.references + [(index, 'parent_slot1', 0), (index, 'parent_slot2', 0)],
            'Existing or new person references do not match.')
    return {'tool_version': __version__, 'checked_at_utc': datetime.now(timezone.utc).isoformat(),
            'operation': 'add_person', 'before': left.summary(), 'after': right.summary(),
            'person_index': index, 'person_id': patch['person_id'],
            'new_value': patch['person'],
            'checks': {'value_read_back': True, 'exactly_one_person_added': True,
                       'all_other_bytes_unchanged_except_count': True, 'inverse_equals_original': True,
                       'references_unchanged_and_new_slots_empty': True, 'both_roundtrips': True},
            'application_open_test': 'pending'}


def validate_change(before, after, patch):
    """Verify the output bytes against the original and the patch."""
    left, right = Document(before), Document(after)
    if check_patch_header(left, patch) == 'add_person':
        return validate_added_person(left, right, patch)
    key = check_field_patch(left, patch)
    require(left.tokens.keys() == right.tokens.keys(), 'The field structure changed.')
    left_values, right_values = left.values(), right.values()
    differences = [k for k in left.tokens if left_values[k] != right_values[k]]
    require(differences == [key], f'Unexpected changed fields: {differences}')
    require(right.tokens[key].value == patch['new_value'], 'The requested value was not written.')
    old, new = left.tokens[key], right.tokens[key]
    require(before[:old.start] == after[:new.start], 'Bytes before the target field changed.')
    require(before[old.end:] == after[new.end:], 'Bytes after the target field changed.')
    require(before == after[:new.start] + old.encode() + after[new.end:],
            'Reversing the change did not restore the original.')
    require(left.references == right.references, 'Relationship references changed.')
    require(left.count == right.count, 'The person count changed.')
    require([p['id'] for p in left.people.values()] ==
            [p['id'] for p in right.people.values()], 'Person IDs changed.')
    return {'tool_version': __version__, 'checked_at_utc': datetime.now(timezone.utc).isoformat(),
            'before': left.summary(), 'after': right.summary(),
            'changed_field': key, 'person_id': patch['person_id'],
            'old_value': old.value, 'new_value': new.value,
            'checks': {'value_read_back': True, 'exactly_one_field': True,
                       'all_other_bytes_unchanged': True, 'inverse_equals_original': True,
                       'references_unchanged': True, 'person_ids_unchanged': True,
                       'both_roundtrips': True},
            'application_open_test': 'pending',
            'scope': 'Structural verification of the locally studied format. '
                     'Some field meanings are still unknown.'}


def make_change(before, patch):
    doc = Document(before)
    if check_patch_header(doc, patch) == 'add_person':
        identity, fields, sex_code, timestamp = check_add_person_patch(doc, patch)
        count = doc.tokens['person_count']
        tail = doc.tokens['trailer_opaque'].start
        after = (before[:count.start] + struct.pack('>I', doc.count + 1) + before[count.end:tail]
                 + encode_new_person(doc.count + 1, identity, fields, sex_code, timestamp) + before[tail:])
    else:
        key = check_field_patch(doc, patch)
        token = doc.tokens[key]
        after = before[:token.start] + packed_text(patch['new_value']) + before[token.end:]
    validate_change(before, after, patch)
    return after


def write_new(path, data):
    with path.open('xb') as stream:
        stream.write(data)
        stream.flush()
        os.fsync(stream.fileno())


def prepare_media_context(source, directory, data):
    """Preserve relative local image paths without changing the STB bytes."""
    marker = b'Dateipfad+BILDER_Stammb/'
    if marker not in data:
        return {'status': 'No supported relative image path found'}
    source_images = source.parent / 'BILDER_Stammb'
    if not source_images.is_dir():
        return {'status': 'Image directory is missing next to the source file',
                'expected_source_directory': str(source_images)}
    target = source_images.resolve(strict=True)
    link = directory / 'BILDER_Stammb'
    # The temporary and final bundle directories share the same parent.
    link.symlink_to(os.path.relpath(target, directory), target_is_directory=True)
    require(link.is_dir() and link.resolve(strict=True) == target,
            'The image directory link does not resolve.')
    return {'status': 'Local image directory link verified', 'link': 'BILDER_Stammb',
            'target': str(target), 'stb_bytes_changed': False,
            'individual_image_links_checked': False}


def apply_bundle(source, patch, bundle):
    source = Path(source).resolve(strict=True)
    bundle = Path(bundle).absolute()
    require(not bundle.exists(), 'The output directory already exists. Choose a new path.')
    require(bundle.parent.is_dir(), 'The parent of the output directory does not exist.')
    before = source.read_bytes()
    after = make_change(before, patch)
    # Stage the bundle on the same filesystem so it can be renamed atomically.
    temporary = Path(tempfile.mkdtemp(prefix='.stb-verify-', dir=bundle.parent))
    try:
        write_new(temporary / 'original.STB', before)
        write_new(temporary / 'verified_copy.STB', after)
        write_new(temporary / 'patch.json', (json.dumps(patch, ensure_ascii=False, indent=2) + '\n').encode())
        disk_before = (temporary / 'original.STB').read_bytes()
        disk_after = (temporary / 'verified_copy.STB').read_bytes()
        require(disk_before == before, 'The backup does not match the source.')
        report = validate_change(disk_before, disk_after, patch)
        require(source.read_bytes() == before, 'The source file changed during verification.')
        report['media_context'] = prepare_media_context(source, temporary, disk_after)
        report['source_path'] = str(source)
        report['source_unchanged'] = True
        write_new(temporary / 'verification_report.json',
                  (json.dumps(report, ensure_ascii=False, indent=2) + '\n').encode())
        require(not bundle.exists(), 'The output directory appeared during verification.')
        # Rename the complete verified bundle into place.
        # The destination must be a new path.
        os.rename(temporary, bundle)
        return report
    finally:
        if temporary.exists():
            shutil.rmtree(temporary)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--version', action='version', version=f'%(prog)s {__version__}')
    commands = parser.add_subparsers(dest='command', required=True)
    inspect = commands.add_parser('inspect', help='Validate a tree and print a JSON report')
    inspect.add_argument('source', type=Path, help='Familienbande .STB file')
    inspect.add_argument('--person-id', help='Include fields for the specified person ID')
    for name in ('apply', 'verify'):
        cmd = commands.add_parser(name, help=f'{name} a JSON patch')
        cmd.add_argument('source', type=Path, help='Original .STB file')
        cmd.add_argument('patch', type=Path, help='JSON patch file')
        cmd.add_argument('target', type=Path,
                         help='New bundle directory for apply, or STB copy for verify')
    args = parser.parse_args(argv)

    try:
        if args.command == 'inspect':
            document = Document(args.source.read_bytes())
            result = document.summary()
            if args.person_id is not None:
                result['person'] = document.person_details(args.person_id)
        else:
            patch = json.loads(args.patch.read_text(encoding='utf-8'))
            if args.command == 'apply':
                result = apply_bundle(args.source, patch, args.target)
            else:
                result = validate_change(args.source.read_bytes(), args.target.read_bytes(), patch)
    except (STBError, ValueError, OSError, struct.error) as exc:
        parser.exit(2, f'ERROR: {exc}\n')

    # ASCII-safe JSON works even with a legacy console or redirected stdout.
    print(json.dumps(result, indent=2))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
