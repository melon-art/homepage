from contextlib import closing
from http.client import HTTPConnection
import json
from pathlib import Path
import tempfile
import threading
import unittest

from server.production import create_server


class PublishedSiteTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name)
        (root / 'public/data').mkdir(parents=True)
        (root / 'public/data/site.published.json').write_text('{"revision":7,"canEdit":true}')
        (root / 'public/settings.html').write_text('private')
        (root / 'data').mkdir()
        (root / 'data/site.json').write_text('{"revision":8}')
        self.http = create_server(root / 'state/accounts.sqlite3', root, 0)
        threading.Thread(target=self.http.serve_forever, daemon=True).start()
        self.addCleanup(self.http.auth.close)
        self.addCleanup(self.http.server_close)
        self.addCleanup(self.http.shutdown)

    def request(self, path, data=None, cookie='', **extra):
        headers = {'Origin': 'https://melatius.love', 'Host': 'melatius.love',
                   'X-Forwarded-Proto': 'https', 'Content-Type': 'application/json',
                   'Cookie': cookie, **extra}
        with closing(HTTPConnection('127.0.0.1', self.http.server_port, timeout=5)) as client:
            client.request('POST' if data is not None else 'GET', path,
                           None if data is None else json.dumps(data), headers)
            response = client.getresponse()
            return response.status, response.headers, response.read()

    def test_published_admin_manages_accounts_only(self):
        auth = self.http.auth
        auth.create_user('admin', 'password1', 'editor')
        auth.create_user('reader', 'password1')
        def login(username):
            return self.request('/api/auth/login', {'username': username, 'password': 'password1'})[1]['Set-Cookie'].split(';')[0]
        admin, viewer = login('admin'), login('reader')
        for cookie, target in [('', '/login.html'), (viewer, '/account-settings.html'),
                               (admin, '/account-settings.html')]:
            status, headers, _ = self.request('/settings.html?v=20261222-1', cookie=cookie)
            self.assertEqual(status, 302)
            self.assertEqual(headers['Location'], target + '?v=20261222-1')
            self.assertEqual(headers['Cache-Control'], 'no-store')
        self.assertEqual(self.request('/settings.html?v=x&manage=1')[1]['Location'], '/login.html')
        for cookie in ('', viewer):
            self.assertEqual(self.request('/api/auth/accounts', cookie=cookie)[0], 403)
        self.assertEqual(self.request('/api/auth/accounts', cookie=admin, Host='localhost')[0], 403)
        self.assertTrue(json.loads(self.request('/api/auth/me', cookie=admin)[2])['canManageAccounts'])
        data = json.loads(self.request('/api/auth/accounts', cookie=admin)[2])
        row = next(row for row in data['accounts'] if row['username'] == 'reader')
        change = dict(actorId=data['actorId'], id=row['id'], role='editor', version=row['version'])
        self.assertEqual(self.request('/api/auth/role', change, admin, Origin='')[0], 403)
        self.assertEqual(self.request('/api/auth/role', change, viewer)[0], 403)
        self.assertEqual(self.request('/api/auth/role', change, admin)[0], 200)
        promoted = login('reader')
        self.assertEqual(self.request('/api/auth/accounts', cookie=promoted)[0], 200)
        self.assertFalse(json.loads(self.request('/api/state', cookie=promoted)[2])['canEdit'])
        self.assertEqual(self.request('/api/profile', {}, promoted)[0], 403)

    def test_only_snapshot_and_account_operations(self):
        state = json.loads(self.request('/api/state', Host='localhost')[2])
        self.assertEqual(state['revision'], 7)
        self.assertIsNone(state['user'])
        self.assertFalse(state['canEdit'])
        self.assertEqual(self.request('/settings.html')[1]['Location'], '/login.html')
        data = {'username': 'example', 'password': 'example123'}
        self.assertEqual(self.request('/api/auth/register', data, Origin='')[0], 403)
        self.assertEqual(self.request('/api/auth/register', data)[0], 201)
        status, headers, _ = self.request('/api/auth/login', data)
        self.assertEqual(status, 200)
        for flag in ('Secure', 'HttpOnly', 'SameSite=Lax'):
            self.assertIn(flag, headers['Set-Cookie'])
        cookie = headers['Set-Cookie'].split(';')[0]
        state = json.loads(self.request('/api/state', cookie=cookie)[2])
        self.assertEqual(state['user']['role'], 'viewer')
        self.assertFalse(state['canEditCourses'])
        self.assertIsNone(state['token'])
        self.assertEqual(self.request('/settings.html', cookie=cookie)[1]['Location'],
                         '/account-settings.html')
        self.assertEqual(self.request('/api/profile', {}, cookie)[0], 403)
        self.assertEqual(self.request('/api/export', cookie=cookie)[0], 404)
        self.assertEqual(self.request('/api/auth/logout', {}, cookie)[0], 200)
        self.assertIsNone(json.loads(self.request('/api/auth/me', cookie=cookie)[2])['user'])
