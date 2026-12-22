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

    def test_cc_admin_edits_and_retains_empty_lists(self):
        import io
        import zipfile
        from server.export_public import export_public

        api = '/api/cc'
        viewer, _ = self.login('viewer_one', 'viewer-password1')
        editor, _ = self.login('editor_one', 'editor-password1')
        for cookie in (None, viewer, editor):
            with self.get('/api/state', cookie) as response:
                self.assertEqual(json.load(response)['canEditCC'], cookie == editor)
        blank = dict(notes=[], photos=[])
        config = dict(verifier=AuthStore._password('test-entry'), key='ab'*32)
        (self.store.private.parent / 'cc-answer.json').write_text(json.dumps(config))
        with self.post(api+'/access', dict(answer=' test-entry ')) as response:
            passed = response.headers['Set-Cookie'].split(';', 1)[0]
        admin = {'Cookie': editor+'; '+passed}

        def rejected(value, expected, code, headers=admin):
            with self.assertRaises(urllib.error.HTTPError) as failure:
                self.post(api, dict(expected=expected, value=value), headers)
            self.assertEqual(failure.exception.code, code)

        def save(value, expected):
            with self.post(api, dict(expected=expected, value=value), admin) as response:
                return json.load(response)['cc']

        rejected(blank, 0, 403, {'X-Homepage-Token': self.http.token})
        rejected(blank, 0, 403, {'Cookie': editor})
        rejected(blank, 0, 403, {'Cookie': viewer+'; '+passed})
        self.assertNotIn('cc', self.store.state())
        from PIL import Image
        buffer = io.BytesIO()
        Image.new('RGB', (48, 32), 'gold').save(buffer, format='WEBP')
        data = buffer.getvalue()
        upload = dict(name='photo.webp', data='data:image/webp;base64,' + base64.b64encode(data).decode())
        first = save(dict(notes=[dict(text='第一行\n第二行'), dict(sample=1)],
                          photos=[dict(sample=0), dict(image=upload, alt='照片')]), 0)
        photo = first['photos'][1]
        self.assertEqual(self.store.asset_path(photo['image']['path']).read_bytes(), data)
        self.assertEqual(first['revision'], 1)
        rejected(blank, 0, 409)
        rejected(dict(blank, notes=[dict(text='  ')]), 1, 400)
        rejected(dict(blank, photos=[dict(keep=0)]), 1, 409)
        rejected(dict(blank, photos=[dict(image=photo['image'])]), 1, 400)
        rejected(dict(blank, photos=[dict(image=dict(name='bad.png', data='data:image/png;base64,YQ=='))]), 1, 400)
        self.assertEqual(self.store.state()['cc'], first)
        second = save(dict(notes=[dict(text='修改'), first['notes'][0]],
                           photos=[dict(keep=1, alt='新说明'), dict(sample=0)]), 1)
        self.assertEqual(second['photos'][0], dict(photo, alt='新说明'))
        with self.get('/api/state', viewer) as response:
            self.assertNotIn('cc', json.load(response))
        with self.get(api, passed) as response:
            self.assertEqual(json.load(response)['cc'], second)
        letters = self.store.root / 'assets/uploads/cc-letters.txt'
        letters.write_text('test')
        with self.assertRaises(urllib.error.HTTPError):
            self.get('/assets/uploads/cc-letters.txt')
        with self.get('/assets/uploads/cc-letters.txt', passed) as response:
            self.assertEqual(response.read(), b'test')
        snapshot = export_public(self.store.root)
        with zipfile.ZipFile(io.BytesIO(self.store.export())) as archive:
            for key in ('image', 'preview'):
                self.assertIn(photo[key]['path'], archive.namelist())
                self.assertNotIn('cc', snapshot)
                with self.assertRaises(urllib.error.HTTPError):
                    self.get('/'+photo[key]['path'])
                with self.get('/api/cc/assets/'+Path(photo[key]['path']).name, passed) as response:
                    self.assertEqual(response.read(), self.store.asset_path(photo[key]['path']).read_bytes())
        self.assertEqual(save(blank, 2), dict(blank, revision=3))
        rejected(dict(blank, notes=[dict(sample=1)]), 3, 400)
        rejected(first, 2, 409)
        self.assertEqual(self.store.state()['cc'], dict(blank, revision=3))

    def test_food_messages_are_separate_from_social(self):
        cookie, _ = self.login('viewer_one', 'viewer-password1')
        headers = {'Cookie': cookie}
        food, social = '/api/food-map/comments', '/api/social/messages'
        def read(route):
            with self.get(route, cookie) as response:
                return json.load(response)
        planet = read(food)['me']['planet']
        with self.post(food, dict(planet=planet, body='晚饭'), headers):
            pass
        entry = read(food)['messages'][0]['id']
        self.assertEqual(read(social)['total'], 0)
        for payload in (dict(messageId=entry, liked=True), dict(messageId=entry, body='回复'), dict(deleteId=entry)):
            with self.assertRaises(urllib.error.HTTPError) as failure:
                self.post(social, dict(planet=planet, **payload), headers)
            self.assertEqual(failure.exception.code, 404)
        with self.assertRaises(urllib.error.HTTPError) as failure:
            read(social+'?messageId='+str(entry))
        self.assertEqual(failure.exception.code, 404)
        with self.post(food, dict(planet=planet, messageId=entry, liked=True), headers):
            pass
        self.assertEqual(read(food)['messages'][0]['likes'], 1)
        with self.post(food, dict(planet=planet, deleteId=entry), headers):
            pass
        self.assertEqual(read(food)['total'], 0)

    def test_food_shop_edit_requires_login_and_preserves_photo_and_revision(self):
        import io
        import zipfile
        image = (Path(__file__).resolve().parents[1] / 'public/explore/assets/darongcheng/gulunuannuan-384.webp').read_bytes()
        value = dict(id='gulunuannuan', name='测试餐厅', cuisine='江南点心', location='大融城三层',
                     reason='推荐理由', review='一句话评价', dishes=['蒸饺', '小笼包', '汤圆'],
                     image=dict(name='dish.webp', data='data:image/webp;base64,' + base64.b64encode(image).decode()))
        api = '/api/food-shops'
        viewer, _ = self.login('viewer_one', 'viewer-password1')
        editor, _ = self.login('editor_one', 'editor-password1')
        for headers in ({'X-Homepage-Token': self.http.token}, {'Cookie': viewer}):
            with self.assertRaises(urllib.error.HTTPError) as failure:
                self.post(api, dict(value=value, expected=0), headers)
            self.assertEqual(failure.exception.code, 403)
        self.assertNotIn('foodShops', self.store.state())
        headers = {'Cookie': editor}
        with self.post(api, dict(value=value, expected=0), headers) as response:
            first = json.load(response)['foodShops']['gulunuannuan']
        self.assertEqual(first['revision'], 1)
        self.assertEqual(self.store.asset_path(first['image']['path']).read_bytes(), image)
        del value['image']
        for expected, dishes, status in [(0, value['dishes'], 409), (1, ['a', 'b'], 400),
                                         (1, ['a'] * 3, 400), (1, list('abcde'), 400)]:
            with self.assertRaises(urllib.error.HTTPError) as failure:
                self.post(api, dict(value=dict(value, dishes=dishes), expected=expected), headers)
            self.assertEqual(failure.exception.code, status)
        with self.post(api, dict(value=dict(value, dishes=list('abcd')), expected=1), headers):
            pass
        with self.get('/api/state', viewer) as response:
            public = json.load(response)
        self.assertFalse(public.get('canEditFoodShops'))
        self.assertEqual(public['foodShops']['gulunuannuan'], dict(first, revision=2, dishes=list('abcd')))
        with zipfile.ZipFile(io.BytesIO(self.store.export())) as archive:
            for key in ('image', 'preview'):
                self.assertIn(first[key]['path'], archive.namelist())

    def test_blog_comments_are_public_and_scoped_to_a_published_article(self):
        site, drafts = self.store.read()
        site['blogArticles'] = [dict(id=key, status='published') for key in ('first', 'second')]
        drafts['blogArticles'] = [dict(id='private', status='draft')]
        self.store.commit(site, drafts)
        route = '/api/blog/comments?articleId=first'
        first, _ = self.login('viewer_one', 'viewer-password1')
        second, _ = self.login('editor_one', 'editor-password1')

        def read(url=route, cookie=None):
            with self.get(url, cookie) as response:
                self.assertEqual(response.headers['Cache-Control'], 'no-store')
                return json.load(response)

        def write(cookie, payload, url=route, **headers):
            with self.post(url, payload, {'Cookie': cookie, **headers}) as response:
                return json.load(response)

        def rejected(code, operation, *args, **kwargs):
            with self.assertRaises(urllib.error.HTTPError) as error:
                operation(*args, **kwargs)
            self.assertEqual(error.exception.code, code)

        first_planet, second_planet = read(cookie=first)['me'], read(cookie=second)['me']
        post = dict(planet=first_planet, body='<b>plain text</b>')
        rejected(401, write, '', post)
        rejected(403, write, first, post, Origin='https://elsewhere.example')
        rejected(409, write, second, post)
        rejected(400, write, first, dict(post, body=' '))
        rejected(400, write, first, dict(post, body='x' * 1001))
        rejected(404, read, route.replace('first', 'private'))
        comment = write(first, post)
        self.assertEqual((comment['name'], comment['body']), ('viewer_one', post['body']))
        self.assertEqual(read()['entries'], [comment])
        self.assertIsNone(read()['me'])
        self.assertEqual(read(route.replace('first', 'second'))['entries'], [])
        reply = write(second, dict(planet=second_planet, parentId=comment['id'], body='reply'))
        thread = route + '&parentId=' + str(comment['id'])
        self.assertEqual(read(thread)['entries'], [reply])
        self.assertEqual(read()['entries'][0]['replyCount'], 1)
        rejected(404, write, second, dict(planet=second_planet, parentId=reply['id'], body='nested'))
        rejected(404, write, second, dict(planet=second_planet, parentId=comment['id'], body='other article'),
                 route.replace('first', 'second'))
        like = dict(planet=first_planet, entryId=reply['id'], liked=True)
        self.assertEqual(write(first, like)['likes'], 1)
        self.assertEqual(write(first, like)['likes'], 1)
        self.assertEqual(write(second, dict(like, planet=second_planet))['likes'], 2)
        self.assertFalse(read(thread)['entries'][0]['liked'])
        self.assertTrue(read(thread, second)['entries'][0]['liked'])
        self.assertEqual(write(first, dict(like, liked=False))['likes'], 1)
        self.assertEqual(read()['entries'][0]['likes'], 0)
        self.assertEqual(read(thread + '&before=' + str(reply['id']))['entries'], [])
        site['blogArticles'].pop(0)
        self.store.commit(site, drafts)
        rejected(404, read, route)
        rejected(404, write, first, like)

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

    def test_public_message_board(self):
        route = '/api/social/messages'
        def read(cookie=None, query=''):
            with self.get(route + query, cookie) as response:
                self.assertEqual(response.headers['Cache-Control'], 'no-store')
                return json.load(response)
        viewer, _ = self.login('viewer_one', 'viewer-password1')
        editor, _ = self.login('editor_one', 'editor-password1')
        self.assertEqual(read(), dict(messages=[], more=False, total=0, me=None))
        author = read(viewer)['me']
        other = read(editor)['me']
        body = '你好\n<em>公开留言</em>'
        data = dict(planet=author['planet'], body=body)
        for cookie, payload, code in [
            (None, data, 401), ('homepage_session=expired', data, 401), (editor, data, 409),
            (viewer, dict(data, body='  '), 400), (viewer, dict(data, body='x'*501), 400),
            (viewer, dict(data, username='test'), 400)]:
            with self.assertRaises(urllib.error.HTTPError) as error:
                self.post(route, payload, {'Cookie': cookie} if cookie else {})
            self.assertEqual(error.exception.code, code)
        for extra in [{'Host': 'site.example'}, {'Origin': 'https://other.example'}]:
            with self.assertRaises(urllib.error.HTTPError):
                self.post(route, data, {'Cookie': viewer, **extra})
        with self.post(route, data, {'Cookie': viewer}) as response:
            self.assertEqual(response.status, 201)
        public = read()
        self.assertIsNone(public['me'])
        self.assertEqual(public['total'], 1)
        self.assertNotIn('viewer_one', json.dumps(public))
        entry = public['messages'][0]
        self.assertEqual(entry['body'], body)
        self.assertEqual(entry['code'], author['code'])
        self.assertIsNone(entry['initial'])
        self.assertFalse(entry['photo'])
        self.assertEqual(read(editor)['messages'], public['messages'])
        with self.assertRaises(urllib.error.HTTPError) as denied:
            self.post(route, dict(planet=other['planet'], deleteId=entry['id']), {'Cookie': editor})
        self.assertEqual(denied.exception.code, 404)
        self.assertEqual(read(), public)
        with self.post(route, dict(planet=author['planet'], deleteId=entry['id']), {'Cookie': viewer}):
            pass
        self.assertEqual(read()['total'], 0)

    def test_message_interactions(self):
        route = '/api/social/messages'
        viewer, _ = self.login('viewer_one', 'viewer-password1')
        editor, _ = self.login('editor_one', 'editor-password1')

        def read(cookie=None, query=''):
            with self.get(route + query, cookie) as response:
                return json.load(response)

        def write(cookie, **change):
            with self.post(route, change, {'Cookie': cookie} if cookie else {}) as response:
                return json.load(response)

        planet = read(viewer)['me']['planet']
        author = read(editor)['me']['planet']
        write(editor, planet=author, body='first')
        write(editor, planet=author, body='second')
        other, target = read()['messages']
        key = target['id']
        thread = '?messageId=' + str(key)
        payload = dict(planet=planet, messageId=key)
        for cookie, change, code in [
                (None, dict(body='hi'), 401), (None, dict(liked=True), 401),
                (viewer, dict(liked=1), 400), (viewer, dict(body=' '), 400),
                (viewer, dict(body='星'*501), 400), (editor, dict(liked=True), 409),
                (viewer, dict(liked=True, body='test'), 400),
                (viewer, dict(messageId=True, body='test'), 400),
                (viewer, dict(messageId=100, liked=True), 404)]:
            with self.assertRaises(urllib.error.HTTPError) as err:
                write(cookie, **{**payload, **change})
            self.assertEqual(err.exception.code, code)
        for _ in range(2):
            self.assertEqual(write(viewer, **payload, liked=True), dict(likes=1, liked=True, comments=0))
        self.assertTrue(read(viewer)['messages'][1]['liked'])
        self.assertFalse(read()['messages'][1]['liked'])
        self.assertEqual(write(editor, planet=author, messageId=key, liked=True)['likes'], 2)
        for _ in range(2):
            self.assertEqual(write(editor, planet=author, messageId=key, liked=False)['likes'], 1)
        for i in range(21):
            self.assertEqual(write(viewer, **payload, body=f'<b>{i}</b>')['comments'], i+1)
        public = read(query=thread)
        self.assertTrue(public['more'])
        self.assertNotIn('viewer_one', json.dumps(public))
        self.assertEqual(public['messages'][0]['body'], '<b>20</b>')
        self.assertEqual(public['messages'][0]['planet'], planet)
        self.assertEqual(read()['messages'][0], other)
        self.assertEqual(read()['messages'][1]['comments'], 21)
        cursor = public['messages'][-1]['id']
        last = read(query=thread + '&before=' + str(cursor))
        self.assertFalse(last['more'])
        comment = last['messages'][0]['id']
        for user, actor, parent in [(editor, author, key), (viewer, planet, other['id'])]:
            with self.assertRaises(urllib.error.HTTPError) as denied:
                write(user, planet=actor, messageId=parent, deleteId=comment)
            self.assertEqual(denied.exception.code, 404)
        self.assertEqual(write(viewer, **payload, deleteId=comment)['comments'], 20)
        write(editor, planet=author, deleteId=key)
        with self.assertRaises(urllib.error.HTTPError) as gone:
            read(query=thread)
        self.assertEqual(gone.exception.code, 404)
        for table in ('social_comments', 'social_likes'):
            self.assertEqual(self.auth.connection.execute(f'SELECT count(*) FROM {table}').fetchone()[0], 0)

    def test_message_history_tracks_public_profile(self):
        route = '/api/social/messages'
        cookie, _ = self.login('viewer_one', 'viewer-password1')
        token = cookie.split('=', 1)[1]
        key = self.auth.social_planets(token)['mine']
        for n in range(21):
            self.auth.change_message(token, key, body=str(n))
        profile = self.auth.planet_for_token(token)
        self.auth.update_planet(token, 'abc1234', None, True, profile['version'])
        with self.get(route) as response:
            first = json.load(response)
        self.assertTrue(first['more'])
        self.assertEqual(len(first['messages']), 20)
        self.assertEqual(first['messages'][0]['body'], '20')
        self.assertEqual(first['messages'][0]['initial'], 'v')
        self.assertEqual(first['messages'][0]['code'], 'ABC1234')
        with self.get(route + '?before=' + str(first['messages'][-1]['id'])) as response:
            second = json.load(response)
        self.assertEqual([m['body'] for m in second['messages']], ['0'])
        self.assertFalse(second['more'])
        self.auth.delete_account(token, 'viewer_one', 'viewer-password1')
        with self.get(route) as response:
            self.assertEqual(json.load(response)['total'], 0)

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

    def test_visitor_letter_is_public_and_survives_older_profile_forms(self):
        def save(**fields):
            return self.store.mutate('profile', dict(expected=self.store.state()['profileRevision'],
                                                     value=fields))['profile']

        letter = dict(noticeZh='你好！\n\n欢迎来访。', noticeEn='Welcome. <b>Text</b>')
        save(**letter, introduction='Original')
        save(introduction='Updated')
        with self.get('/data/site.json') as response:
            profile = json.load(response)['profile']
        for key, value in letter.items():
            self.assertEqual(profile[key], value)
        self.assertEqual(profile['introduction'], 'Updated')
        profile = save(noticeZh='', noticeEn='')
        self.assertEqual((profile['noticeZh'], profile['noticeEn']), ('', ''))

    def test_bilingual_profile_keeps_original_english_and_separate_formatting(self):
        def save(**fields):
            expected = self.store.state()['profileRevision']
            return self.store.mutate('profile', dict(expected=expected, value=fields))['profile']

        original = dict(introduction='Original', introductionRuns=[dict(text='Original', bold=True)])
        old = save(**original)
        self.assertEqual(old['introductionZh'], '')
        chinese = dict(introductionZh='简介', introductionZhRuns=[dict(text='简介', color='#866b35')])
        saved = save(**original, **chinese)
        for key, value in {**original, **chinese}.items():
            self.assertEqual(saved[key], value)
        # An older settings tab may not know about the second language.
        older = save(**original, name='Test')
        self.assertEqual(older['introductionZhRuns'], chinese['introductionZhRuns'])
        self.assertEqual(older['introductionZh'], '简介')
        stale = save(**original, introductionZh='修改', introductionZhRuns=chinese['introductionZhRuns'])
        self.assertEqual(stale['introductionZhRuns'], [])
        self.assertEqual(stale['introductionRuns'], original['introductionRuns'])
        self.assertEqual(save(**original, introductionZh='')['introductionZh'], '')

    def test_cv_download_permissions_and_preserve_existing_file(self):
        admin, _ = self.login('editor_one', 'editor-password1')
        reader, _ = self.login('viewer_one', 'viewer-password1')
        with self.assertRaises(urllib.error.HTTPError) as missing:
            self.get('/api/cv', admin)
        self.assertEqual(missing.exception.code, 404)
        pdf = b'%PDF-1.7 sample resume'
        upload = dict(name='resume-test.pdf', data='data:application/pdf;base64,' + base64.b64encode(pdf).decode())
        self.store.mutate('profile', dict(expected=self.store.state()['profileRevision'], value=dict(cv=upload)))
        raw = self.store.state()['profile']['cv']['path']
        for cookie in (None, reader, admin):
            with self.get('/api/state', cookie) as response:
                state = json.load(response)
            self.assertNotIn(raw, str(state))
            self.assertEqual(state['profile']['cvAccess']['allowed'], cookie == admin)
            with self.assertRaises(urllib.error.HTTPError) as hidden:
                self.get('/' + raw, cookie)
            self.assertEqual(hidden.exception.code, 404)
        with self.get('/data/site.json') as response:
            self.assertNotIn(raw.encode(), response.read())
        with self.get('/api/cv', admin) as response:
            self.assertEqual(response.read(), pdf)
            self.assertEqual(response.headers['Cache-Control'], 'no-store')
        for cookie in (None, reader):
            with self.assertRaises(urllib.error.HTTPError) as denied:
                self.get('/api/cv', cookie)
            self.assertEqual(denied.exception.code, 403)
        with self.assertRaises(urllib.error.HTTPError) as denied:
            urllib.request.urlopen(urllib.request.Request(self.base + '/api/export',
                                                         headers={'X-Homepage-Token': self.http.token}))
        self.assertEqual(denied.exception.code, 403)
        self.store.mutate('profile', dict(expected=state['profileRevision'], value=dict(name='Test', cv={'keep': True})))
        self.assertEqual(self.store.state()['profile']['cv']['path'], raw)
        with self.get('/api/auth/accounts', admin) as response:
            data = json.load(response)
        account = next(row for row in data['accounts'] if row['role'] == 'viewer')
        change = dict(id=account['id'], actorId=data['actorId'], version=account['version'], cvDownload='allow')
        route = '/api/auth/permissions'
        for cookie, extra, code in [(reader, {}, 403), (admin, {'cvDownload': True}, 400),
                                    (admin, {'id': data['actorId']}, 409), (admin, {'role': 'editor'}, 400)]:
            with self.assertRaises(urllib.error.HTTPError) as blocked:
                self.post(route, {**change, **extra}, {'Cookie': cookie})
            self.assertEqual(blocked.exception.code, code)
        with self.post(route, change, {'Cookie': admin}) as response:
            updated = next(row for row in json.load(response)['accounts'] if row['id'] == account['id'])
        self.assertEqual(updated['role'], 'viewer')
        self.assertEqual(updated['cvDownload'], 'allow')
        with self.get('/api/cv', reader) as response:
            self.assertEqual(response.read(), pdf)
        with self.assertRaises(urllib.error.HTTPError) as stale:
            self.post(route, dict(change, cvDownload='deny'), {'Cookie': admin})
        self.assertEqual(stale.exception.code, 409)
        with self.post(route, dict(change, version=updated['version'], cvDownload='inherit'), {'Cookie': admin}):
            pass
        with self.assertRaises(urllib.error.HTTPError) as revoked:
            self.get('/api/cv', reader)
        self.assertEqual(revoked.exception.code, 403)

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
            self.assertEqual(set(row), {'id', 'username', 'role', 'enabled', 'createdAt', 'version', 'cvDownload'})
            self.assertEqual(row['cvDownload'], 'inherit')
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
