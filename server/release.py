"""Local release driver. Only 'publish' may commit/push. Cloud Assistant runs the package."""
import argparse
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import time
from urllib.request import urlopen
import zipfile

ROOT = Path(__file__).resolve().parents[1]
INITIAL = '97b21f0c7ce6427f12d977bf2c65e70b3edcd36c'
SITE = 'https://melatius.love/'
EXPLORE = ('src/explore/', 'public/assets/js/site-pages.js', 'public/assets/js/navigation.js',
           'public/assets/js/file-store.js', 'public/assets/css/navigation.css',
           'public/assets/css/typography.css')
PAGES = ('explore', 'concepts', 'guaban-read', 'food-map', 'food-map-darongcheng', 'food-map-wudaokou')
OUTPUTS = {'public/' + page + '.html' for page in PAGES} | {
    'public/explore/' + name for name in ('app.js', 'app.js.LEGAL.txt', 'style.css', 'header.css', 'food-map-fonts.css')}
BLOCKED = ('.local/', 'data/', 'assets/uploads/', 'public/assets/uploads/', 'public/assets/published/',
           'public/assets/gallery-published/', 'public/data/site.', 'public/data/gallery.published.',
           'public/demos/', 'public/release.json')
REF = re.compile(rb'''(?P<quote>["'])(?P<url>/?(?:assets/(?:js|css)/|explore/)?[\w.-]+\.(?:css|js))'''
                 rb'''(?:\?v=[\w.-]+)?(?P=quote)''')


def run(root, *cmd, data=None):
    env = dict(os.environ, GIT_TERMINAL_PROMPT='0', PYTHONUTF8='1')
    return subprocess.run(cmd, cwd=root, input=data, env=env, stdout=subprocess.PIPE, check=True).stdout


def git(root, *args, data=None):
    return run(root, 'git', '-c', 'core.safecrlf=false', *args, data=data).decode('utf-8').strip()


def paths(root, *args):
    return set(git(root, *args, '-z').split('\0')) - {''}


def changes(root, base):
    return paths(root, 'diff', '--no-renames', '--cached', '--name-only', base)


def protected(path):
    name = path.lower()
    return (name.startswith(BLOCKED) or '.local' in name.split('/') or
            Path(name).name.startswith('.env') or name.endswith(('.sqlite3', '.db', '.pem', '.key', '.pyz', '.bundle')))


def guard(files):
    blocked = sorted(filter(protected, files))
    if blocked:
        raise ValueError('发布中含受保护内容，请从提交范围移出：' + ', '.join(blocked))


def modules(files):
    rules = [('登录与账号', 'auth|account|login|register'), ('共享导航', 'navigation|site-pages'),
             ('课程笔记', 'course'), ('探索广场', 'explore|food-map|guaban-read|concepts'),
             ('个人博客', 'blog'), ('首页和动态', 'index.html|news|updates|profile|about'),
             ('服务与数据', 'file-store|production|online_store|server.py'),
             ('发布工具', 'release|deploy_ecs'), ('文档', r'\.md$'), ('测试', '^tests/')]
    return [label for label, pattern in rules if any(re.search(pattern, p) for p in files)]


def describe(label, files):
    print(f'\n{label}（{len(files)}）', '、'.join(modules(files)))
    for name in sorted(files):
        print('  ' + ('[禁止发布] ' if protected(name) else '') + name)


def preview(root, label, *args):
    files = paths(root, 'diff', '--name-only', '--no-renames', *args)
    if not files:
        describe(label, files)
        return
    # Compare both sides of every changed HTML line, retaining all non-version edits.
    patch = run(root, 'git', '-c', 'core.safecrlf=false', 'diff', '--no-color', '--no-renames',
                '--unified=0', *args, '--', 'public/*.html')
    versions = set()
    for part in patch.split(b'diff --git ')[1:]:
        lines = part.splitlines()
        match = re.fullmatch(rb'a/(public/[^/]+\.html) b/\1', lines[0])
        if not match:
            continue
        def side(prefix):
            return [re.sub(rb'\?v=[\w.-]+', b'?v=', line[1:]) for line in lines
                    if line.startswith(prefix) and not line.startswith(prefix * 3)]
        if side(b'+') and side(b'+') == side(b'-'):
            versions.add(match[1].decode())
    describe(label, files - versions)
    if versions:
        print(f'  另有 {len(versions)} 个 HTML 仅更新版本号：', '、'.join(sorted(versions)))


def digest(data):
    return hashlib.sha256(data).hexdigest()


def refresh(root, files):
    """Refresh dependencies first, then let the explore builder generate its own HTML."""
    public = root / 'public'
    dirty = set(files)
    touched = set()

    def rewrite(path):
        before = path.read_bytes()

        def replace(match):
            url = match['url'].decode()
            relative = url.lstrip('/')
            if '/' not in relative and path.suffix == '.js':
                return match[0]
            target = (public if '/' in relative or url.startswith('/') else path.parent) / relative
            key = target.relative_to(root).as_posix()
            if key not in dirty:
                return match[0]
            if not target.is_file():
                raise ValueError(f'{path.name} 仍引用已删除的 {key}')
            tag = digest(target.read_bytes())[:12].encode()
            return match['quote'] + match['url'] + b'?v=' + tag + match['quote']

        after = REF.sub(replace, before)
        if after != before:
            path.write_bytes(after)
            key = path.relative_to(root).as_posix()
            dirty.add(key)
            touched.add(key)
        return after != before

    dependencies = [*(public / 'assets/css').glob('*.css'), *(public / 'assets/js').glob('*.js')]
    for _ in range(len(dependencies) + 1):
        modified = [path for path in dependencies if rewrite(path)]
        if not modified:
            break
    else:
        raise ValueError('资源版本引用存在循环')
    if any(p.startswith(EXPLORE) for p in dirty):
        npm = shutil.which('npm.cmd' if os.name == 'nt' else 'npm')
        if not npm:
            raise ValueError('缺少 npm，无法构建探索广场')
        print('按锁文件安装依赖并构建探索广场', flush=True)
        run(root, npm, 'ci', '--prefix', 'src/explore', '--prefer-offline', '--no-audit', '--no-fund')
        run(root, npm, 'run', 'build', '--prefix', 'src/explore')
        touched.update(OUTPUTS)
    elif dirty & OUTPUTS:
        raise ValueError('检测到仅修改探索构建产物，请一并选入对应源码')
    for html in public.glob('*.html'):
        if html.relative_to(root).as_posix() not in OUTPUTS:
            rewrite(html)
    return touched


def validate(root, files):
    tests = []
    for path in sorted(files):
        if path.startswith('public/') and path.endswith('.js') and (root / path).is_file():
            run(root, 'node', '--check', path)
            tests.append('node --check ' + path)
    code = any(p.startswith(('server/', 'tests/', 'public/', 'src/')) for p in files)
    if code:
        for test in sorted((root / 'tests').glob('test_*.cjs')):
            run(root, 'node', str(test))
            tests.append(test.name)
        run(root, sys.executable, '-B', '-m', 'unittest', 'discover', '-s', 'tests')
        tests.append('Python unittest')
    return tests


def prepare(root, base, folder):
    head = git(root, 'rev-parse', 'HEAD')
    tree = git(root, 'write-tree')
    git(root, 'merge-base', '--is-ancestor', base, head)
    files = changes(root, base)
    guard(files | paths(root, 'log', '--format=', '--name-only', '--no-renames', base + '..' + head))
    if not files:
        raise ValueError('没有待发布内容。尚未提交的改动需先用 git add 逐项选入。')
    # A shared object store lets the snapshot use the index tree, even before a commit.
    git(root, 'clone', '--quiet', '--shared', '--no-checkout', str(root), str(folder))
    git(folder, 'config', 'core.autocrlf', 'false')
    git(folder, 'read-tree', '--reset', '-u', tree)
    if b'/release.json' not in (folder / 'server/deploy_ecs.py').read_bytes():
        raise ValueError('请先选入支持公网版本验证的 server/deploy_ecs.py')
    touched = refresh(folder, files)
    if touched:
        git(folder, 'add', '--', *sorted(touched))
    generated = changes(folder, tree)
    staged = changes(folder, base)
    guard(staged)
    if not staged:
        raise ValueError('构建后没有实际差异')
    patch = run(folder, 'git', 'diff', '--binary', '--cached', tree)
    describe('构建和版本号自动更新', generated)
    tests = validate(folder, staged)
    if git(folder, 'diff', '--name-only'):
        raise ValueError('测试修改了待发布文件')
    return dict(head=head, tree=tree, patch=patch, generated=generated, expected=git(folder, 'write-tree'),
                files=sorted(staged), tests=tests, modules=modules(staged))


def integrate(root, plan, title):
    if git(root, 'rev-parse', 'HEAD') != plan['head'] or git(root, 'write-tree') != plan['tree']:
        raise ValueError('检查期间提交或暂存区已变化，请重新预检')
    if plan['patch']:
        conflicts = plan['generated'] & paths(root, 'diff', '--name-only', '--no-renames')
        if conflicts:
            raise ValueError('自动更新会碰到未暂存修改：' + ', '.join(sorted(conflicts)))
        # --index refuses files with unstaged edits, including simultaneous editor changes.
        git(root, 'apply', '--index', '--whitespace=nowarn', '-', data=plan['patch'])
    if git(root, 'write-tree') != plan['expected']:
        raise ValueError('暂存内容与验证过的版本不一致，停止推送')
    if git(root, 'rev-parse', 'HEAD^{tree}') != plan['expected']:
        git(root, 'commit', '-m', title)
    commit = git(root, 'rev-parse', 'HEAD')
    if git(root, 'rev-parse', commit + '^{tree}') != plan['expected']:
        raise ValueError('提交内容发生变化，停止推送')
    return commit


def package(root, base, commit, dest):
    if git(root, 'rev-parse', 'refs/heads/main') != commit:
        raise ValueError('main 已变化，请重新预检')
    with tempfile.TemporaryDirectory() as tmp:
        bundle = Path(tmp) / 'main.bundle'
        git(root, 'bundle', 'create', str(bundle), 'refs/heads/main', '^' + base)
        git(root, 'bundle', 'verify', str(bundle))
        if git(root, 'bundle', 'list-heads', str(bundle)) != commit + ' refs/heads/main':
            raise ValueError('增量包版本与已验证版本不同')
        with zipfile.ZipFile(dest, 'w', compression=zipfile.ZIP_DEFLATED) as archive:
            archive.writestr('__main__.py', run(root, 'git', 'show', commit + ':server/deploy_ecs.py'))
            archive.writestr('commit', commit)
            archive.writestr('base', base)
            archive.write(bundle, 'main.bundle')
    return digest(dest.read_bytes())


def now():
    return datetime.now(timezone.utc).astimezone().isoformat(timespec='seconds')


def write_json(path, record):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix('.tmp')
    tmp.write_text(json.dumps(record, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    tmp.replace(path)


def read_json(path):
    return json.loads(path.read_bytes())


def get(path):
    with urlopen(SITE + path, timeout=15) as response:
        if not response.url.startswith(SITE):
            raise ValueError('站点发生意外重定向')
        return response.read()


def verify(root, commit, files, fetch=get):
    def live(path):
        return fetch(path + '?check=' + commit + '-' + str(time.time_ns()))

    if json.loads(live('release.json')) != {'commit': commit}:
        raise ValueError('公网版本与本次提交不一致')
    state = json.loads(live('api/state'))
    if (state.get('online') is not True or state.get('user', 1) is not None or
            state.get('canEdit') is not False or 'blogGallery' in state):
        raise ValueError('匿名访问检查失败')
    targets = {'public/index.html', 'public/login.html', 'public/course-notes.html'}
    targets.update(p for p in files if p.startswith(('public/assets/js/', 'public/assets/css/', 'public/explore/'))
                   and p.endswith(('.js', '.css')))
    tracked = paths(root, 'ls-tree', '-r', '--name-only', commit)
    for path in sorted(targets & tracked):
        if live(path[7:]) != run(root, 'git', 'show', commit + ':' + path):
            raise ValueError('公网文件与提交不一致：' + path)
    return sorted(targets & tracked)


def send(root, directory, record):
    commit = record['commit']
    artifact = directory / (commit + '.pyz')
    if digest(artifact.read_bytes()) != record['sha256']:
        raise ValueError('发布包校验失败')
    if record['status'] == '待推送':
        if git(root, 'remote', 'get-url', '--push', 'origin').removesuffix('.git') not in (
                'https://github.com/melon-art/homepage', 'git@github.com:melon-art/homepage'):
            raise ValueError('origin 不是本站的 GitHub 仓库')
        git(root, 'push', 'origin', commit + ':refs/heads/main')
        record.update(status='待云助手部署和公网验证', pushed=now())
        write_json(directory / 'pending.json', record)
    print('请通过已登录的阿里云云助手将此包上传到 /var/tmp/，以 root 运行。')
    print(artifact)
    print(f"cd /var/tmp && echo '{record['sha256']}  {artifact.name}' | sha256sum -c - && python3 {artifact.name}")
    print('云助手返回成功后运行 python server/release.py verify')


def finish(root, directory, record, fetch=get):
    commit = record['commit']
    if record['status'] == '待推送':
        raise ValueError('尚未确认推送，请先执行 resume')
    checked = verify(root, commit, record['files'], fetch)
    record.update(status='已上线', verified=now(), checked=checked)
    write_json(directory / (commit + '.json'), record)
    write_json(directory / 'latest.json', record)
    (directory / 'pending.json').unlink()
    print('已通过正式站验证', commit, record['title'], record['verified'])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', nargs='?', default='plan',
                        choices=('plan', 'check', 'publish', 'resume', 'verify', 'history'))
    parser.add_argument('-m', '--message', help='本次发布功能摘要')
    args = parser.parse_args()
    directory = ROOT / '.local/releases'
    latest = directory / 'latest.json'
    pending = directory / 'pending.json'
    base = read_json(latest)['commit'] if latest.exists() else INITIAL
    if not re.fullmatch('[a-f0-9]{40}', base):
        raise ValueError('无效的发布基线')
    print('上次验证的 ECS 版本', base)
    if pending.exists():
        record = read_json(pending)
        print(record['status'], record['commit'], record['title'])
    if args.action == 'history':
        reports = [read_json(p) for p in directory.glob('*.json') if re.fullmatch('[a-f0-9]{40}', p.stem)]
        for row in sorted(reports, key=lambda item: item['verified'], reverse=True):
            print(row['verified'], row['commit'][:12], row['title'], '、'.join(row['modules']))
        return
    if args.action == 'plan':
        preview(ROOT, '已提交、尚未验证上线', base, 'HEAD')
        preview(ROOT, '暂存区已选', '--cached', 'HEAD')
        preview(ROOT, '未暂存，本次不带入')
        describe('未跟踪，本次不带入', paths(ROOT, 'ls-files', '--others', '--exclude-standard',
                                            '--directory', '--no-empty-directory'))
        return
    if args.action in ('resume', 'verify'):
        if not pending.exists():
            raise ValueError('当前没有待部署的发布包')
        if args.action == 'resume':
            send(ROOT, directory, record)
        else:
            finish(ROOT, directory, record)
        return
    if args.action == 'publish':
        if pending.exists():
            raise ValueError('请先完成上一版的 resume 或 verify')
        if not (args.message or '').strip() or git(ROOT, 'branch', '--show-current') != 'main':
            raise ValueError('请在 main 分支提供 -m 功能摘要')
    describe('本次选定', changes(ROOT, base))
    with tempfile.TemporaryDirectory(prefix='melatius-check-') as tmp:
        plan = prepare(ROOT, base, Path(tmp) / 'checkout')
    if args.action == 'check':
        print('预检通过，未提交、推送或部署。')
        return
    commit = integrate(ROOT, plan, args.message)
    directory.mkdir(parents=True, exist_ok=True)
    sha = package(ROOT, base, commit, directory / (commit + '.pyz'))
    record = dict(base=base, commit=commit, title=args.message, created=now(), status='待推送',
                  sha256=sha, files=plan['files'], modules=plan['modules'], tests=plan['tests'])
    write_json(pending, record)
    send(ROOT, directory, record)


if __name__ == '__main__':
    try:
        main()
    except (ValueError, OSError, subprocess.CalledProcessError) as exc:
        print('操作未完成：', exc, file=sys.stderr)
        sys.exit(1)
