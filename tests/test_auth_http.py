import base64
import json
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import patch
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer

from server.auth import AuthStore
from server.server import Handler, Store


class AuthHTTPTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        root = Path(self.temp.name)
        (root / 'public').mkdir()
        (root / 'public/index.html').write_text('public home', encoding='utf-8')
        (root / 'public/account-settings.html').write_text('account settings', encoding='utf-8')
        for route in Handler.editor_pages:
            (root / 'public' / route.lstrip('/')).write_text('editor form', encoding='utf-8')
        self.store = Store(root)
        self.store.mutate('initialize', {'expectedRevision': 0})
        self.auth = AuthStore(root / '.local/accounts.sqlite3')
        self.viewer = self.auth.create_user('viewer_one', 'viewer-password1', 'viewer')
        self.editor = self.auth.create_user('editor_one', 'editor-password1', 'editor')
        self.http = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
        self.http.store = self.store
        self.http.auth = self.auth
        self.http.token = 'local-token'
        threading.Thread(target=self.http.serve_forever, daemon=True).start()
        self.base = f'http://127.0.0.1:{self.http.server_port}'

    def tearDown(self):
        self.http.shutdown()
        self.http.server_close()
        self.auth.close()
        self.store.process_lock.close()
        self.temp.cleanup()

    def post(self, path, payload, headers=None, opener=None):
        request = urllib.request.Request(
            self.base + path,
            data=json.dumps(payload).encode(),
            headers={'Content-Type': 'application/json', **(headers or {})},
        )
        return (opener or urllib.request).urlopen(request)

    def login(self, username, password, cookie=None):
        headers = {'Cookie': cookie} if cookie is not None else {}
        response = self.post('/api/auth/login', {'username': username, 'password': password}, headers)
        with response:
            return response.headers['Set-Cookie'].split(';', 1)[0], json.load(response)

    def get(self, path, cookie=None):
        headers = {'Cookie': cookie} if cookie is not None else {}
        return urllib.request.urlopen(urllib.request.Request(self.base + path, headers=headers))

    def test_storage_requires_admin_and_counts_files_once(self):
        route = '/api/auth/storage'
        viewer, _ = self.login('viewer_one', 'viewer-password1')
        admin, _ = self.login('editor_one', 'editor-password1')
        for cookie in (None, viewer):
            with self.assertRaises(urllib.error.HTTPError) as denied:
                self.get(route, cookie)
            self.assertEqual(denied.exception.code, 403)
        image = b'\xff\xd8\xffexample'
        photo = dict(name='sample.jpg', data='data:image/jpeg;base64,' + base64.b64encode(image).decode())
        change = dict(expected=self.store.state()['profileRevision'], value=dict(photo=photo))
        with self.post('/api/profile', change, {'Cookie': admin}) as response:
            state = json.load(response)
        self.assertNotIn('owner', state['profile']['photo'])
        url = state['profile']['photo']['path']
        site, drafts = self.store.read()
        drafts['updates'].append({'image': {'path': url}})
        draft = self.store.write_asset('draft.jpg', 'image/jpeg', b'abc', '.jpg', 'image', private=True)
        drafts['blogArticles'].append({'cover': draft})
        gallery = self.store.write_asset('sample.jpg', 'image/jpeg', image, '.jpg', 'gallery')
        site['blogGallery'] = {'albums': [], 'photos': [{'image': gallery}]}
        self.store.commit(site, drafts)
        unused = self.store.root / 'assets/uploads' / ('a' * 64 + '.bin')
        with unused.open('wb') as file:
            file.truncate(5 * 1024**2)
        with self.get(route, admin) as response:
            self.assertEqual(response.headers['Cache-Control'], 'no-store')
            data = json.load(response)
        self.assertFalse(data['online'])
        self.assertGreater(data['disk']['total'], 0)
        self.assertEqual(data['sections']['跨板块共用'], len(image))
        self.assertEqual(data['sections']['主页资料'], 0)
        self.assertEqual(data['sections']['未引用附件'], unused.stat().st_size)
        self.assertEqual(data['large'], data['unused'])
        self.assertEqual(len(data['large']), 1)
        self.assertEqual(data['sections']['博客文章'], 3)
        self.assertEqual(data['sections']['画廊'], len(image))
        self.assertEqual(data['unassigned'], unused.stat().st_size + 3 + len(image))
        self.assertEqual([user['bytes'] for user in data['users']], [0, len(image)])
        self.assertEqual(set(data['users'][0]), {'username', 'id', 'bytes', 'role'})
        self.assertNotIn(str(self.store.root), str(data))
        self.assertNotIn(url, str(data))
        with patch('server.storage_report.shutil.disk_usage', side_effect=OSError):
            with self.assertRaises(urllib.error.HTTPError) as unavailable:
                self.get(route, admin)
            self.assertEqual(unavailable.exception.code, 503)

    def test_social_planets_are_anonymous_and_bound_to_registration(self):
        def read(cookie=None):
            with self.get('/api/social/planets', cookie) as response:
                self.assertEqual(response.headers['Cache-Control'], 'no-store')
                return json.load(response)

        # Simulate an older database with accounts but no mappings.
        with self.auth.connection:
            self.auth.connection.execute('DROP TRIGGER assign_planet')
            self.auth.connection.execute('DROP TABLE planets')
        upgraded = AuthStore(self.auth.path)
        upgraded.close()
        public = read()
        self.assertEqual(set(public), {'planets', 'mine'})
        self.assertIsNone(public['mine'])
        self.assertEqual(len(set(public['planets'])), 2)
        for key in public['planets']:
            self.assertRegex(key, r'^[0-9a-f]{24}$')
        viewer, _ = self.login('viewer_one', 'viewer-password1')
        editor, _ = self.login('editor_one', 'editor-password1')
        self.assertEqual({read(viewer)['mine'], read(editor)['mine']}, set(public['planets']))
        self.assertEqual(read(viewer)['planets'], public['planets'])
        self.assertIsNone(read('homepage_session=expired')['mine'])
        with self.auth.connection:
            self.auth.connection.execute('UPDATE users SET enabled=0 WHERE id=?', (self.editor['id'],))
        self.assertEqual(read(editor), dict(planets=[read(viewer)['mine']], mine=None))
        payload = dict(username='temporary', password='example1')
        with self.post('/api/auth/register', payload):
            pass
        cookie, _ = self.login(**payload)
        planet = read(cookie)['mine']
        self.assertIn(planet, read()['planets'])
        self.auth.rename(cookie.split('=', 1)[1], 'renamed')
        self.assertEqual(read(cookie)['mine'], planet)
        with self.post('/api/auth/delete-account', dict(username='renamed', currentPassword='example1'),
                       {'Cookie': cookie}):
            pass
        self.assertNotIn(planet, read()['planets'])
        with self.post('/api/auth/register', payload):
            pass
        self.assertNotIn(planet, read()['planets'])

    def test_planet_registration_choices_and_privacy(self):
        route = '/api/auth/register-planet'
        photo = base64.b64encode(b'\x02\xfa\x70' * 128**2).decode()
        def register(name, **options):
            with self.post(route, dict(username=name, password='example1', **options)) as response:
                self.assertEqual(response.status, 201)
            cookie, _ = self.login(name, 'example1')
            with self.get('/api/social/planets', cookie) as response:
                return cookie, json.load(response)['mine']

        _, hidden = register('do-not-expose', avatar=photo)
        _, initial = register('晨风', showAvatar=True, planetCode='m001')
        _, fallback = register('Alpha', showAvatar=True)
        cookie, visible = register('photo-user', avatar=photo, showAvatar=True)
        with self.get('/api/social/planets') as response:
            sky = json.load(response)
        self.assertIsNone(sky['mine'])
        looks = sky['appearance']
        self.assertNotIn(hidden, looks)
        self.assertEqual(looks[initial], dict(code='M001', initial='晨', photo=False))
        self.assertEqual(looks[fallback]['initial'], 'A')
        self.assertTrue(looks[visible]['photo'])
        for name in ('do-not-expose', '晨风', 'photo-user', photo):
            self.assertNotIn(name, json.dumps(sky, ensure_ascii=False))
        path = '/api/social/avatar/'
        for key in (hidden, initial, fallback):
            with self.assertRaises(urllib.error.HTTPError) as missing:
                self.get(path + key)
            self.assertEqual(missing.exception.code, 404)
        with self.get(path + visible) as response:
            self.assertEqual(response.headers['Cache-Control'], 'no-store')
            self.assertEqual(response.headers['Content-Type'], 'image/png')
            self.assertTrue(response.read().startswith(b'\x89PNG'))
        with self.post('/api/auth/delete-account', dict(username='photo-user', currentPassword='example1'),
                       {'Cookie': cookie}):
            pass
        with self.assertRaises(urllib.error.HTTPError) as missing:
            self.get(path + visible)
        self.assertEqual(missing.exception.code, 404)

    def test_invalid_planet_registration_rolls_back_account(self):
        data = dict(username='try-again', password='example1')
        route = '/api/auth/register-planet'
        before = self.auth.social_planets(None)
        existing = before['planets'][0][:6]
        for invalid in [dict(planetCode=existing), dict(planetCode='x!'), dict(planetCode='x'*13),
                        dict(avatar='not-image'), dict(avatar='!'*65536),
                        dict(showAvatar='false')]:
            with self.assertRaises(urllib.error.HTTPError) as bad:
                self.post(route, {**data, **invalid})
            self.assertEqual(bad.exception.code, 400)
            self.assertEqual(before, self.auth.social_planets(None))
        with self.post(route, dict(data, planetCode='Ab12')):
            pass
        with self.assertRaises(urllib.error.HTTPError) as duplicate:
            self.post(route, dict(data, username='another', planetCode='aB12'))
        self.assertEqual(duplicate.exception.code, 400)
        with self.post(route, dict(data, username='another', planetCode='')):
            pass

    def test_planet_settings_private_edit_and_removal(self):
        route = '/api/auth/planet'
        viewer, _ = self.login('viewer_one', 'viewer-password1')
        editor, _ = self.login('editor_one', 'editor-password1')

        def read(cookie):
            with self.get(route, cookie) as response:
                self.assertEqual(response.headers['Cache-Control'], 'no-store')
                return json.load(response)

        def save(settings, cookie=viewer, **changes):
            with self.post(route, dict(settings, avatar=None) | changes, {'Cookie': cookie}) as response:
                return json.load(response)

        with self.assertRaises(urllib.error.HTTPError) as unauthorized:
            read(None)
        self.assertEqual(unauthorized.exception.code, 401)
        initial = read(viewer)
        other = read(editor)
        key = self.auth.social_planets(None)['planets'][0]
        photo = base64.b64encode(b'abc' * 128**2).decode()
        hidden = save(initial, code='000ab', avatar=photo)
        self.assertEqual(read(viewer), hidden)
        self.assertEqual(hidden['code'], '000AB')
        self.assertTrue(base64.b64decode(hidden['avatar']).startswith(b'\x89PNG'))
        self.assertIsNone(self.auth.public_avatar(key))
        for stale, owner, changed in [(initial, viewer, {}), (hidden, editor, {}),
                                      (hidden, viewer, dict(code=other['code'], avatar='', showAvatar=True)),
                                      (hidden, viewer, dict(avatar='invalid')), (hidden, viewer, dict(code='!'))]:
            with self.assertRaises(urllib.error.HTTPError):
                save(stale, owner, **changed)
            self.assertEqual(read(viewer), hidden)
            self.assertEqual(read(editor), other)
        visible = save(hidden, showAvatar=True)
        self.assertEqual(self.auth.public_avatar(key), base64.b64decode(hidden['avatar']))
        private = save(visible, showAvatar=False)
        self.assertEqual(private['avatar'], hidden['avatar'])
        self.assertIsNone(self.auth.public_avatar(key))
        removed = save(private, code='', avatar='', showAvatar=True)
        self.assertRegex(removed['code'], r'^[0-9A-F]{6}$')
        self.assertEqual(removed['avatar'], '')
        self.assertEqual(self.auth.social_planets(None)['appearance'][key]['initial'], 'v')
        with self.post('/api/auth/username', {'username': '海风'}, {'Cookie': viewer}):
            pass
        self.assertEqual(self.auth.social_planets(None)['appearance'][key]['initial'], '海')
        self.assertEqual(read(viewer)['code'], removed['code'])

    def test_social_planets_append_in_registration_order(self):
        # Reverse the public keys and tie the timestamps to exercise the id tie-break.
        with self.auth.connection:
            self.auth.connection.execute("UPDATE users SET created_at=1")
            self.auth.connection.execute("UPDATE planets SET public_key=printf('%024x', 20-user_id)")
        previous = self.auth.social_planets(None)['planets']
        self.assertEqual(previous, [f'{19:024x}', f'{18:024x}'])
        for index in range(11):
            self.auth.create_user(f'planet{index}', 'password1')
            keys = self.auth.social_planets(None)['planets']
            self.assertEqual(keys[:-1], previous)
            previous = keys

    def test_manage_accounts_requires_real_local_admin(self):
        viewer, _ = self.login('viewer_one', 'viewer-password1')
        editor, _ = self.login('editor_one', 'editor-password1')
        for headers in ({}, {'Cookie': viewer}, {'Cookie': editor, 'Host': 'site.example'},
                        {'Cookie': editor, 'Origin': 'https://other.example'}):
            for path in ('accounts', 'role'):
                url = self.base + '/api/auth/' + path
                payload = None if path == 'accounts' else json.dumps({
                    'actorId': self.editor['id'], 'id': self.viewer['id'], 'version': '', 'role': 'editor'
                }).encode()
                with self.assertRaises(urllib.error.HTTPError) as blocked:
                    urllib.request.urlopen(urllib.request.Request(
                        url, data=payload, headers={'Content-Type': 'application/json', **headers}))
                self.assertEqual(blocked.exception.code, 403)
                blocked.exception.close()
        for cookie, allowed in ((None, False), (viewer, False), (editor, True)):
            with self.get('/api/auth/me', cookie) as response:
                self.assertEqual(json.load(response)['canManageAccounts'], allowed)

    def test_change_role_and_refresh_access(self):
        viewer, _ = self.login('viewer_one', 'viewer-password1')
        editor, _ = self.login('editor_one', 'editor-password1')
        headers = {'Cookie': editor, 'Origin': self.base}
        with self.get('/api/auth/accounts', editor) as response:
            self.assertEqual(response.headers['Cache-Control'], 'no-store')
            data = json.load(response)
        self.assertEqual(data['actorId'], self.editor['id'])
        self.assertEqual(len(data['accounts']), 2)
        for row in data['accounts']:
            self.assertEqual(set(row), {'id', 'username', 'role', 'enabled', 'createdAt', 'version'})
        target = next(row for row in data['accounts'] if row['role'] == 'viewer')
        change = dict(actorId=data['actorId'], id=target['id'], version=target['version'], role='editor')
        for extra, status in [({'id': data['actorId'], 'role': 'viewer'}, 409), ({'role': 'other'}, 400),
                              ({'id': True}, 400), ({'enabled': False}, 400), ({'actorId': target['id']}, 409)]:
            with self.assertRaises(urllib.error.HTTPError) as blocked:
                self.post('/api/auth/role', {**change, **extra}, headers)
            self.assertEqual(blocked.exception.code, status)
            blocked.exception.close()
        with self.post('/api/auth/role', change, headers) as response:
            promoted = next(row for row in json.load(response)['accounts'] if row['id'] == target['id'])
            self.assertEqual(promoted['role'], 'editor')
        with self.get('/api/auth/me', viewer) as response:
            self.assertIsNone(json.load(response)['user'])
        promoted_cookie, _ = self.login('viewer_one', 'viewer-password1')
        with self.get('/api/auth/accounts', promoted_cookie) as response:
            self.assertEqual(json.load(response)['actorId'], target['id'])
        with self.post('/api/auth/role', dict(change, version=promoted['version'], role='viewer'), headers) as response:
            self.assertEqual(response.status, 200)
        with self.get('/api/state', promoted_cookie) as response:
            self.assertFalse(json.load(response)['canEdit'])
        with self.assertRaises(urllib.error.HTTPError) as stale:
            self.post('/api/auth/role', change, headers)
        self.assertEqual(stale.exception.code, 409)
        stale.exception.close()

    def test_old_list_cannot_promote_recreated_account(self):
        editor, _ = self.login('editor_one', 'editor-password1')
        self.auth.create_user('same', 'password1')
        cookie, _ = self.login('same', 'password1')
        with self.get('/api/auth/accounts', editor) as response:
            old = json.load(response)['accounts'][0]
        with self.post('/api/auth/delete-account', {'username': 'same', 'currentPassword': 'password1'}, {'Cookie': cookie}):
            pass
        new = self.auth.create_user('same', 'password1')
        self.assertEqual(old['id'], new['id'])
        with self.assertRaises(urllib.error.HTTPError) as stale:
            self.post('/api/auth/role', dict(actorId=self.editor['id'], id=old['id'], version=old['version'],
                                             role='editor'), {'Cookie': editor})
        self.assertEqual(stale.exception.code, 409)
        stale.exception.close()
        self.assertEqual(self.auth.authenticate('same', 'password1')['role'], 'viewer')

    def test_viewer_can_login_but_cannot_write(self):
        cookie, body = self.login('viewer_one', 'viewer-password1')
        self.assertEqual(body['user']['role'], 'viewer')
        request = urllib.request.Request(self.base + '/api/state', headers={'Cookie': cookie})
        state = json.load(urllib.request.urlopen(request))
        self.assertFalse(state['canEdit'])
        self.assertFalse(state['canEditGallery'])
        self.assertIsNone(state['token'])
        with self.get('/index.html', cookie) as response:
            self.assertEqual(response.read(), b'public home')
        for route in ('/settings.html', '/%73ettings.html'):
            with self.get(route, cookie) as response:
                self.assertEqual(response.geturl(), self.base + '/account-settings.html')
                self.assertEqual(response.read(), b'account settings')
        image = 'a' * 64 + '.png'
        for route in [*(Handler.editor_pages - {'/settings.html'}), '/api/export',
                      '/api/draft-assets/' + image, '/api/gallery-assets/' + image]:
            with self.subTest(route=route):
                request = urllib.request.Request(
                    self.base + route, headers={'Cookie': cookie, 'X-Homepage-Token': self.http.token})
                with self.assertRaises(urllib.error.HTTPError) as blocked:
                    urllib.request.urlopen(request)
                self.assertEqual(blocked.exception.code, 403)
        with self.assertRaises(urllib.error.HTTPError) as error:
            self.post('/api/profile', {'value': {'name': 'blocked'}, 'expected': state['profileRevision']}, {'Cookie': cookie})
        self.assertEqual(error.exception.code, 403)

    @patch('server.course_cover.generate', return_value='mock preview')
    def test_course_management_requires_local_editor_login(self, generate):
        viewer, _ = self.login('viewer_one', 'viewer-password1')
        editor, _ = self.login('editor_one', 'editor-password1')
        for headers in ({'X-Homepage-Token': self.http.token}, {'Cookie': viewer},
                        {'Cookie': editor, 'Host': 'site.example'}):
            for endpoint in ('/api/course-notes', '/api/course-cover'):
                with self.assertRaises(urllib.error.HTTPError) as blocked:
                    self.post(endpoint, {'prompt': 'waves'}, headers)
                self.assertEqual(blocked.exception.code, 403)
                blocked.exception.close()
        generate.assert_not_called()
        for cookie, allowed in [(None, False), (viewer, False), (editor, True)]:
            with self.get('/api/state', cookie) as response:
                state = json.load(response)
                self.assertEqual(state['canEditCourses'], allowed)
                self.assertEqual(state['canEditCourseArt'], allowed)
                self.assertEqual(state['canDeleteCourses'], allowed)
                self.assertEqual(state['canEditCourseDetails'], allowed)
                self.assertEqual(state['canEditCourseFiles'], allowed)
        with self.post('/api/course-cover', {'prompt': 'waves'}, {'Cookie': editor}) as response:
            self.assertEqual(json.load(response)['image'], 'mock preview')
        generate.assert_called_once_with('waves')
        self.assertNotIn('courseNotes', self.store.state())
        course = dict(termId='fall-2025', id='sample-wave', title='分析', english='Analysis',
                      color='pine', figure='wave', variant=2, overview='课程介绍', materials='课件\n习题')
        with self.post('/api/course-notes', {'value': course, 'expected': 0}, {'Cookie': editor}) as response:
            self.assertEqual(json.load(response)['courseNotes']['revision'], 1)
        change = {'value': {**course, 'overview': '无权修改'}, 'expected': 1}
        for headers in ({'X-Homepage-Token': self.http.token}, {'Cookie': viewer}):
            with self.assertRaises(urllib.error.HTTPError) as blocked:
                self.post('/api/course-notes', change, headers)
            self.assertEqual(blocked.exception.code, 403)
            blocked.exception.close()
        for cookie in (None, viewer):
            with self.get('/data/site.json', cookie) as response:
                saved = json.load(response)['courseNotes']['courses'][0]
                self.assertEqual(saved, {**course, 'image': None})

    def test_course_files_require_signed_in_local_editor(self):
        viewer, _ = self.login('viewer_one', 'viewer-password1')
        editor, _ = self.login('editor_one', 'editor-password1')
        for action in ('add-file', 'remove-file'):
            payload = dict(expected=0, value=dict(action=action, id='sample-wave', termId='fall-2025'))
            for headers in ({'X-Homepage-Token': self.http.token}, {'Cookie': viewer},
                            {'Cookie': editor, 'Host': 'site.example'}):
                with self.assertRaises(urllib.error.HTTPError) as blocked:
                    self.post('/api/course-notes', payload, headers)
                self.assertEqual(blocked.exception.code, 403)
                blocked.exception.close()
        self.assertNotIn('courseNotes', self.store.state())

    def test_course_delete_requires_signed_in_local_editor(self):
        viewer, _ = self.login('viewer_one', 'viewer-password1')
        editor, _ = self.login('editor_one', 'editor-password1')
        payload = dict(expected=0, value=dict(action='delete', id='sample-wave', termId='fall-2025'))
        for headers in ({'X-Homepage-Token': self.http.token}, {'Cookie': viewer},
                        {'Cookie': editor, 'Host': 'site.example'}):
            with self.assertRaises(urllib.error.HTTPError) as blocked:
                self.post('/api/course-notes', payload, headers)
            self.assertEqual(blocked.exception.code, 403)
            blocked.exception.close()
        with self.post('/api/course-notes', payload, {'Cookie': editor}) as response:
            self.assertEqual(json.load(response)['courseNotes']['deletedSamples'], ['sample-wave'])

    def test_editor_can_write_with_session(self):
        cookie, _ = self.login('editor_one', 'editor-password1')
        request = urllib.request.Request(self.base + '/api/state', headers={'Cookie': cookie})
        state = json.load(urllib.request.urlopen(request))
        self.assertTrue(state['canEdit'])
        with self.get('/settings.html', cookie) as response:
            self.assertEqual(response.read(), b'editor form')
        try:
            with self.post('/api/profile', {'value': {'name': 'saved'}, 'expected': state['profileRevision']}, {'Cookie': cookie}) as response:
                self.assertEqual(json.load(response)['profile']['name'], 'saved')
        except urllib.error.HTTPError as error:
            self.fail(error.read().decode())

    def test_revoked_session_does_not_inherit_local_editing(self):
        cookie, _ = self.login('viewer_one', 'viewer-password1')
        with self.post('/api/auth/logout', {}, {'Cookie': cookie}) as response:
            logged_out = response.headers['Set-Cookie'].split(';', 1)[0]
        for token in (cookie, logged_out, 'homepage_session='):
            with self.get('/api/state', token) as response:
                state = json.load(response)
            self.assertIsNone(state['user'])
            self.assertFalse(state['canEdit'])
            self.assertIsNone(state['token'])
        with self.get('/api/state') as response:
            self.assertTrue(json.load(response)['canEdit'])

    def test_viewer_rename_preserves_role_and_session(self):
        cookie, _ = self.login('viewer_one', 'viewer-password1')
        new_name = '瓜 🍉! ' + '名字' * 40
        for payload in ({'username': 'editor_one'}, {'username': '   '},
                        {'username': new_name, 'role': 'editor'}, {'username': new_name, 'id': self.editor['id']}):
            with self.assertRaises(urllib.error.HTTPError) as error:
                self.post('/api/auth/username', payload, {'Cookie': cookie})
            self.assertEqual(error.exception.code, 400)
        with self.post('/api/auth/username', {'username': new_name}, {'Cookie': cookie}) as response:
            self.assertEqual(json.load(response), {'username': new_name})
        with self.get('/api/auth/me', cookie) as response:
            self.assertEqual(json.load(response)['user'], {**self.viewer, 'username': new_name})
        with self.assertRaises(urllib.error.HTTPError) as error:
            self.login('viewer_one', 'viewer-password1')
        self.assertEqual(error.exception.code, 401)
        self.login(new_name, 'viewer-password1')

    def test_register_accepts_short_name_and_eight_character_password(self):
        for password in ('abc1234', 'abcdefgh', '12345678', '!!!!!!!!'):
            with self.assertRaises(urllib.error.HTTPError) as error:
                self.post('/api/auth/register', {'username': '瓜', 'password': password})
            self.assertEqual(error.exception.code, 400)
        with self.post('/api/auth/register', {'username': '瓜', 'password': 'abc12345', 'role': 'editor'}) as response:
            self.assertEqual(response.status, 201)
            self.assertEqual(json.load(response)['user']['role'], 'viewer')
        self.login('瓜', 'abc12345')
        long_password = 'a' * 1024 + '1'
        with self.post('/api/auth/register', {'username': '🍉!', 'password': long_password}) as response:
            self.assertEqual(response.status, 201)
        self.login('🍉!', long_password)

    def test_password_change_rotates_sessions(self):
        cookie, _ = self.login('viewer_one', 'viewer-password1')
        other, _ = self.login('viewer_one', 'viewer-password1')
        payload = {'currentPassword': 'wrong-password', 'password': 'abc12345', 'confirmPassword': 'abc12345'}
        for changes in ({}, {'currentPassword': 'viewer-password1', 'confirmPassword': 'different-password'},
                        {'currentPassword': 'viewer-password1', 'password': 'abcdefgh', 'confirmPassword': 'abcdefgh'}):
            with self.assertRaises(urllib.error.HTTPError) as error:
                self.post('/api/auth/password', {**payload, **changes}, {'Cookie': cookie})
            self.assertEqual(error.exception.code, 400)
        payload['currentPassword'] = 'viewer-password1'
        with self.post('/api/auth/password', payload, {'Cookie': cookie}) as response:
            new_cookie = response.headers['Set-Cookie'].split(';', 1)[0]
        for expired in (cookie, other):
            with self.get('/api/auth/me', expired) as response:
                self.assertIsNone(json.load(response)['user'])
        with self.get('/api/auth/me', new_cookie) as response:
            self.assertEqual(json.load(response)['user'], self.viewer)
        with self.assertRaises(urllib.error.HTTPError) as error:
            self.login('viewer_one', 'viewer-password1')
        self.assertEqual(error.exception.code, 401)
        self.login('viewer_one', 'abc12345')

    def test_switch_revokes_old_session_after_success(self):
        cookie, _ = self.login('viewer_one', 'viewer-password1')
        with self.assertRaises(urllib.error.HTTPError) as error:
            self.login('editor_one', 'wrong-password', cookie)
        self.assertEqual(error.exception.code, 401)
        with self.get('/api/auth/me', cookie) as response:
            self.assertEqual(json.load(response)['user'], self.viewer)
        editor_cookie, _ = self.login('editor_one', 'editor-password1', cookie)
        with self.get('/api/auth/me', cookie) as response:
            self.assertIsNone(json.load(response)['user'])
        with self.get('/api/auth/me', editor_cookie) as response:
            self.assertEqual(json.load(response)['user'], self.editor)

    def test_account_update_requires_session_and_same_origin(self):
        cookie, _ = self.login('viewer_one', 'viewer-password1')
        for headers, status in [({}, 401), ({'Cookie': cookie, 'Origin': 'https://elsewhere.example'}, 403)]:
            with self.assertRaises(urllib.error.HTTPError) as error:
                self.post('/api/auth/username', {'username': 'blocked'}, headers)
            self.assertEqual(error.exception.code, status)

    def test_delete_account_requires_matching_session_and_password(self):
        route = '/api/auth/delete-account'
        cookie, _ = self.login('viewer_one', 'viewer-password1')
        other_viewer_session, _ = self.login('viewer_one', 'viewer-password1')
        editor_session, _ = self.login('editor_one', 'editor-password1')
        payload = {'username': 'viewer_one', 'currentPassword': 'viewer-password1'}
        for data, headers, status in (
            (payload, {}, 401),
            (payload, {'Cookie': cookie, 'Origin': 'https://elsewhere.example'}, 403),
            ({**payload, 'currentPassword': 'wrong'}, {'Cookie': cookie}, 400),
            ({**payload, 'username': 'editor_one'}, {'Cookie': cookie}, 400),
            ({**payload, 'currentPassword': 'editor-password1'}, {'Cookie': editor_session}, 400),
        ):
            with self.subTest(status=status, username=data['username']):
                with self.assertRaises(urllib.error.HTTPError) as error:
                    self.post(route, data, headers)
                self.assertEqual(error.exception.code, status)
        with self.get('/api/auth/me', cookie) as response:
            self.assertEqual(json.load(response)['user'], self.viewer)
        before = self.store.public.read_bytes()
        with self.post(route, payload, {'Cookie': cookie}) as response:
            self.assertEqual(json.load(response), {'ok': True})
            signed_out = response.headers['Set-Cookie'].split(';', 1)[0]
        self.assertEqual(self.store.public.read_bytes(), before)
        with self.assertRaises(urllib.error.HTTPError) as error:
            self.login('viewer_one', 'viewer-password1')
        self.assertEqual(error.exception.code, 401)
        self.auth.create_user('viewer_one', 'replacement-password1', 'editor')
        for invalidated in (cookie, other_viewer_session, signed_out):
            with self.get('/api/state', invalidated) as response:
                state = json.load(response)
                self.assertIsNone(state['user'])
                self.assertFalse(state['canEdit'])
        with self.get('/api/auth/me', editor_session) as response:
            self.assertEqual(json.load(response)['user'], self.editor)


if __name__ == '__main__':
    unittest.main()
