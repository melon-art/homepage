"""File persistence, migration, conflicts, rollback and HTTP access boundary checks."""
import base64
import copy
import json
import io
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import patch
import urllib.error
import urllib.request
import zipfile
from http.server import ThreadingHTTPServer

from server.export_public import export_gallery
from server.auth import AuthStore
from server.server import Store, Handler, Problem, atomic_json

PNG = 'data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+jCZYAAAAASUVORK5CYII='


class StorageTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.store = Store(self.root)

    def tearDown(self):
        self.store.process_lock.close()
        self.temp.cleanup()

    def test_account_roles_and_sessions(self):
        auth = AuthStore(self.root / '.local/accounts.sqlite3')
        viewer = auth.create_user('viewer_one', 'a-secure-password1', 'viewer')
        editor = auth.create_user('editor_one', 'another-secure-password1', 'editor')
        self.assertEqual(auth.authenticate('viewer_one', 'a-secure-password1')['role'], 'viewer')
        self.assertEqual(auth.authenticate('editor_one', 'another-secure-password1')['role'], 'editor')
        self.assertIsNone(auth.authenticate('viewer_one', 'wrong-password'))
        token = auth.start_session(editor['id'])
        self.assertEqual(auth.user_for_token(token)['role'], 'editor')
        auth.delete_session(token)
        self.assertIsNone(auth.user_for_token(token))
        auth.close()

    def initialize(self):
        self.store.mutate('initialize', {'expectedRevision': 0})

    def test_migration_preserves_content_files_and_private_drafts(self):
        snapshot = dict(profile=dict(name='Example', introduction='Bold color', introductionRuns=[dict(text='Bold ', bold=True), dict(text='color', color='#866b35')], photo=dict(name='photo.png', data=PNG), cv=dict(name='cv.pdf', data='data:application/pdf;base64,' + base64.b64encode(b'%PDF-1.4\nexample').decode())),
                        news=[dict(id='n1', date='2026-11-04', body='News', createdAt=111, image=dict(name='news.png', data=PNG), file=dict(name='text.txt', data='data:text/plain;base64,aGVsbG8='))],
                        updates=[dict(id='u1', date='2026-11-04', body='Public', sectionId='home', pageId='about', anchorId='about-title', status='published', createdAt=222), dict(id='u2', date='2026-11-03', body='Private draft', status='draft', image=dict(name='draft.png', data=PNG), createdAt=333)])
        state = self.store.mutate('migrate', dict(expectedRevision=0, snapshot=snapshot))
        site, drafts = self.store.read()
        self.assertEqual(len(state['updates']), 2)
        self.assertEqual(site['news'][0]['createdAt'], 111)
        self.assertEqual(site['profile']['introductionRuns'], snapshot['profile']['introductionRuns'])
        self.assertEqual(drafts['updates'][0]['body'], 'Private draft')
        self.assertNotIn('Private draft', self.store.public.read_text())
        self.assertNotIn('base64,', self.store.public.read_text())
        self.assertTrue(self.store.asset_path(site['profile']['photo']['path']).exists())
        self.assertTrue(drafts['updates'][0]['image']['path'].startswith('api/draft-assets/'))
        backup = list((self.root / '.local/backups').glob('migration-*/browser-snapshot.json'))
        self.assertEqual(len(backup), 1)
        self.assertEqual(json.loads(backup[0].read_text())['news'][0]['file']['data'], 'data:text/plain;base64,aGVsbG8=')
        with self.assertRaises(Problem):
            self.store.mutate('migrate', dict(expectedRevision=site['revision'], snapshot=snapshot))

    def test_stale_edits_and_deleted_records_are_not_overwritten(self):
        self.initialize()
        state = self.store.mutate('profile', dict(expected=self.store.state()['profileRevision'], value={'name': 'First'}))
        with self.assertRaises(Problem) as error:
            self.store.mutate('profile', dict(expected=0, value={'name': 'Stale'}))
        self.assertEqual(error.exception.status, 409)
        self.assertEqual(self.store.state()['profile']['name'], 'First')
        value = dict(id='n1', date='2026-11-04', body='Saved')
        state = self.store.mutate('news', dict(value=value, expected=None))
        version = state['news'][0]['updatedAt']
        self.store.mutate('news', dict(action='delete', id='n1', expected=version))
        with self.assertRaises(Problem):
            self.store.mutate('news', dict(value={**value, 'body': 'Resurrection'}, expected=version))
        self.assertEqual(self.store.state()['news'], [])

    def test_invalid_inputs_leave_original_file_unchanged(self):
        self.initialize()
        before = self.store.public.read_bytes()
        for value in [dict(date='2026-02-30', body='bad'), dict(date='2026-11-04', body='x' * 2001), dict(date='2026-11-04', body='image', image=dict(name='bad.png', data='data:image/png;base64,YmFk'))]:
            with self.assertRaises(Problem):
                self.store.mutate('news', dict(value=value, expected=None))
            self.assertEqual(self.store.public.read_bytes(), before)
        with self.assertRaises(Problem):
            self.store.asset_path('assets/uploads/../../.local/drafts.json')

    def test_update_draft_publish_edit_conflict_and_delete(self):
        self.initialize()
        value = dict(id='u1', date='2026-11-04', body='Draft', status='draft',
                     image=dict(name='preview.png', data=PNG))
        state = self.store.mutate('updates', dict(value=value, expected=None))
        draft = state['updates'][0]
        self.assertEqual(self.store.state()['updates'], [])
        self.assertTrue(draft['image']['path'].startswith('api/draft-assets/'))
        published = {**draft, 'body': 'Published', 'status': 'published',
                     'sectionId': 'home', 'pageId': 'about', 'anchorId': ''}
        self.store.mutate('updates', dict(value=published, expected=draft['updatedAt']))
        entry = self.store.state()['updates'][0]
        self.assertTrue(entry['image']['path'].startswith('assets/uploads/'))
        self.assertEqual(entry['createdAt'], draft['createdAt'])
        with self.assertRaises(Problem):
            self.store.mutate('updates', dict(value=draft, expected=draft['updatedAt']))
        self.store.mutate('updates', dict(value={**entry, 'status': 'draft'}, expected=entry['updatedAt']))
        draft = self.store.state(True)['updates'][0]
        self.assertEqual(self.store.state()['updates'], [])
        self.store.mutate('updates', dict(action='delete', id='u1', expected=draft['updatedAt']))
        with self.assertRaises(Problem):
            self.store.mutate('updates', dict(value=draft, expected=draft['updatedAt']))
        self.assertEqual(self.store.state(True)['updates'], [])

    def test_social_update_target(self):
        self.initialize()
        value = dict(id='social-update', date='2026-12-22', body='Social', status='published',
                     sectionId='social', pageId='social', anchorId='')
        for invalid in (dict(sectionId='home'), dict(anchorId='mine')):
            with self.assertRaises(Problem):
                self.store.mutate('updates', dict(value={**value, **invalid}, expected=None))
        state = self.store.mutate('updates', dict(value=value, expected=None))
        self.assertEqual(state['updates'][0]['pageId'], 'social')

    def test_food_map_update_target_publishes_and_preserves_validation(self):
        self.initialize()
        value = dict(id='food-update', date='2026-11-06', body='Map update',
                     status='draft', sectionId='activities', pageId='food-map', anchorId='')
        draft = self.store.mutate('updates', dict(value=value, expected=None))['updates'][0]
        self.assertEqual(self.store.state()['updates'], [])
        state = self.store.mutate('updates', dict(value={**draft, 'status': 'published'}, expected=draft['updatedAt']))
        entry = state['updates'][0]
        self.assertEqual((entry['sectionId'], entry['pageId'], entry['anchorId']), ('activities', 'food-map', ''))
        self.assertEqual(entry['createdAt'], draft['createdAt'])
        self.assertEqual(json.loads(self.store.public.read_text())['updates'][0]['pageId'], 'food-map')
        before = self.store.public.read_bytes()
        for invalid in [{**entry, 'sectionId': 'home'}, {**entry, 'anchorId': 'unknown'},
                        {**entry, 'pageId': 'guaban-read'}, {**entry, 'pageId': 'concepts'},
                        {**entry, 'pageId': 'https://unrelated.example'}]:
            with self.assertRaises(Problem):
                self.store.mutate('updates', dict(value=invalid, expected=entry['updatedAt']))
            self.assertEqual(self.store.public.read_bytes(), before)
        with self.assertRaises(Problem):
            self.store.mutate('updates', dict(value={**entry, 'body': 'Stale edit'}, expected=draft['updatedAt']))
        state = self.store.mutate('updates', dict(value={**entry, 'pageId': 'activities'}, expected=entry['updatedAt']))
        self.assertEqual(state['updates'][0]['pageId'], 'activities')

    def test_explore_edits_preserve_routes_and_backup_uploaded_image(self):
        self.initialize()
        previous = self.store.state()['explore'][0]
        original_profile = self.store.state()['profile']
        value = {**previous, 'name': '新标题', 'description': '新的介绍',
                 'file': 'https://unrelated.example', 'kind': 'changed',
                 'image': dict(name='card.png', data=PNG)}
        state = self.store.mutate('explore', dict(value=value, expected=previous['updatedAt']))
        card = state['explore'][0]
        self.assertEqual(card['name'], '新标题')
        self.assertEqual(card['description'], '新的介绍')
        self.assertEqual(card['file'], previous['file'])
        self.assertEqual(card['kind'], previous['kind'])
        self.assertEqual(state['profile'], original_profile)
        self.assertEqual([e['id'] for e in state['explore']], ['food', 'read', 'concepts'])
        self.assertTrue(self.store.asset_path(card['image']['path']).exists())
        with zipfile.ZipFile(io.BytesIO(self.store.export())) as archive:
            self.assertIn(card['image']['path'], archive.namelist())
        before = self.store.public.read_bytes()
        for invalid in [{**card, 'name': ' '}, {**card, 'description': 'x' * 161},
                        {**card, 'image': dict(name='broken.png', data='data:image/png;base64,YmFk')}]:
            with self.assertRaises(Problem):
                self.store.mutate('explore', dict(value=invalid, expected=card['updatedAt']))
            self.assertEqual(before, self.store.public.read_bytes())
        with self.assertRaises(Problem):
            self.store.mutate('explore', dict(value=previous, expected=previous['updatedAt']))
        self.assertEqual(before, self.store.public.read_bytes())

    def test_explore_deletion_persists_when_all_cards_are_removed(self):
        self.initialize()
        first = self.store.state()['explore'][0]
        for card in self.store.state()['explore']:
            self.store.mutate('explore', dict(action='delete', id=card['id'], expected=card['updatedAt']))
        self.assertEqual(self.store.state()['explore'], [])
        self.store.process_lock.close()
        self.store = Store(self.root)
        self.assertEqual(self.store.state()['explore'], [])
        with self.assertRaises(Problem):
            self.store.mutate('explore', dict(value=first, expected=first['updatedAt']))
        self.assertEqual(self.store.state()['news'], [])
        self.assertEqual(self.store.state()['updates'], [])

    def test_disk_failure_rolls_back_and_restart_recovers_journal(self):
        self.initialize()
        before = self.store.state(True)
        actual_write = atomic_json
        failed = False

        def fail_once(path, value):
            nonlocal failed
            if path == self.store.public and not failed:
                failed = True
                raise OSError('simulated full disk')
            actual_write(path, value)

        with patch('server.server.atomic_json', side_effect=fail_once):
            with self.assertRaises(Problem):
                self.store.mutate('profile', dict(expected=before['profileRevision'], value={'name': 'unsaved'}))
        self.assertEqual(self.store.state(True), before)
        recovered = copy.deepcopy(before)
        recovered['profile'] = {'name': 'recovered'}
        recovered['revision'] += 1
        atomic_json(self.store.journal, dict(site=recovered, drafts={'updates': []}))
        self.store.process_lock.close()
        self.store = Store(self.root)
        self.assertEqual(self.store.state()['profile']['name'], 'recovered')
        self.assertFalse(self.store.journal.exists())

    def test_gallery_photo_size_boundary(self):
        limit = 30 * 1024 * 1024
        png = base64.b64decode(PNG.split(',')[1])
        def attachment(size):
            data = base64.b64encode(png.ljust(size, b'\0')).decode('ascii')
            return dict(name='photo.png', data='data:image/png;base64,' + data)

        image = self.store.asset(attachment(limit), 'gallery')
        self.assertEqual(self.store.asset_path(image['path'], gallery=True).stat().st_size, limit)
        with self.assertRaisesRegex(Problem, '超限'):
            self.store.asset(attachment(limit + 1), 'gallery')

    def test_gallery_order_is_album_scoped_and_published(self):
        self.initialize()

        def save(action, expected, **value):
            return self.store.mutate('blog-gallery', dict(action=action, expected=expected, value=value))['blogGallery']

        save('create-album', 0, id='test', name='Test')
        for revision, key in enumerate('axbcdyef', 1):
            save('add-photo', revision, id=key, albumId='unfiled' if key in 'xy' else 'test',
                 width=1, height=1, image=dict(name=key + '.png', data=PNG))
        for invalid in [list('abcde'), list('abcdee'), list('abcdex'), ['a'] * 5 + [{}]]:
            with self.assertRaises(Problem):
                save('order-photos', 9, id='test', photoIds=invalid)
        order = list('fabcde')
        result = save('order-photos', 9, id='test', photoIds=order)
        self.assertEqual([p['id'] for p in result['photos']], list('fxabcyde'))
        with self.assertRaises(Problem):
            save('order-photos', 9, id='test', photoIds=list('abcdef'))
        save('order-photos', 10, id='unfiled', photoIds=['y', 'x'])
        save('visibility', 11, id='test', public=True)
        self.assertEqual([p['id'] for p in export_gallery(self.root)['photos']], order)

    def test_gallery_import_privacy_revision_and_export(self):
        self.initialize()

        def save(action, expected, **value):
            return self.store.mutate('blog-gallery', dict(action=action, expected=expected, value=value))['blogGallery']

        private = save('import-album', 0, id='private', name='Private album')
        self.assertFalse(private['albums'][0]['public'])
        photo = dict(id='legacy-photo', albumId='private', width=1, height=1,
                     image=dict(name='old.png', data=PNG))
        imported = save('import-photo', 1, **photo)
        self.assertEqual(save('import-photo', 2, **photo), imported)
        self.assertNotIn('blogGallery', self.store.state())
        image_url = imported['photos'][0]['image']['path']
        with self.assertRaises(Problem):
            self.store.asset_path(image_url)
        with zipfile.ZipFile(io.BytesIO(self.store.export())) as output:
            self.assertIn(image_url.replace('api/gallery-assets/', '.local/gallery-uploads/'), output.namelist())
        self.assertEqual(export_gallery(self.root), dict(albums=[], photos=[]))
        with self.assertRaises(Problem) as conflict:
            save('visibility', 1, id='private', public=True)
        self.assertEqual(conflict.exception.status, 409)
        save('visibility', 2, id='private', public=True)
        snapshot = export_gallery(self.root)
        self.assertEqual(snapshot['albums'], [dict(id='private', name='Private album')])
        image = self.root / 'public' / snapshot['photos'][0]['image']['path']
        self.assertEqual(image.read_bytes(), self.store.asset_path(image_url, gallery=True).read_bytes())
        thumbnail = self.root / 'public' / snapshot['photos'][0]['thumbnail']
        self.assertEqual(thumbnail.suffix, '.webp')
        self.assertEqual(thumbnail.read_bytes()[8:12], b'WEBP')
        save('delete-album', 3, id='private')
        self.assertEqual(save('import-album', 4, id='private', name='Private album')['albums'], [])
        self.assertEqual(self.store.state(True)['blogGallery']['photos'][0]['albumId'], 'unfiled')
        self.assertEqual(export_gallery(self.root), dict(albums=[], photos=[]))
        self.assertFalse(image.exists())
        self.assertFalse(thumbnail.exists())

    def test_http_rejects_cross_origin_remote_write_and_private_files(self):
        self.initialize()
        (self.root / 'public').mkdir()
        (self.root / 'public/index.html').write_text('<h1>Example</h1>')
        (self.root / 'public/assets/js').mkdir(parents=True)
        (self.root / 'public/assets/js/example.js').write_text('window.example = true;')
        (self.root / 'public/data').mkdir()
        atomic_json(self.root / 'public/data/site.example.json', {'profile': {}, 'news': []})
        (self.root / 'internal.js').write_text('not a public resource')
        image = self.store.asset(dict(name='photo.png', data=PNG), 'image')
        private_image = self.store.asset(dict(name='draft.png', data=PNG), 'image', private=True)
        gallery_image = self.store.asset(dict(name='gallery.png', data=PNG), 'gallery')
        (self.root / '.local/secret.txt').write_text('private')
        http = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
        http.store, http.token = self.store, 'test-token'
        worker = threading.Thread(target=http.serve_forever, daemon=True)
        worker.start()
        base = 'http://127.0.0.1:' + str(http.server_port)
        try:
            with urllib.request.urlopen(base + '/') as response:
                self.assertIn(b'<h1>Example</h1>', response.read())
                self.assertEqual(response.headers['Cache-Control'], 'no-store')
            self.assertIn(b'window.example', urllib.request.urlopen(base + '/assets/js/example.js').read())
            # Unreferenced uploads (including removed CC photos) must stay private.
            with self.assertRaises(urllib.error.HTTPError) as absent:
                urllib.request.urlopen(base + '/' + image['path'])
            self.assertEqual(absent.exception.code, 404)
            self.store.mutate('profile', dict(expected=self.store.state()['profileRevision'],
                                              value=dict(photo=dict(name='photo.png', data=PNG))))
            with urllib.request.urlopen(base + '/' + image['path']) as response:
                self.assertEqual(response.read(), self.store.asset_path(image['path']).read_bytes())
                self.assertEqual(response.headers['Cache-Control'], 'private, max-age=31536000, immutable')
            with urllib.request.urlopen(base + '/' + private_image['path']) as response:
                self.assertEqual(response.headers['Cache-Control'], 'no-store')
            self.assertEqual(json.load(urllib.request.urlopen(base + '/data/site.example.json')), {'profile': {}, 'news': []})
            with urllib.request.urlopen(base + '/api/state') as response:
                self.assertEqual(response.headers['Cache-Control'], 'no-store')
                value = json.load(response)
            self.assertTrue(value['canEdit'])
            self.assertEqual(value['token'], 'test-token')
            for route in ['/.local/secret.txt', '/%2elocal/secret.txt', '/tools/server.py', '/server/server.py', '/src/explore/main.jsx', '/internal.js', '/data/', '/assets/uploads/../../.local/secret.txt', '/.git/config']:
                with self.assertRaises(urllib.error.HTTPError) as error:
                    urllib.request.urlopen(base + route)
                self.assertEqual(error.exception.code, 404)
            payload = json.dumps(dict(value={'name': 'not saved'}, expected=value['profileRevision'])).encode()
            for extra in [dict(Origin='https://unrelated.example'), dict(Host='192.168.1.2:' + str(http.server_port))]:
                request = urllib.request.Request(base + '/api/profile', data=payload, headers={'Content-Type': 'application/json', 'X-Homepage-Token': http.token, **extra})
                with self.assertRaises(urllib.error.HTTPError) as error:
                    urllib.request.urlopen(request)
                self.assertEqual(error.exception.code, 403)
            remote = urllib.request.Request(base + '/api/state', headers={'Host': '192.168.1.2:' + str(http.server_port)})
            result = json.load(urllib.request.urlopen(remote))
            self.assertFalse(result['canEdit'])
            self.assertIsNone(result['token'])
            with urllib.request.urlopen(base + '/' + gallery_image['path']) as response:
                self.assertEqual(response.headers['Content-Type'], 'image/png')
            private_request = urllib.request.Request(base + '/' + gallery_image['path'],
                                                     headers={'Host': '192.168.1.2:' + str(http.server_port)})
            with self.assertRaises(urllib.error.HTTPError) as error:
                urllib.request.urlopen(private_request)
            self.assertEqual(error.exception.code, 403)
        finally:
            http.shutdown()
            http.server_close()
            worker.join()


if __name__ == '__main__':
    unittest.main()
