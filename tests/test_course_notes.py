"""Course catalog tests use temporary site files and never call an image service."""
import base64
import io
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
import urllib.error
import zipfile

from server import course_cover, course_files
from server.export_public import export_public
from server.server import Store, Problem


WEBP = 'data:image/webp;base64,' + base64.b64encode(b'RIFF0000WEBPfixture').decode()


class CourseTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.store = Store(self.root)
        self.addCleanup(self.store.process_lock.close)
        self.store.mutate('initialize', {'expectedRevision': 0})
        self.course = dict(title='数学分析', english='Analysis', termId='fall-2025',
                           color='pine', figure='wave', variant=7)

    def save(self, revision, **changes):
        return self.store.mutate('course-notes', dict(expected=revision,
                                 value={**self.course, **changes}))['courseNotes']['courses']

    def test_add_override_conflict_and_export(self):
        self.save(0, id='sample-wave')
        added = self.save(1, title='几何', english='Geometry', image=WEBP, prompt='private')[1]
        self.assertNotIn('prompt', added)
        with self.assertRaises(Problem) as conflict:
            self.save(1, id=added['id'])
        self.assertEqual(conflict.exception.status, 409)
        entries = self.save(2, id=added['id'], title='几何学', keepImage=True)
        self.assertEqual([c['title'] for c in entries], ['数学分析', '几何学'])
        self.assertEqual(entries[1]['image'], added['image'])
        with zipfile.ZipFile(io.BytesIO(self.store.export())) as backup:
            self.assertIn(added['image']['path'], backup.namelist())
            self.assertEqual(json.loads(backup.read('data/site.json'))['courseNotes']['courses'], entries)
        public = export_public(self.root)['courseNotes']['courses'][1]['image']
        self.assertTrue(public['path'].startswith('assets/published/'))
        self.assertTrue((self.root / 'public' / public['path']).is_file())
        self.assertIsNone(self.save(3, id=added['id'])[1]['image'])

    def test_attachment_preservation_export_conflict_and_removal(self):
        request = dict(id='sample-wave', action='add-file', fileTitle='复习资料',
                       upload=dict(name='复习.pdf', data=base64.b64encode(b'%PDF-1.7\n%%EOF').decode()))
        added = self.save(0, **request)[0]
        item = added['files'][0]
        self.assertEqual(item['file']['type'], 'application/pdf')
        self.assertEqual(item['file']['name'], '复习.pdf')
        self.assertNotIn('upload', added)
        with self.assertRaises(Problem) as conflict:
            self.save(0, **request)
        self.assertEqual(conflict.exception.status, 409)
        with self.assertRaises(Problem):
            self.save(1, **request)
        updated = self.save(1, id=added['id'], overview='课程介绍', files=[])[0]
        self.assertEqual(updated['files'], [item])
        self.assertEqual(updated['overview'], '课程介绍')
        removed = self.save(2, action='remove-file', id=added['id'], fileId=item['id'])[0]
        self.assertEqual(removed['files'], [])
        self.assertEqual(removed['overview'], '课程介绍')
        self.assertTrue((self.root / item['file']['path']).exists())
        self.assertFalse(export_public(self.root)['courseNotes']['courses'][0]['files'])

    def test_first_page_is_public_only_and_removed_with_pdf(self):
        original = b'%PDF-1.7\n%%EOF'
        course = self.save(0, id='sample-wave', action='add-file', fileTitle='讲义',
                           upload=dict(name='讲义.pdf', data=base64.b64encode(original).decode()))[0]
        def exported():
            return export_public(self.root)['courseNotes']['courses'][0]['files']
        with patch('server.export_public.first_page', side_effect=RuntimeError):
            self.assertNotIn('firstPage', exported()[0])
        with patch('server.export_public.first_page', return_value=(b'page', 641)) as render:
            entry = exported()[0]
            render.assert_called_once_with(original)
        self.assertEqual(entry['firstPage']['pages'], 641)
        image = self.root / 'public' / entry['firstPage']['path']
        self.assertEqual(image.read_bytes(), b'page')
        self.assertEqual((self.root / 'public' / entry['file']['path']).read_bytes(), original)
        self.assertNotIn('firstPage', (self.root / 'data/site.json').read_text(encoding='utf-8'))
        self.save(1, id=course['id'], action='remove-file', fileId=entry['id'])
        self.assertEqual(exported(), [])
        self.assertFalse(image.exists())

    @patch('server.course_files.office_pdf', return_value=b'%PDF-1.7\n%%EOF')
    def test_original_and_office_preview_in_backup_and_public_snapshot(self, convert):
        doc = io.BytesIO()
        with zipfile.ZipFile(doc, 'w') as archive:
            archive.writestr('word/document.xml', '<doc/>')
            archive.writestr('[Content_Types].xml', '<types/>')
        course = self.save(0, materials='讲义', image=WEBP)[0]
        upload = dict(name='讲义.docx', data=base64.b64encode(doc.getvalue()).decode())
        updated = self.save(1, id=course['id'], action='add-file', upload=upload, fileTitle='讲义')[0]
        convert.assert_called_once_with(doc.getvalue(), '.docx')
        self.assertEqual(updated['image'], course['image'])
        self.assertEqual(updated['materials'], '讲义')
        item = updated['files'][0]
        with patch('server.export_public.first_page', return_value=(b'page', 2)) as render:
            snapshot = export_public(self.root)['courseNotes']['courses'][0]['files'][0]
            render.assert_called_once_with(convert.return_value)
        self.assertEqual(snapshot['firstPage']['pages'], 2)
        with zipfile.ZipFile(io.BytesIO(self.store.export())) as archive:
            for key, expected in [('file', doc.getvalue()), ('preview', convert.return_value)]:
                self.assertEqual(archive.read(item[key]['path']), expected)
                self.assertTrue(snapshot[key]['path'].startswith('assets/published/'))
                self.assertEqual((self.root / 'public' / snapshot[key]['path']).read_bytes(), expected)

    def test_course_upload_size_boundary(self):
        self.assertEqual(course_files.MAX_BYTES, 100 * 1024 * 1024)
        # 100 MB and 100 MB + 1 have the same Base64 length. Exercise both checks cheaply.
        with patch.object(course_files, 'MAX_BYTES', 100):
            for size in (101, 103, 100):
                data = b'%PDF-' + b' ' * (size - 10) + b'%%EOF'
                upload = dict(name='lecture.pdf', data=base64.b64encode(data).decode())
                if size > 100:
                    with self.assertRaisesRegex(ValueError, '100 MB'):
                        course_files.prepare(upload)
                else:
                    self.assertEqual(course_files.prepare(upload)[2], data)

    def test_bad_attachment_does_not_change_catalog(self):
        for name in ['x.exe', '../x.pdf', 'x.png', 'x.jpg', 'x.doc', 'x.docx', 'x.ppt', 'x.pptx', 'x.pdf']:
            with self.subTest(name=name), self.assertRaises(Problem):
                self.save(0, id='sample-wave', action='add-file', fileTitle='讲义',
                          upload={'name': name, 'data': 'eA=='})
        self.assertNotIn('courseNotes', self.store.state())

    def test_details_round_trip_preserve_cover_and_clear(self):
        added = self.save(0, image=WEBP)[0]
        details = dict(overview='第一段\n\n第二段', materials='讲义\n习题')
        edited = self.save(1, id=added['id'], keepImage=True, **details)[0]
        self.assertEqual(edited, {**added, **details})
        renamed = self.save(2, id=added['id'], title='分析', color='wine', keepImage=True)[0]
        self.assertEqual(renamed, {**edited, 'title': '分析', 'color': 'wine'})
        with self.assertRaises(Problem) as conflict:
            self.save(2, id=added['id'], overview='旧版本')
        self.assertEqual(conflict.exception.status, 409)
        public = export_public(self.root)['courseNotes']['courses'][0]
        for key, value in details.items():
            self.assertEqual(public[key], value)
        cleared = self.save(3, id=added['id'], overview='', materials='  ', keepImage=True)[0]
        self.assertEqual((cleared['overview'], cleared['materials']), ('', ''))

    def test_parametric_cover_round_trip(self):
        lines = dict(angle=-35, density=3, overlay='neural')
        course = self.save(0, figure='helix', lineArt={**lines, 'prompt': 'private'})[0]
        self.assertEqual(course['lineArt'], lines)
        updated = self.save(1, id=course['id'], figure='helix', overview='简介')[0]
        self.assertEqual(updated['lineArt'], lines)
        self.assertEqual(export_public(self.root)['courseNotes']['courses'][0]['lineArt'], lines)
        for invalid in [False, {}, dict(angle=181), dict(density=0), dict(angle=True),
                        dict(overlay='invalid'), dict(overlay=[]), dict(density=4)]:
            with self.subTest(invalid=invalid), self.assertRaises(Problem):
                self.save(2, lineArt={**lines, **invalid} if invalid else invalid)
        legacy = self.save(2, id=course['id'], lineArt=None)[0]
        self.assertNotIn('lineArt', legacy)
        self.assertEqual(legacy['overview'], '简介')

    def delete(self, revision, identifier, term='fall-2025'):
        return self.store.mutate('course-notes', dict(expected=revision, value=dict(
            action='delete', id=identifier, termId=term)))['courseNotes']

    def test_delete_sample_override_and_new_course(self):
        self.save(0, id='sample-wave', overview='概述', materials='讲义')
        added = self.save(1, title='新科目')[1]
        catalog = self.delete(2, 'sample-tree')
        self.assertEqual(catalog['deletedSamples'], ['sample-tree'])
        self.assertEqual(len(catalog['courses']), 2)
        catalog = self.delete(3, 'sample-wave')
        self.assertEqual(catalog['courses'], [added])
        self.assertEqual(catalog['deletedSamples'], ['sample-tree', 'sample-wave'])
        catalog = self.delete(4, added['id'])
        self.assertEqual(catalog['revision'], 5)
        self.assertEqual(catalog['courses'], [])
        self.assertEqual(self.store.state()['courseNotes'], catalog)
        self.assertEqual(export_public(self.root)['courseNotes'], catalog)
        with zipfile.ZipFile(io.BytesIO(self.store.export())) as backup:
            self.assertEqual(json.loads(backup.read('data/site.json'))['courseNotes'], catalog)
        for identifier in ['sample-tree', 'sample-wave', added['id']]:
            with self.assertRaises(Problem):
                self.delete(5, identifier)
            with self.assertRaises(Problem):
                self.save(5, id=identifier)

    def test_reject_stale_or_invalid_delete(self):
        saved = self.save(0, id='sample-wave')
        for revision, identifier, term in [(0, 'sample-wave', 'fall-2025'),
                                           (1, 'sample-wave', 'spring-2026'),
                                           (1, '', 'fall-2025'), (1, 'unknown', 'fall-2025')]:
            with self.assertRaises(Problem):
                self.delete(revision, identifier, term)
        with self.assertRaises(Problem):
            self.save(1, action='delete', id='sample-wave')
        self.assertEqual(self.store.state()['courseNotes'], dict(revision=1, courses=saved))

    def test_reject_invalid_values(self):
        for values in [dict(termId='unknown'), dict(title=' '), dict(english='x' * 101),
                       dict(overview={}), dict(materials=[]), dict(overview='字' * 5001),
                       dict(materials='字' * 5001), dict(variant=-1), dict(figure='invalid'), dict(color='invalid'),
                       dict(image={'path': 'invalid'}), dict(id='sample-rings'), dict(id='missing')]:
            with self.subTest(values=values), self.assertRaises(Problem):
                self.save(0, **values)
        self.assertNotIn('courseNotes', self.store.state())

    @patch.dict(os.environ, {'OPENAI_API_KEY': 'test-only'})
    @patch('server.course_cover.urllib.request.build_opener')
    def test_illustration_preview(self, build):
        send = build.return_value.open
        response = send.return_value.__enter__.return_value
        response.read.return_value = json.dumps({'data': [{'b64_json': WEBP.split(',')[1]}]})
        self.assertEqual(course_cover.generate('轨道'), WEBP)
        request = send.call_args.args[0]
        self.assertEqual(request.full_url, 'https://api.openai.com/v1/images/generations')
        self.assertEqual(request.get_method(), 'POST')
        self.assertEqual(json.loads(request.data)['output_format'], 'webp')
        self.assertNotIn('Authorization', request.headers)
        self.assertEqual(request.get_header('Authorization'), 'Bearer test-only')
        for code in (401, 403, 404, 429):
            send.side_effect = urllib.error.HTTPError(request.full_url, code, 'test-only', {}, io.BytesIO())
            with self.assertRaisesRegex(course_cover.CoverError, str(code)) as caught:
                course_cover.generate('轨道')
            self.assertNotIn('test-only', str(caught.exception))
        with patch.dict(os.environ, {'OPENAI_API_KEY': ''}), self.assertRaises(course_cover.CoverError):
            course_cover.generate('轨道')
        self.assertEqual(send.call_count, 5)

    @patch.dict(os.environ, {'OPENAI_API_KEY': 'test-only', 'COURSE_IMAGE_MODEL': 'example'})
    @patch('server.course_cover.urllib.request.build_opener')
    def test_model_check_is_read_only(self, build):
        send = build.return_value.open
        send.return_value.__enter__.return_value.read.return_value = b'{"id":"example"}'
        course_cover.check_connection()
        request = send.call_args.args[0]
        self.assertEqual(request.full_url, 'https://api.openai.com/v1/models/example')
        self.assertEqual(request.get_method(), 'GET')
        self.assertIsNone(request.data)
        send.side_effect = urllib.error.URLError(TimeoutError())
        with self.assertRaisesRegex(course_cover.CoverError, '超时'):
            course_cover.check_connection()
