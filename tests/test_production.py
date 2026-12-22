import base64
from contextlib import closing
from http.client import HTTPConnection
from io import BytesIO
import json
from pathlib import Path
import tempfile
import threading
import unittest

from server.production import create_server
from server.online_store import OnlineStore
from server.deploy_ecs import live_config, proxy_config
from server import course_files


class PublishedSiteTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name)
        (root / 'public/data').mkdir(parents=True)
        self.root = root
        (root / 'public/data/site.published.json').write_text(json.dumps(dict(
            schemaVersion=1, initialized=True, revision=7, profileRevision=2, profile={}, news=[],
            updates=[], blogArticles=[], explore=[])))
        (root / 'public/data/gallery.published.json').write_text('{"albums":[],"photos":[]}')
        (root / 'public/settings.html').write_text('private')
        (root / 'data').mkdir()
        (root / 'data/site.json').write_text('{"revision":8}')
        self.http = create_server(root / 'state/accounts.sqlite3', root, 0)
        threading.Thread(target=self.http.serve_forever, daemon=True).start()
        self.addCleanup(self.http.auth.close)
        self.addCleanup(self.http.store.process_lock.close)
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

    def test_cc_answer_required_for_content_and_photos(self):
        from server.auth import AuthStore
        from unittest.mock import patch
        from PIL import Image
        import time
        access = '/api/cc/access'
        self.assertIn('location = '+access, proxy_config())
        self.assertEqual(self.request(access, dict(answer='test'))[0], 503)
        config = dict(verifier=AuthStore._password('test'), key='ab'*32)
        (self.http.store.private.parent / 'cc-answer.json').write_text(json.dumps(config))
        self.assertEqual(self.request(access, dict(answer='test'), Origin='')[0], 403)
        self.assertEqual(self.request(access, dict(answer=' '))[0], 400)
        status, headers, _ = self.request(access, dict(answer='wrong'))
        self.assertEqual(status, 403)
        self.assertIsNone(headers.get('Set-Cookie'))
        status, headers, _ = self.request(access, dict(answer=' test '))
        self.assertEqual(status, 204)
        for attribute in ('Secure', 'HttpOnly', 'SameSite=Strict'):
            self.assertIn(attribute, headers['Set-Cookie'])
        passed = headers['Set-Cookie'].split(';')[0]
        site, drafts = self.http.store.read()
        site['explore'] = [dict(id='concepts')]
        self.http.store.commit(site, drafts)
        buffer = BytesIO()
        Image.new('RGB', (32, 16), 'blue').save(buffer, format='JPEG')
        upload = dict(name='photo.jpg', data='data:image/jpeg;base64,'+base64.b64encode(buffer.getvalue()).decode())
        payload = dict(expected=0, value=dict(notes=[dict(text='test')], photos=[dict(image=upload)]))
        admin = self.admin()
        for cookie in ('', passed, admin):
            self.assertEqual(self.request('/api/cc', payload, cookie)[0], 403)
        status, _, data = self.request('/api/cc', payload, admin+'; '+passed)
        self.assertEqual(status, 200)
        saved = json.loads(data)['cc']
        for route in ('/api/state', '/data/site.json', '/data/site.published.json'):
            for cookie in ('', admin, passed):
                self.assertNotIn('cc', json.loads(self.request(route, cookie=cookie)[2]))
        self.assertEqual(self.request('/api/cc')[0], 403)
        self.assertEqual(json.loads(self.request('/api/cc', cookie=passed)[2])['cc'], saved)
        for kind in ('image', 'preview'):
            path = saved['photos'][0][kind]['path']
            for url in (path, path.replace('uploads', 'published')):
                self.assertEqual(self.request('/'+url)[0], 404)
            route = '/api/cc/assets/'+Path(path).name
            self.assertEqual(self.request(route)[0], 403)
            status, headers, data = self.request(route, cookie=passed)
            self.assertEqual(status, 200)
            self.assertIn('no-store', headers['Cache-Control'])
            self.assertEqual(data, self.http.store.asset_path(path).read_bytes())
        with patch('time.time', return_value=time.time()+31*86400):
            self.assertEqual(self.request('/api/cc', cookie=passed)[0], 403)
            self.assertEqual(self.request(route, cookie=passed)[0], 403)

    def test_blog_comments_proxy_requires_https_same_origin_session(self):
        site, drafts = self.http.store.read()
        site['blogArticles'] = [dict(id='article', status='published')]
        self.http.store.commit(site, drafts)
        route = '/api/blog/comments?articleId=article'
        cookie = self.admin()
        planet = json.loads(self.request(route, cookie=cookie)[2])['me']
        payload = dict(planet=planet, body='public blog comment')
        self.assertEqual(self.request(route, payload)[0], 401)
        self.assertEqual(self.request(route, payload, cookie, Origin='')[0], 403)
        self.assertEqual(self.request(route, payload, cookie, **{'X-Forwarded-Proto': 'http'})[0], 403)
        self.assertEqual(self.request(route, payload, cookie)[0], 201)
        status, headers, body = self.request(route)
        self.assertEqual((status, headers['Cache-Control']), (200, 'no-store'))
        self.assertEqual(json.loads(body)['entries'][0]['body'], payload['body'])

    def test_public_messages_require_login_to_write(self):
        route = '/api/social/messages'
        cookie = self.admin()
        planet = json.loads(self.request(route, cookie=cookie)[2])['me']['planet']
        payload = dict(planet=planet, body='hello')
        self.assertEqual(self.request(route, payload)[0], 401)
        self.assertEqual(self.request(route, payload, cookie, Origin='')[0], 403)
        self.assertEqual(self.request(route, payload, cookie)[0], 201)
        message = json.loads(self.request(route)[2])['messages'][0]
        self.assertEqual(message['body'], 'hello')
        for change, status in [(dict(liked=True), 200), (dict(body='comment'), 201)]:
            data = dict(planet=planet, messageId=message['id'], **change)
            self.assertEqual(self.request(route, data)[0], 401)
            self.assertEqual(self.request(route, data, cookie)[0], status)
        public = json.loads(self.request(route)[2])['messages'][0]
        self.assertEqual((public['likes'], public['liked'], public['comments']), (1, False, 1))
        comments = json.loads(self.request(route + '?messageId=' + str(message['id']))[2])
        self.assertEqual(comments['messages'][0]['body'], 'comment')

    def test_published_social_planets(self):
        route = '/api/social/planets'
        self.assertEqual(json.loads(self.request(route)[2]), dict(planets=[], mine=None))
        admin = self.admin()
        status, headers, body = self.request(route, cookie=admin)
        self.assertEqual(status, 200)
        self.assertEqual(headers['Cache-Control'], 'no-store')
        key = json.loads(body)['mine']
        self.assertRegex(key, r'^[0-9a-f]{24}$')
        self.assertEqual(json.loads(self.request(route)[2]), dict(planets=[key], mine=None))
        self.assertIsNone(json.loads(self.request(route, cookie=admin, **{'X-Forwarded-Proto': 'http'})[2])['mine'])
        self.assertEqual(self.request(route, cookie=admin, Origin='https://other.example')[0], 403)

    def test_published_registration_can_opt_in_to_avatar(self):
        photo = base64.b64encode(b'\x02\xfa\x70' * 128**2).decode()
        options = dict(username='sample', password='example1', planetCode='planet01',
                       avatar=photo, showAvatar=True)
        self.assertEqual(self.request('/api/auth/register-planet', options)[0], 201)
        sky = json.loads(self.request('/api/social/planets')[2])
        key = sky['planets'][0]
        self.assertEqual(sky['appearance'][key]['code'], 'PLANET01')
        status, headers, _ = self.request('/api/social/avatar/' + key)
        self.assertEqual(status, 200)
        self.assertEqual(headers['Content-Type'], 'image/png')

        route = '/api/auth/planet'
        self.assertEqual(self.request(route)[0], 401)
        cookie = self.request('/api/auth/login', dict(username='sample', password='example1'))[1]['Set-Cookie'].split(';')[0]
        self.assertEqual(self.request(route, cookie=cookie, Host='localhost')[0], 403)
        current = json.loads(self.request(route, cookie=cookie)[2])
        change = dict(current, avatar=None, showAvatar=False)
        self.assertEqual(self.request(route, change, cookie, Origin='')[0], 403)
        self.assertEqual(self.request(route, change, cookie)[0], 200)
        self.assertEqual(self.request('/api/social/avatar/' + key)[0], 404)
        self.assertEqual(json.loads(self.request(route, cookie=cookie)[2])['avatar'], current['avatar'])

    def test_published_admin_manages_accounts_and_content(self):
        auth = self.http.auth
        auth.create_user('admin', 'password1', 'editor')
        auth.create_user('reader', 'password1')
        def login(username):
            return self.request('/api/auth/login', {'username': username, 'password': 'password1'})[1]['Set-Cookie'].split(';')[0]
        admin, viewer = login('admin'), login('reader')
        for cookie, target in [('', '/login.html'), (viewer, '/account-settings.html')]:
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
        self.assertTrue(json.loads(self.request('/api/state', cookie=promoted)[2])['canEdit'])
        self.assertEqual(self.request('/settings.html', cookie=promoted)[2], b'private')
        self.assertEqual(self.request('/api/profile', {}, promoted)[0], 409)
        row = next(r for r in json.loads(self.request('/api/auth/accounts', cookie=admin)[2])['accounts']
                   if r['username'] == 'reader')
        self.assertEqual(self.request('/api/auth/role', dict(change, role='viewer', version=row['version']), admin)[0], 200)
        self.assertEqual(self.request('/api/profile', {}, promoted)[0], 403)

    def admin(self):
        self.http.auth.create_user('admin', 'password1', 'editor')
        return self.request('/api/auth/login', {'username': 'admin', 'password': 'password1'})[1]['Set-Cookie'].split(';')[0]

    def test_online_storage_restricted_to_management_origin(self):
        admin = self.admin()
        path = '/api/auth/storage'
        for headers in [dict(cookie=''), dict(cookie=admin, Origin='https://other.example'),
                        dict(cookie=admin, Host='localhost'), {'cookie': admin, 'X-Forwarded-Proto': 'http'}]:
            self.assertEqual(self.request(path, **headers)[0], 403)
        status, headers, body = self.request(path, cookie=admin)
        self.assertEqual(status, 200)
        self.assertEqual(headers['Cache-Control'], 'no-store')
        data = json.loads(body)
        self.assertTrue(data['online'])
        self.assertGreater(data['sections']['内容备份'], 0)
        self.assertEqual(data['users'][0]['username'], 'admin')
        self.assertEqual(self.request(path, {}, admin)[0], 403)

    def test_protected_cv_online_and_admin_override(self):
        admin = self.admin()
        self.http.auth.create_user('second', 'password2', 'editor')
        other = self.request('/api/auth/login', dict(username='second', password='password2'))[1]['Set-Cookie'].split(';')[0]
        pdf = b'%PDF-1.5 example'
        cv = dict(name='protected.pdf', data='data:application/pdf;base64,' + base64.b64encode(pdf).decode())
        self.assertEqual(self.request('/api/profile', dict(expected=2, value=dict(cv=cv)), admin)[0], 200)
        raw = self.http.store.state()['profile']['cv']['path']
        for path in ['/data/site.json', '/data/site.published.json', '/api/state']:
            self.assertNotIn(raw.encode(), self.request(path)[2])
        for path in [raw, raw.replace('uploads/', 'published/')]:
            self.assertEqual(self.request('/' + path, Range='bytes=0-2')[0], 404)
        self.assertEqual(self.request('/api/cv')[0], 403)
        self.assertEqual(self.request('/api/cv', cookie=other)[2], pdf)
        users = json.loads(self.request('/api/auth/accounts', cookie=admin)[2])
        target = next(r for r in users['accounts'] if r['username'] == 'second')
        change = dict(actorId=users['actorId'], id=target['id'], version=target['version'], cvDownload='deny')
        route = '/api/auth/permissions'
        self.assertEqual(self.request(route, change, admin, Origin='')[0], 403)
        self.assertEqual(self.request(route, change, admin)[0], 200)
        self.assertEqual(self.request('/api/cv', cookie=other)[0], 403)
        self.assertEqual(self.request('/api/cv', cookie=admin)[2], pdf)

    def test_live_profile_persists_without_touching_checkout(self):
        admin = self.admin()
        change = dict(expected=2, value=dict(name='Online'))
        for headers in [dict(Origin=''), dict(Host='localhost'), {'X-Forwarded-Proto': 'http'}]:
            self.assertEqual(self.request('/api/profile', change, admin, **headers)[0], 403)
        self.assertEqual(self.request('/api/profile', change)[0], 403)
        self.assertEqual(self.request('/api/profile', change, admin)[0], 200)
        self.assertEqual(self.request('/api/profile', change, admin)[0], 409)
        for path in ('/data/site.json', '/api/state', '/data/site.published.json'):
            state = json.loads(self.request(path)[2])
            self.assertEqual(state['profile']['name'], 'Online')
            self.assertFalse(state['canEdit'])
        self.assertEqual(self.request('/api/export', cookie=admin)[0], 404)
        for action in ('migrate', 'initialize', 'course-cover'):
            self.assertEqual(self.request('/api/' + action, {}, admin)[0], 403)
        self.assertEqual((self.root / 'data/site.json').read_text(), '{"revision":8}')
        self.assertTrue(list(self.http.store.root.glob('.local/backups/save-*/site.json')))
        self.http.store.process_lock.close()
        (self.root / 'public/data/site.published.json').write_text('{}')
        store = OnlineStore(self.http.store.root, self.root / 'public')
        self.addCleanup(store.process_lock.close)
        self.assertEqual(store.state()['profile']['name'], 'Online')

    def test_drafts_and_gallery_remain_private(self):
        admin = self.admin()
        image = dict(name='img.webp', data='data:image/webp;base64,' + base64.b64encode(b'RIFF0000WEBPphoto').decode())
        article = dict(title='note', status='published', publishedAt='2026-12-22', body='text', cover=image)
        state = json.loads(self.request('/api/blog-articles', dict(value=article), admin)[2])
        item = state['blogArticles'][0]
        cover = '/' + item['cover']['path']
        self.assertEqual(self.request(cover)[0], 200)
        article.update(status='draft', id=item['id'])
        draft = json.loads(self.request('/api/blog-articles', dict(value=article, expected=item['updatedAt']), admin)[2])
        private = '/' + draft['blogArticles'][0]['cover']['path']
        self.assertEqual(self.request(cover)[0], 404)
        self.assertEqual(self.request(private)[0], 403)
        self.assertEqual(self.request(private, cookie=admin)[0], 200)
        self.assertFalse(json.loads(self.request('/api/state')[2])['blogArticles'])
        def gallery(action, revision, **value):
            result = self.request('/api/blog-gallery', dict(action=action, expected=revision, value=value), admin)
            self.assertEqual(result[0], 200)
            return json.loads(result[2])['blogGallery']
        gallery('create-album', 0, id='album', name='album')
        from PIL import Image

        original = BytesIO()
        Image.new('RGB', (1600, 1000), '#40564a').save(original, 'PNG')
        gallery_image = dict(name='gallery.png', data='data:image/png;base64,' +
                             base64.b64encode(original.getvalue()).decode())
        photo = gallery('add-photo', 1, id='photo', albumId='album', image=gallery_image,
                        width=1600, height=1000)['photos'][0]
        api = '/' + photo['image']['path']
        private_preview = api.replace('/gallery-assets/', '/gallery-assets/previews/')
        public = api.replace('api/gallery-assets', 'assets/gallery-published')
        public_preview = public.replace('/gallery-published/', '/gallery-published/previews/')
        self.assertEqual(self.request(api)[0], 403)
        self.assertEqual(self.request(private_preview)[0], 403)
        self.assertEqual(self.request(public)[0], 404)
        self.assertEqual(self.request(public_preview)[0], 404)
        status, headers, preview = self.request(private_preview, cookie=admin)
        self.assertEqual((status, headers['Content-Type']), (200, 'image/webp'))
        with Image.open(BytesIO(preview)) as preview_image:
            self.assertEqual(preview_image.size, (768, 480))
        self.assertLess(len(preview), len(original.getvalue()))
        gallery('visibility', 2, id='album', public=True)
        self.assertEqual(self.request(public)[2], original.getvalue())
        self.assertEqual(self.request(public_preview)[2], preview)
        snapshot = json.loads(self.request('/data/gallery.published.json')[2])
        self.assertEqual(snapshot['photos'][0]['thumbnail'], public_preview[1:])
        gallery('visibility', 3, id='album', public=False)
        self.assertEqual(self.request(public)[0], 404)
        self.assertEqual(self.request(public_preview)[0], 404)
        self.assertFalse(json.loads(self.request('/data/gallery.published.json')[2])['photos'])

    def test_course_upload_range_and_removal(self):
        admin = self.admin()
        data = b'%PDF-1.7\n%%EOF'
        item = dict(action='add-file', id='sample-wave', termId='fall-2025', title='math',
                    english='Math', color='pine', figure='wave', variant=2, fileTitle='note',
                    upload=dict(name='note.pdf', data=base64.b64encode(data).decode()),
                    firstPage=dict(pages=2, data='data:image/webp;base64,' + base64.b64encode(b'RIFF0000WEBPimg').decode()))
        payload = dict(value=item, expected=0)
        self.assertEqual(self.request('/api/course-notes', payload)[0], 403)
        response = self.request('/api/course-notes', payload, admin)
        self.assertEqual(response[0], 200)
        catalog = json.loads(response[2])['courseNotes']
        entry = catalog['courses'][0]['files'][0]
        path = '/' + entry['file']['path']
        self.assertEqual(self.request('/' + entry['firstPage']['path'])[0], 200)
        status, headers, body = self.request(path, Range='bytes=2-5')
        self.assertEqual((status, body), (206, data[2:6]))
        self.assertEqual(headers['Content-Range'], 'bytes 2-5/' + str(len(data)))
        self.assertEqual(self.request(path, Range='bytes=999-')[0], 416)
        item.update(action='remove-file', fileId=entry['id'])
        payload['expected'] = catalog['revision']
        self.assertEqual(self.request('/api/course-notes', payload, admin)[0], 200)
        self.assertEqual(self.request(path)[0], 404)

    def test_course_request_limit_includes_preview(self):
        encoded = (course_files.MAX_BYTES + 2) // 3 * 4
        self.assertGreater(course_files.REQUEST_MB * 1024**2, encoded + 6 * 1024**2 + 65536)
        config = proxy_config()
        course = config.split('location = /api/course-notes {')[1].split('}')[0]
        self.assertIn(f'client_max_body_size {course_files.REQUEST_MB}m;', course)
        self.assertIn('proxy_pass http://127.0.0.1:18765;', course)
        self.assertIn('client_max_body_size 80m;', config.split('location ^~ /api/ {')[1].split('}')[0])

    def test_tls_alias_replaced_once(self):
        block = 'server { location = /data/site.json { alias /var/www/site/public/data/site.published.json; } }'
        updated = live_config(block + block, 8, Path('/var/www/site'))
        self.assertTrue(updated.endswith(block))
        self.assertEqual(updated.count('alias '), 1)
        self.assertEqual(live_config(updated, 8, Path('/var/www/site')), updated)
        self.assertIn('location = /data/site.json', proxy_config())
        self.assertNotIn('error_page 502', proxy_config())

    def test_viewer_reads_public_content_and_manages_own_account(self):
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
