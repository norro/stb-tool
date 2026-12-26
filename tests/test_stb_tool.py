"""Parser and CLI tests using independently encoded synthetic records."""

import hashlib
import json
from pathlib import Path
import struct
import subprocess
import sys
import tempfile
import unittest

from stb_tool import Document, STBError, __version__


SIGNATURE = b'\x05Linux\x0a02.07.2005'
FIRST_ID = f'{1:036X}'
SECOND_ID = f'{2:036X}'
TRAILER = b'Synthetic settings: Merkerdaten' + b'\0' * 100


def uint(*values):
    return struct.pack(f'>{len(values)}I', *values)


def texts(*values):
    fields = (value.encode('utf-8') if isinstance(value, str) else value for value in values)
    return b''.join(uint(len(field)) + field for field in fields)


def record(index, identity, *, name='Léonie', surname='Example',
           reserved=0, partner=0, parent=0, child=0, image=False):
    partners = uint(1, partner, 0) + texts(*([''] * 31)) if partner else uint(0)
    images = uint(1) + texts('mock.jpg', '', '') if image else uint(0)
    children = uint(1, child) if child else uint(0)
    return b''.join((
        uint(index, reserved),
        texts(name, '', '', surname, '', '12.03.2000', 'Exampletown', '', ''),
        partners,
        texts(identity, *([''] * 6)),
        uint(0),
        texts(*([''] * 9), 'Synthetic note'),
        uint(0, parent, 0, 0, 0, 0, 0),
        images,
        uint(0, 0),
        children,
        texts(*([''] * 9), 'Synthetic register', *([''] * 32)),
        uint(0, 0, 0, 0),
        texts(*([''] * 25)),
        uint(0, 0),
    ))


def tree(*records, header=b'\0' * 72, trailer=TRAILER):
    return SIGNATURE + uint(len(records)) + header + b''.join(records) + trailer


class DocumentTests(unittest.TestCase):
    def test_roundtrip_and_report(self):
        data = tree(
            record(1, FIRST_ID, partner=2, child=2, image=True),
            record(2, SECOND_ID, name='Ivo', parent=1),
            header=b'\xd2' * 72,
            trailer=TRAILER + b'\xff',
        )
        document = Document(data)

        self.assertEqual(document.serialize(), data)
        self.assertEqual(document.summary(), {
            'persons': 2,
            'references': 6,
            'sha256': hashlib.sha256(data).hexdigest(),
            'bytes': len(data),
            'roundtrip': True,
            'reference_targets_valid': True,
            'opaque_regions_validated': False,
        })
        self.assertIn((1, 'partner0', 2), document.references)
        self.assertIn((1, 'child0', 2), document.references)
        self.assertIn((2, 'parent_slot1', 1), document.references)
        details = document.person_details('$' + FIRST_ID)
        self.assertEqual(details['given_name'], 'Léonie')
        self.assertEqual(details['note'], 'Synthetic note')
        self.assertEqual(details['baptism_source'], 'Synthetic register')

    def test_familienbande_linux_fixture(self):
        directory = Path(__file__).with_name('fixtures')
        data = (directory / 'familienbande-linux-26.11.12.stb').read_bytes()
        document = Document(data)

        self.assertEqual(document.serialize(), data)
        self.assertEqual(document.count, 3)
        self.assertEqual([person['given_name'] for person in document.people.values()],
                         ['Mira', 'Ivo', 'Léonie'])
        self.assertEqual(document.people[1]['birth_place'], 'Exampletown')
        self.assertIn((1, 'partner0', 2), document.references)
        self.assertIn((1, 'child0', 3), document.references)
        self.assertIn((3, 'parent_slot1', 1), document.references)
        self.assertIn((3, 'parent_slot2', 2), document.references)

    def test_variable_header_lengths(self):
        for label in (b'', 'Unbekannt'.encode(), 'Inconnu'.encode()):
            header = b'\xff' * 12 + bytes(11) + bytes([len(label)]) + label + b'\x05short' + bytes(17)
            data = tree(record(1, FIRST_ID), header=header)
            with self.subTest(label=label):
                self.assertEqual(Document(data).serialize(), data)

    def test_unknown_person(self):
        document = Document(tree(record(1, FIRST_ID)))
        with self.assertRaisesRegex(STBError, 'No matching person ID'):
            document.person_details(SECOND_ID)

    def test_invalid_headers_and_trailer(self):
        valid_record = record(1, FIRST_ID)
        for data, message in (
            (b'Unsupported', 'Unsupported Familienbande format signature'),
            (SIGNATURE + uint(1), 'Truncated header'),
            (tree(), 'Invalid person count'),
            (SIGNATURE + uint(10001) + bytes(72), 'Invalid person count'),
            (tree(valid_record, trailer=b'Merkerdaten'), 'Missing or unrecognized trailer'),
            (tree(valid_record, trailer=b'x' * 100), 'Missing or unrecognized trailer'),
        ):
            with self.subTest(message=message), self.assertRaisesRegex(STBError, message):
                Document(data)

    def test_invalid_records(self):
        for records, message in (
            ((record(2, FIRST_ID),), 'Invalid person record order'),
            ((record(1, FIRST_ID, reserved=1),), 'Unknown record type'),
            ((record(1, FIRST_ID, name=b'\xff'),), 'Invalid UTF-8'),
            ((record(1, FIRST_ID, name='Null\0'),), 'NUL byte in text'),
            ((record(1, 'bad-id'),), 'Invalid person ID'),
            ((record(1, FIRST_ID, parent=3),), 'Invalid person reference'),
            ((record(1, FIRST_ID), record(2, FIRST_ID)), 'Duplicate person ID'),
        ):
            with self.subTest(message=message), self.assertRaisesRegex(STBError, message):
                Document(tree(*records))

    def test_truncated_record_and_excessive_text_length(self):
        header = SIGNATURE + uint(1) + bytes(72)
        for payload, message in (
            (header, 'Truncated integer'),
            (header + uint(1, 0), 'Missing text length'),
            (header + uint(1, 0, 1_000_001), 'Invalid text length'),
            (header + uint(1, 0, 100) + b'short', 'Invalid text length'),
        ):
            with self.subTest(message=message), self.assertRaisesRegex(STBError, message):
                Document(payload)


class CLITests(unittest.TestCase):
    def run_cli(self, *args):
        return subprocess.run(
            [sys.executable, '-m', 'stb_tool', *args],
            text=True,
            encoding='utf-8',
            capture_output=True,
        )

    def test_version(self):
        result = self.run_cli('--version')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue(result.stdout.strip().endswith(f' {__version__}'))

    def test_inspect_is_read_only_and_person_details_are_opt_in(self):
        data = tree(record(1, FIRST_ID))
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / 'synthetic file.stb'
            source.write_bytes(data)
            summary = self.run_cli('inspect', str(source))
            details = self.run_cli('inspect', str(source), '--person-id', '$' + FIRST_ID)
            self.assertEqual(source.read_bytes(), data)
            self.assertEqual(list(source.parent.iterdir()), [source])

        self.assertEqual(summary.returncode, 0, summary.stderr)
        self.assertEqual(details.returncode, 0, details.stderr)
        self.assertNotIn('person', json.loads(summary.stdout))
        self.assertNotIn(FIRST_ID, summary.stdout)
        self.assertEqual(json.loads(details.stdout)['person']['given_name'], 'Léonie')

    def test_cli_errors_go_to_stderr(self):
        with tempfile.TemporaryDirectory() as directory:
            filename = Path(directory) / 'sample.stb'
            missing = self.run_cli('inspect', str(filename))
            filename.write_bytes(b'Not STB')
            invalid = self.run_cli('inspect', str(filename))
            filename.write_bytes(tree(record(1, FIRST_ID)))
            unknown_person = self.run_cli('inspect', str(filename), '--person-id', SECOND_ID)

        for result, message in (
            (missing, 'sample.stb'),
            (invalid, 'Unsupported Familienbande format signature'),
            (unknown_person, 'No matching person ID'),
        ):
            with self.subTest(message=message):
                self.assertEqual(result.returncode, 2)
                self.assertEqual(result.stdout, '')
                self.assertIn(message, result.stderr)


if __name__ == '__main__':
    unittest.main()
