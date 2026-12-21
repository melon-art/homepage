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
