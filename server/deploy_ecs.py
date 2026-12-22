"""Fast-forward the melatius.love checkout on Ubuntu. Run as root with a pinned commit."""
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import time
import zipfile


SERVICE = 'melatius-accounts.service'
UNIT = Path('/etc/systemd/system') / SERVICE
LIMIT = Path('/etc/nginx/conf.d/melatius-accounts-limit.conf')
INCLUDE = Path('/etc/nginx/snippets/melatius-accounts.conf')
REPO = 'https://github.com/melon-art/homepage.git'
MARK = '# melatius-accounts'


def run(*args, **kwargs):
    return subprocess.check_output(args, text=True, **kwargs).strip()


def sites(text):
    # Only accept a standalone TLS server with a literal public root.
    clean = re.sub(r'#[^\n]*', lambda m: ' ' * len(m[0]), text)
    for start in re.finditer(r'(?m)^\s*server\s*\{', clean):
        depth = 1
        for brace in re.finditer('[{}]', clean[start.end():]):
            depth += 1 if brace.group() == '{' else -1
            if not depth:
                break
        if depth:
            raise RuntimeError('Cannot parse nginx server block')
        body = clean[start.end():start.end() + brace.start()]
        names = re.search(r'\bserver_name\s+([^;]+);', body)
        if not names or 'melatius.love' not in names[1].split():
            continue
        if not re.search(r'\blisten\s+[^;]*\b443\b[^;]*\bssl\b', body):
            continue
        roots = set(re.findall(r'\broot\s+(/[\w./-]+/public)/?\s*;', body))
        if len(roots) == 1:
            yield start.end(), Path(roots.pop()).resolve().parent


def find_site():
    configs = re.findall(r'^# configuration file (/.+):$', run('nginx', '-T'), re.M)
    matches = []
    for path in set(Path(p).resolve() for p in configs):
        text = path.read_text()
        matches.extend((path, text, position, root) for position, root in sites(text))
    if len(matches) != 1:
        raise RuntimeError('Expected one melatius.love HTTPS virtual host with a public/ root')
    return matches[0]


def proxy_config(commit=None):
    marker = ''
    if commit is not None:
        if not re.fullmatch('[a-f0-9]{40}', commit):
            raise ValueError('Invalid release ID')
        marker = ('    location = /release.json {\n'
                  '        default_type application/json;\n'
                  '        add_header Cache-Control "no-store" always;\n'
                  '        return 200 \'{"commit":"' + commit + '"}\';\n    }\n')
    proxy = """
        proxy_set_header Host $host;
        proxy_set_header X-Forwarded-Proto $scheme;
        proxy_cache off;
        proxy_pass http://127.0.0.1:18765;
    """
    pages = ('settings', 'news-edit', 'updates-edit', 'updates-manage', 'explore-edit',
             'explore-manage', 'blog-settings', 'blog-articles-settings')
    return MARK + '\n' + marker + """
    # Revalidate entry pages on every navigation. Exact protected routes still
    # go through the account service and keep their stricter no-store policy.
    location ~* [.]html$ {
        expires -1;
        try_files $uri =404;
    }
    location ^~ /assets/js/pdfjs-5.6.205/ {
        gzip on;
        gzip_types application/javascript text/javascript application/wasm;
        gzip_vary on;
        expires 30d;
        try_files $uri =404;
    }
    location = /api/cc/access {
        limit_req zone=melatius_cc burst=5 nodelay;
        limit_req_status 429;
        client_max_body_size 4k;
    """ + proxy + """}
    location = /api/course-notes {
        # Includes Base64, the optional PDF first page and JSON metadata.
        client_max_body_size 144m;
        proxy_read_timeout 120s;
    """ + proxy + """}
    location ^~ /api/ {
        client_max_body_size 80m;
        proxy_read_timeout 120s;
    """ + proxy + """}
    location ^~ /api/auth/ {
        limit_req zone=melatius_accounts burst=12 nodelay;
        limit_req_status 429;
        client_max_body_size 2m;
    """ + proxy + '}\n' + ''.join(
        '    location ^~ /assets/' + folder + '/ {' + proxy + '}\n'
        for folder in ('uploads', 'published', 'gallery-published')) + ''.join(
        '    location = /data/' + file + ' {' + proxy + '}\n'
        for file in ('site.json', 'site.published.json', 'gallery.published.json')) + ''.join(
        '    location = /' + page + '.html {' + proxy + '}\n' for page in pages)


def live_config(text, position, root):
    # Replace only the historical alias inside the selected TLS site.
    depth = 1
    for brace in re.finditer('[{}]', re.sub(r'#[^\n]*', lambda m: ' ' * len(m[0]), text[position:])):
        depth += 1 if brace.group() == '{' else -1
        if not depth:
            break
    if depth:
        raise RuntimeError('Missing site block end')
    end = position + brace.start()
    body = text[position:end]
    alias = re.escape((root / 'public/data/site.published.json').as_posix())
    body = re.sub(r'location\s+=\s+/data/site\.json\s*\{[^{}]*?\balias\s+' + alias + r'\s*;[^{}]*\}', '', body)
    if re.search(r'location\s+=\s+/data/site\.json\s*\{', body):
        raise RuntimeError('Unexpected site.json route')
    directive = f'include {INCLUDE};'
    if directive not in body:
        body = '\n    ' + directive + '\n' + body
    return text[:position] + body + text[end:]


def service_config(root):
    return f"""{MARK}
[Unit]
Description=Melatius public accounts
After=network.target
[Service]
ExecStart=/usr/bin/python3 -B {root}/server/production.py
DynamicUser=yes
StateDirectory=melatius-accounts
StateDirectoryMode=0700
UMask=0077
Restart=on-failure
RestartSec=3
NoNewPrivileges=yes
PrivateTmp=yes
ProtectSystem=strict
ProtectHome=yes
[Install]
WantedBy=multi-user.target
"""


def account_pages_ready(page, script):
    return ('showManagement' in script and
            ('management-link' in page or
             ('data-settings-nav="account"' in page and 'management-link' in script)))


def check_live(minimum_revision, commit):
    def get(path):
        return run('curl', '--noproxy', '*', '--resolve', 'melatius.love:443:127.0.0.1',
                   '-fsS', '--max-time', '8', 'https://melatius.love/' + path)
    for _ in range(12):
        time.sleep(1)
        try:
            state = json.loads(get('api/state'))
            if (state.get('user', 1) is None and state.get('canEdit') is False
                    and state.get('online') is True and state.get('revision', -1) >= minimum_revision
                    and json.loads(get('data/site.json'))['revision'] == state['revision']
                    and 'albums' in json.loads(get('data/gallery.published.json'))
                    and json.loads(get('api/auth/me')) == {'user': None, 'canManageAccounts': False}
                    and json.loads(get('release.json')) == {'commit': commit}
                    and account_pages_ready(get('account-settings.html'), get('assets/js/auth.js'))
                    and 'login-form' in get('login.html') and get('course-notes.html')):
                return
        except (subprocess.CalledProcessError, ValueError):
            pass
    raise RuntimeError('HTTPS verification failed')


def deploy(commit, source, base=None):
    if os.geteuid() or not re.fullmatch('[a-f0-9]{40}', commit):
        raise RuntimeError('Requires root and a full Git commit ID')
    config, text, position, root = find_site()
    if not (root / '.git').is_dir() or not re.fullmatch('/[a-zA-Z0-9_./-]+', str(root)):
        raise RuntimeError('Unexpected site checkout')
    os.chdir(root)
    def git(*args):
        return run('git', *args)
    if git('status', '--porcelain', '--untracked-files=no'):
        raise RuntimeError('Server checkout has local changes')
    previous = git('rev-parse', 'HEAD')
    if base and previous not in (base, commit):
        raise RuntimeError('Server version differs from release baseline. Reconcile before deploying.')
    if previous != commit:
        git('fetch', '--no-tags', source, 'refs/heads/main')
        git('merge-base', '--is-ancestor', previous, commit)
        git('merge-base', '--is-ancestor', commit, 'FETCH_HEAD')
    live = Path('/var/lib/melatius-accounts/content/data/site.json')
    published = root / 'public/data/site.published.json'
    if not live.exists():
        if INCLUDE.exists() and 'location = /data/site.json' in INCLUDE.read_text():
            raise RuntimeError('Missing live content. Restore a backup before deploying.')
        if previous != commit and git('diff', '--name-only', previous, commit, '--', 'public/data', 'public/assets/published', 'public/assets/gallery-published'):
            raise RuntimeError('First cutover must preserve the existing public snapshot')
    minimum_revision = json.loads((live if live.exists() else published).read_bytes())['revision']
    updated_config = live_config(text, position, root)
    for path in (UNIT, LIMIT, INCLUDE):
        if path.exists() and not path.read_text().startswith(MARK):
            raise RuntimeError(f'Unmanaged configuration: {path}')
    if not UNIT.exists() and Path('/var/lib/melatius-accounts').exists():
        raise RuntimeError('Existing account data needs review')
    backup = Path(tempfile.mkdtemp(prefix='melatius-', dir='/var/backups'))
    print('Backup:', backup, 'Previous:', previous, flush=True)
    (backup / 'commit').write_text(previous)
    files = [config, UNIT, LIMIT, INCLUDE]
    for path in files:
        if path.exists():
            shutil.copy2(path, backup / path.name)
    try:
        if previous != commit:
            git('merge', '--ff-only', commit)
        UNIT.write_text(service_config(root))
        LIMIT.write_text(MARK + '\nlimit_req_zone $binary_remote_addr zone=melatius_accounts:1m rate=3r/s;\n'
                         'limit_req_zone $binary_remote_addr zone=melatius_cc:1m rate=10r/m;\n')
        INCLUDE.parent.mkdir(exist_ok=True)
        INCLUDE.write_text(proxy_config(commit))
        if updated_config != text:
            config.write_text(updated_config)
        run('nginx', '-t')
        run('systemctl', 'daemon-reload')
        run('systemctl', 'restart', SERVICE)
        run('systemctl', 'reload', 'nginx')
        check_live(minimum_revision, commit)
        run('systemctl', 'enable', SERVICE)
    except BaseException:
        print('Rolling back to', previous, flush=True)
        if not (backup / UNIT.name).exists() and UNIT.exists():
            subprocess.run(['systemctl', 'disable', '--now', SERVICE])
        for path in files:
            saved = backup / path.name
            if saved.exists():
                shutil.copy2(saved, path)
            else:
                path.unlink(missing_ok=True)
        if previous != commit and git('rev-parse', 'HEAD') == commit:
            git('reset', '--keep', previous)
        run('systemctl', 'daemon-reload')
        if UNIT.exists():
            run('systemctl', 'restart', SERVICE)
        run('nginx', '-t')
        run('systemctl', 'reload', 'nginx')
        raise
    print('Published and verified:', commit)


if __name__ == '__main__':
    if zipfile.is_zipfile(sys.argv[0]):
        with zipfile.ZipFile(sys.argv[0]) as archive, tempfile.TemporaryDirectory() as temp:
            bundle = archive.extract('main.bundle', temp)
            base = archive.read('base').decode().strip() if 'base' in archive.namelist() else None
            deploy(archive.read('commit').decode().strip(), bundle, base)
    else:
        deploy(sys.argv[1], REPO)
