"""Release rehearsals use a disposable local Git history, never the site's remote."""
from contextlib import redirect_stdout
import io
import json
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch
import zipfile

from server import deploy_ecs, release as r


class ReleaseTests(unittest.TestCase):
    def setUp(self):
        output = redirect_stdout(io.StringIO())
        output.__enter__()
        self.addCleanup(output.__exit__, None, None, None)
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        self.repo = self.folder / 'site'
        self.repo.mkdir()
        self.git('init', '-q', '-b', 'main')
        self.git('config', 'user.name', 'Local Test')
        self.git('config', 'user.email', 'test@example.invalid')
        self.git('config', 'commit.gpgsign', 'false')
        self.git('config', 'core.autocrlf', 'true')
        self.write('public/index.html', '<script src="assets/js/test.js?v=old"></script>\n')
        self.write('public/assets/js/test.js', 'void 1;\n')
        self.write('server/deploy_ecs.py', '# offline /release.json fixture\n')
        self.write('docs/task.md', 'first\n')
        self.git('add', 'public', 'server', 'docs')
        self.git('commit', '-qm', 'base')
        self.base = self.git('rev-parse', 'HEAD')

    def git(self, *cmd):
        return r.git(self.repo, *cmd)

    def write(self, path, text):
        file = self.repo / path
        file.parent.mkdir(exist_ok=True, parents=True)
        file.write_bytes(text.encode())

    def prepare(self):
        self.write('public/assets/js/test.js', 'void 2;\r\n')
        self.git('add', 'public/assets/js/test.js')
        self.write('docs/task.md', 'not ready')
        self.write('public/demos/preview.html', 'demo')
        with patch.object(r, 'validate', return_value=['mock']):
            return r.prepare(self.repo, self.base, self.folder / 'build')

    def test_packaging_staged_only_and_verified_history(self):
        plan = self.prepare()
        self.assertEqual(plan['files'], ['public/assets/js/test.js', 'public/index.html'])
        self.assertIn('old', (self.repo / 'public/index.html').read_text())
        commit = r.integrate(self.repo, plan, 'release')
        self.assertIn(r.digest(b'void 2;\n')[:12], self.git('show', 'HEAD:public/index.html'))
        self.assertEqual('first', self.git('show', 'HEAD:docs/task.md'))
        self.assertEqual('not ready', (self.repo / 'docs/task.md').read_text())
        artifact = self.folder / (commit + '.pyz')
        sha = r.package(self.repo, self.base, commit, artifact)
        self.assertEqual(sha, r.digest(artifact.read_bytes()))
        with zipfile.ZipFile(artifact) as z:
            self.assertEqual(z.read('base').decode(), self.base)
            self.assertEqual(z.read('commit').decode(), commit)
            self.assertEqual(z.read('__main__.py'), b'# offline /release.json fixture\n')
            bundle = z.extract('main.bundle', self.folder)
        self.assertEqual(self.git('bundle', 'list-heads', bundle), commit + ' refs/heads/main')
        record = dict(commit=commit, files=plan['files'], status='pending', title='fixture')
        pending = self.folder / 'pending.json'
        r.write_json(pending, record)

        def fetch(path):
            name = path.split('?')[0]
            if name == 'release.json':
                return json.dumps({'commit': commit}).encode()
            if name == 'api/state':
                return b'{"online": true, "user": null, "canEdit": false}'
            return r.run(self.repo, 'git', 'show', 'HEAD:public/' + name)

        for stale in ('release.json', 'api/state', 'index.html', 'assets/js/test.js'):
            with self.assertRaises(ValueError):
                r.finish(self.repo, self.folder, record, lambda p: b'{}' if p.startswith(stale) else fetch(p))
            self.assertTrue(pending.exists())
            self.assertFalse((self.folder / 'latest.json').exists())
        r.finish(self.repo, self.folder, record, fetch)
        self.assertFalse(pending.exists())
        self.assertEqual(commit, r.read_json(self.folder / 'latest.json')['commit'])

    def test_concurrent_edits_not_replaced(self):
        plan = self.prepare()
        self.write('public/index.html', 'other work\n')
        with self.assertRaisesRegex(ValueError, 'public/index.html'):
            r.integrate(self.repo, plan, 'must stop')
        self.assertEqual('other work\n', (self.repo / 'public/index.html').read_text())
        self.git('add', 'docs/task.md')
        with self.assertRaises(ValueError):
            r.integrate(self.repo, plan, 'must stop')
        self.assertEqual(self.base, self.git('rev-parse', 'HEAD'))

    def test_interrupted_push_keeps_pending_and_checks_package(self):
        record = dict(commit=self.base, status='待推送', sha256=r.digest(b'package'))
        package = self.folder / (self.base + '.pyz')
        package.write_bytes(b'package')
        pending = self.folder / 'pending.json'
        r.write_json(pending, record)
        with patch.object(r, 'git', side_effect=['https://github.com/melon-art/homepage.git',
                                                 subprocess.CalledProcessError(1, 'push')]):
            with self.assertRaises(subprocess.CalledProcessError):
                r.send(self.repo, self.folder, record)
        self.assertEqual(r.read_json(pending)['status'], '待推送')
        with patch.object(r, 'git', side_effect=['https://github.com/melon-art/homepage.git', '']) as mock:
            r.send(self.repo, self.folder, record)
            r.send(self.repo, self.folder, record)
            self.assertEqual(mock.call_count, 2)
        self.assertIn('云助手', r.read_json(pending)['status'])
        package.write_bytes(b'changed')
        with self.assertRaises(ValueError):
            r.send(self.repo, self.folder, record)

    def test_blocked_data_even_in_intermediate_commits(self):
        for name in ('.local/a', 'data/site.json', 'assets/uploads/a', 'public/demos/a',
                     'public/data/site.published.json', 'public/assets/gallery-published/example', '.env'):
            with self.assertRaises(ValueError):
                r.guard([name])
        self.write('data/site.json', '{}')
        self.git('add', 'data')
        self.git('commit', '-qm', 'private')
        self.git('rm', 'data/site.json')
        self.git('commit', '-qm', 'remove')
        with self.assertRaisesRegex(ValueError, 'data/site.json'):
            self.prepare()

    def test_css_dependency_and_removal(self):
        self.write('public/assets/css/a.css', '@import url("b.css?v=1");')
        self.write('public/assets/css/b.css', 'body {}')
        self.write('public/index.html', '<link href="assets/css/a.css">')
        r.refresh(self.repo, {'public/assets/css/b.css'})
        css = (self.repo / 'public/assets/css/a.css').read_bytes()
        self.assertIn(r.digest(b'body {}')[:12].encode(), css)
        self.assertIn(r.digest(css)[:12], (self.repo / 'public/index.html').read_text())
        (self.repo / 'public/assets/css/b.css').unlink()
        with self.assertRaises(ValueError):
            r.refresh(self.repo, {'public/assets/css/b.css'})

    def test_marker_and_account_navigation(self):
        self.assertIn('{"commit":"' + self.base + '"}', deploy_ecs.proxy_config(self.base))
        with self.assertRaises(ValueError):
            deploy_ecs.proxy_config('invalid')
        ready = deploy_ecs.account_pages_ready
        self.assertTrue(ready('management-link', 'showManagement'))
        self.assertTrue(ready('data-settings-nav="account"', 'management-link showManagement'))
        self.assertFalse(ready('data-settings-nav="account"', 'showManagement'))
        self.assertFalse(ready('', 'management-link showManagement'))
