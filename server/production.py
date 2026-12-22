"""HTTPS account and content service, behind the local Nginx reverse proxy."""
from http.server import ThreadingHTTPServer
import mimetypes
import os
from pathlib import Path
import re
from urllib.parse import unquote, urlsplit

if __package__:
    from .server import AuthStore, Handler, Problem, ROOT
    from .online_store import OnlineStore
else:
    from server import AuthStore, Handler, Problem, ROOT
    from online_store import OnlineStore


class PublishedHandler(Handler):
    server_version = 'Homepage'
    account_routes = {
        '/api/auth/' + name for name in
        ('login', 'register', 'register-planet', 'logout', 'username', 'password', 'planet', 'delete-account', 'role', 'permissions')
    }
    content_routes = {
        '/api/' + name for name in ('profile', 'news', 'updates', 'explore', 'blog-appearance',
                                     'blog-articles', 'blog-gallery', 'course-notes', 'food-shops', 'cc')
    }

    def is_editor(self):
        # A loopback connection is the proxy, never a local editing session.
        return False

    def account_management_origin(self):
        return (self.headers.get('Host') in ('melatius.love', 'www.melatius.love')
                and self.headers.get('X-Forwarded-Proto') == 'https')

    def course_editor_origin(self):
        return self.account_management_origin()

    def current_user(self):
        return self.account_user() if self.account_management_origin() else None

    def editor_state(self, state, user):
        return dict(super().editor_state(state, user), online=True)

    def public_file(self, route):
        path = self.server.store.visible_file(route[1:])
        size = path.stat().st_size
        tag = '"' + path.name + '"'
        if self.headers.get('If-None-Match') == tag:
            self.send_response(304)
            self.send_header('ETag', tag)
            self.send_header('Cache-Control', 'no-cache')
            self.end_headers()
            return
        start, end = 0, size - 1
        match = re.fullmatch(r'bytes=(\d+)-(\d*)', self.headers.get('Range', ''))
        if match:
            start = int(match[1])
            if match[2]:
                end = min(end, int(match[2]))
            if start > end:
                self.send_response(416)
                self.send_header('Content-Range', f'bytes */{size}')
                self.send_header('Content-Length', '0')
                self.end_headers()
                return
        self.send_response(206 if match else 200)
        if match:
            self.send_header('Content-Range', f'bytes {start}-{end}/{size}')
        self.send_header('Accept-Ranges', 'bytes')
        self.send_header('ETag', tag)
        self.send_header('Content-Length', str(end - start + 1))
        self.send_header('Content-Type', 'image/webp' if path.suffix == '.webp' else
                         mimetypes.guess_type(path.name)[0] or 'application/octet-stream')
        self.send_header('Cache-Control', 'no-cache')
        self.send_header('X-Content-Type-Options', 'nosniff')
        if path.suffix in ('.bin', '.pdf'):
            self.send_header('Content-Disposition', 'attachment; filename="download' + path.suffix + '"')
        self.end_headers()
        if self.command != 'HEAD':
            with path.open('rb') as stream:
                stream.seek(start)
                remaining = end - start + 1
                while remaining:
                    block = stream.read(min(remaining, 65536))
                    if not block:
                        break
                    self.wfile.write(block)
                    remaining -= len(block)

    def do_GET(self):
        route = unquote(urlsplit(self.path).path)
        try:
            if route in ('/data/site.json', '/data/site.published.json'):
                self.json(dict(self.without_cv(self.server.store.state()), canEdit=False))
            elif route == '/data/gallery.published.json':
                self.json(self.server.store.gallery())
            elif route.startswith(('/assets/uploads/', '/assets/published/', '/assets/gallery-published/')):
                self.public_file(route)
            elif (route in ('/api/cc', '/api/state', '/api/cv', '/api/auth/me', '/api/auth/accounts', '/api/auth/storage',
                            '/api/auth/planet', '/api/social/planets', '/api/social/messages',
                            '/api/blog/comments', '/api/food-map/comments') or route in self.editor_pages
                  or route.startswith(('/api/cc/assets/', '/api/draft-assets/', '/api/gallery-assets/', '/api/social/avatar/', '/api/blog/image/'))):
                super().do_GET()
            else:
                self.json({'error': '接口不存在。'}, 404)
        except Problem as error:
            self.json({'error': str(error)}, error.status)
        except ConnectionError:
            return
        except (OSError, ValueError):
            self.json({'error': '暂时无法读取网站资料。'}, 503)

    def do_POST(self):
        route = urlsplit(self.path).path
        def reject(message):
            # Consume small buffered requests so an early close doesn't hide the 403.
            length = self.headers.get('Content-Length', '')
            if length.isdecimal() and len(length) <= 4 and int(length) <= 8192:
                self.rfile.read(int(length))
            self.json({'error': message}, 403)

        if (route not in self.account_routes and route not in self.content_routes
                and route not in ('/api/cc/access', '/api/social/messages', '/api/blog/comments', '/api/food-map/comments')):
            reject('线上不支持此操作。')
            return
        host = self.headers.get('Host')
        if not self.account_management_origin() or self.headers.get('Origin') != 'https://' + host:
            reject('请求来源无效。')
            return
        if route in self.content_routes and not self.can_edit():
            reject('请使用管理员账号登录。')
            return
        super().do_POST()


def create_server(database, root=ROOT, port=18765):
    server = ThreadingHTTPServer(('127.0.0.1', port), PublishedHandler)
    server.public_root = Path(root).resolve() / 'public'
    try:
        server.store = OnlineStore(Path(database).parent / 'content', server.public_root)
        server.auth = AuthStore(database)
        return server
    except BaseException:
        server.server_close()
        raise


if __name__ == '__main__':
    with create_server(Path(os.environ['STATE_DIRECTORY']) / 'accounts.sqlite3') as http:
        try:
            http.serve_forever()
        finally:
            http.auth.close()
            http.store.process_lock.close()
