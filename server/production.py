"""Account API for the published site, behind the local HTTPS reverse proxy."""
from http.server import ThreadingHTTPServer
import json
import os
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import unquote, urlsplit

if __package__:
    from .server import AuthStore, Handler, ROOT
else:
    from server import AuthStore, Handler, ROOT


class PublishedHandler(Handler):
    server_version = 'Homepage'
    account_routes = {
        '/api/auth/' + name for name in
        ('login', 'register', 'logout', 'username', 'password', 'delete-account', 'role')
    }

    def is_editor(self):
        # A loopback connection is the proxy, never a local editing session.
        return False

    def current_user(self):
        user = super().current_user()
        return dict(user, role='viewer') if user else None

    def account_management_origin(self):
        # Account administration is independent of the read-only published content.
        return (self.headers.get('Host') in ('melatius.love', 'www.melatius.love')
                and self.headers.get('X-Forwarded-Proto') == 'https')

    def do_GET(self):
        route = unquote(urlsplit(self.path).path)
        if route == '/api/state':
            try:
                path = self.server.store.root / 'public/data/site.published.json'
                snapshot = json.loads(path.read_text(encoding='utf-8'))
                self.json(self.editor_state(snapshot, self.current_user()))
            except (OSError, ValueError):
                self.json({'error': '暂时无法读取公开资料。'}, 503)
        elif route in ('/api/auth/me', '/api/auth/accounts') or route in self.editor_pages:
            super().do_GET()
        else:
            self.json({'error': '接口不存在。'}, 404)

    def do_POST(self):
        if urlsplit(self.path).path not in self.account_routes:
            self.json({'error': '网站内容仅可在本机修改。'}, 403)
            return
        host = self.headers.get('Host')
        if not self.account_management_origin() or self.headers.get('Origin') != 'https://' + host:
            self.json({'error': '请求来源无效。'}, 403)
            return
        super().do_POST()


def create_server(database, root=ROOT, port=18765):
    server = ThreadingHTTPServer(('127.0.0.1', port), PublishedHandler)
    server.store = SimpleNamespace(root=Path(root))
    server.auth = AuthStore(database)
    return server


if __name__ == '__main__':
    with create_server(Path(os.environ['STATE_DIRECTORY']) / 'accounts.sqlite3') as http:
        try:
            http.serve_forever()
        finally:
            http.auth.close()
