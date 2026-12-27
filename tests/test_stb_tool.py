"""Parser, writer, and CLI tests using independently encoded synthetic records."""

import hashlib
import json
from decimal import Decimal
from pathlib import Path
import struct
import subprocess
import sys
import tempfile
import unittest
from datetime import datetime, timezone

from stb_tool import (
    Document, STBError, __version__,
    make_change, validate_change, apply_bundle,
)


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


class WriteTests(unittest.TestCase):
    def setUp(self):
        self.data = tree(
            record(1, FIRST_ID, name='Léonie', surname='Example'),
            record(2, SECOND_ID, name='Ivo', surname='Example', parent=1),
        )
        self.doc = Document(self.data)
        self.source_sha = hashlib.sha256(self.data).hexdigest()

    def make_patch(self, **overrides):
        patch = {
            'schema_version': 1,
            'source_sha256': self.source_sha,
            'person_id': '$' + FIRST_ID,
            'reason': 'Correct baptism date',
            'evidence': {
                'source': 'Church register',
                'finding': 'Date corrected',
                'review_date': '2026-12-27',
            },
            'operation': 'edit_field',
            'field': 'baptism_date',
            'expected_old': '',
            'new_value': '15.03.1900',
        }
        patch.update(overrides)
        return patch

    def test_edit_field(self):
        patch = self.make_patch()
        after = make_change(self.data, patch)
        report = validate_change(self.data, after, patch)

        self.assertEqual(report['changed_field'], 'p1.baptism_date')
        self.assertEqual(report['old_value'], '')
        self.assertEqual(report['new_value'], '15.03.1900')
        self.assertTrue(report['checks']['value_read_back'])
        self.assertTrue(report['checks']['all_other_bytes_unchanged'])
        self.assertTrue(report['checks']['inverse_equals_original'])

        # Verify the modified document parses correctly
        new_doc = Document(after)
        details = new_doc.person_details(FIRST_ID)
        self.assertEqual(details['baptism_date'], '15.03.1900')

    def test_edit_field_wrong_old_value(self):
        patch = self.make_patch(expected_old='wrong')
        with self.assertRaisesRegex(STBError, 'existing value does not match'):
            make_change(self.data, patch)

    def test_edit_field_wrong_checksum(self):
        patch = self.make_patch(source_sha256='0' * 64)
        with self.assertRaisesRegex(STBError, 'checksum does not match'):
            make_change(self.data, patch)

    def test_edit_field_invalid_date(self):
        for value, error in (('invalid', 'DD.MM.YYYY'), ('31.02.1900', 'valid calendar date')):
            with self.subTest(value=value), self.assertRaisesRegex(STBError, error):
                make_change(self.data, self.make_patch(new_value=value))

    def test_invalid_review_date(self):
        patch = self.make_patch()
        patch['evidence']['review_date'] = '2026-02-31'
        with self.assertRaisesRegex(STBError, 'review date must be a valid calendar date'):
            make_change(self.data, patch)

    def test_edit_field_not_allowed(self):
        patch = self.make_patch(field='given_name')
        with self.assertRaisesRegex(STBError, 'Field cannot be edited'):
            make_change(self.data, patch)

    def test_add_person(self):
        new_id = f'{3:036X}'
        patch = self.make_patch(
            operation='add_person',
            person_id='$' + new_id,
            created_at='2026-12-27T12:00:00Z',
            person={
                'given_name': 'Max',
                'surname': 'Mustermann',
                'sex': 'male',
                'baptism_date': '01.01.2000',
            },
        )
        # Remove edit_field specific keys
        for key in ('field', 'expected_old', 'new_value'):
            patch.pop(key, None)

        after = make_change(self.data, patch)
        report = validate_change(self.data, after, patch)

        self.assertEqual(report['operation'], 'add_person')
        self.assertEqual(report['person_index'], 3)
        self.assertEqual(report['person_id'], '$' + new_id)
        self.assertTrue(report['checks']['exactly_one_person_added'])
        self.assertTrue(report['checks']['inverse_equals_original'])

        # Verify the modified document
        new_doc = Document(after)
        self.assertEqual(new_doc.count, 3)
        details = new_doc.person_details(new_id)
        self.assertEqual(details['given_name'], 'Max')
        self.assertEqual(details['surname'], 'Mustermann')
        expected_seconds = (datetime(2026, 12, 27, 12, tzinfo=timezone.utc)
                            - datetime(1904, 1, 1, tzinfo=timezone.utc)).total_seconds()
        for index in range(25):
            stamp = new_doc.tokens[f'p3.timestamp.{index}'].value
            self.assertRegex(stamp, r'^\d\.\d+e[+-]\d+$')
            self.assertEqual(Decimal(stamp), expected_seconds)

    def test_add_person_duplicate_id(self):
        patch = self.make_patch(
            operation='add_person',
            person_id='$' + FIRST_ID,  # Already exists
            created_at=datetime(2026, 12, 27, 12, 0, 0, tzinfo=timezone.utc).isoformat(),
            person={'given_name': 'Max', 'sex': 'male'},
        )
        for key in ('field', 'expected_old', 'new_value'):
            patch.pop(key, None)

        with self.assertRaisesRegex(STBError, 'already exists'):
            make_change(self.data, patch)

    def test_add_person_missing_name(self):
        new_id = f'{3:036X}'
        patch = self.make_patch(
            operation='add_person',
            person_id='$' + new_id,
            created_at=datetime(2026, 12, 27, 12, 0, 0, tzinfo=timezone.utc).isoformat(),
            person={'sex': 'male'},  # No given_name or surname
        )
        for key in ('field', 'expected_old', 'new_value'):
            patch.pop(key, None)

        with self.assertRaisesRegex(STBError, 'given name or surname is required'):
            make_change(self.data, patch)

    def test_apply_bundle(self):
        patch = self.make_patch()
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / 'source.stb'
            source.write_bytes(self.data)
            bundle = Path(directory) / 'output'

            report = apply_bundle(source, patch, bundle)

            self.assertTrue(bundle.exists())
            self.assertTrue((bundle / 'original.STB').exists())
            self.assertTrue((bundle / 'verified_copy.STB').exists())
            self.assertTrue((bundle / 'patch.json').exists())
            self.assertTrue((bundle / 'verification_report.json').exists())

            # Original unchanged
            self.assertEqual(source.read_bytes(), self.data)
            self.assertEqual((bundle / 'original.STB').read_bytes(), self.data)

            # Verified copy has the change
            new_doc = Document((bundle / 'verified_copy.STB').read_bytes())
            details = new_doc.person_details(FIRST_ID)
            self.assertEqual(details['baptism_date'], '15.03.1900')

            self.assertEqual(report['source_unchanged'], True)

    def test_apply_bundle_existing_directory(self):
        patch = self.make_patch()
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / 'source.stb'
            source.write_bytes(self.data)
            bundle = Path(directory) / 'output'
            bundle.mkdir()  # Already exists

            with self.assertRaisesRegex(STBError, 'already exists'):
                apply_bundle(source, patch, bundle)


class WriteCLITests(unittest.TestCase):
    def run_cli(self, *args):
        return subprocess.run(
            [sys.executable, '-m', 'stb_tool', *args],
            text=True,
            encoding='utf-8',
            capture_output=True,
        )

    def setUp(self):
        self.data = tree(record(1, FIRST_ID, name='Léonie', surname='Example'))
        self.source_sha = hashlib.sha256(self.data).hexdigest()

    def make_patch(self):
        return {
            'schema_version': 1,
            'source_sha256': self.source_sha,
            'person_id': '$' + FIRST_ID,
            'reason': 'Correct baptism date',
            'evidence': {
                'source': 'Church register',
                'finding': 'Date corrected',
                'review_date': '2026-12-27',
            },
            'operation': 'edit_field',
            'field': 'baptism_date',
            'expected_old': '',
            'new_value': '15.03.1900',
        }

    def test_apply_and_verify_cli(self):
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / 'source.stb'
            source.write_bytes(self.data)
            patch_file = Path(directory) / 'patch.json'
            patch_file.write_text(json.dumps(self.make_patch()))
            bundle = Path(directory) / 'output'

            # Apply
            result = self.run_cli('apply', str(source), str(patch_file), str(bundle))
            self.assertEqual(result.returncode, 0, result.stderr)
            report = json.loads(result.stdout)
            self.assertEqual(report['source_unchanged'], True)

            # Verify
            verified_copy = bundle / 'verified_copy.STB'
            result = self.run_cli('verify', str(source), str(patch_file), str(verified_copy))
            self.assertEqual(result.returncode, 0, result.stderr)
            report = json.loads(result.stdout)
            self.assertTrue(report['checks']['value_read_back'])

    def test_apply_cli_invalid_patch(self):
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / 'source.stb'
            source.write_bytes(self.data)
            patch_file = Path(directory) / 'patch.json'
            bundle = Path(directory) / 'output'

            for content, message in (('{', 'ERROR:'), ('{}', 'Unknown patch version'),
                                     ('[]', 'The patch must be a JSON object')):
                with self.subTest(content=content):
                    patch_file.write_text(content)
                    result = self.run_cli('apply', str(source), str(patch_file), str(bundle))
                    self.assertEqual(result.returncode, 2)
                    self.assertIn(message, result.stderr)
                    self.assertNotIn('Traceback', result.stderr)
                    self.assertFalse(bundle.exists())


if __name__ == '__main__':
    unittest.main()
