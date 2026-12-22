"""On-demand inventory of managed content. Never return an absolute path or a file body."""
from collections import defaultdict
from contextlib import contextmanager
from contextvars import ContextVar
import re
import shutil


FOLDERS = {'assets/uploads': 'assets/uploads', 'api/draft-assets': '.local/uploads',
           'api/gallery-assets': '.local/gallery-uploads'}
SECTIONS = {'profile': '主页资料', 'news': 'News', 'updates': 'Updates', 'explore': '探索广场',
            'blogAppearance': '博客资料', 'blogArticles': '博客文章', 'blogGallery': '画廊',
            'courseNotes': '课程笔记', 'foodShops': '美食地图', 'cc': 'CC'}
LARGE = 5 * 1024**2
_created = ContextVar('new_uploads', default=None)


@contextmanager
def track_uploads():
    files = set()
    token = _created.set(files)
    try:
        yield files
    finally:
        _created.reset(token)


def created(url):
    files = _created.get()
    if files is not None:
        files.add(url)


def references(value):
    if isinstance(value, list):
        for item in value:
            yield from references(item)
    elif isinstance(value, dict):
        if isinstance(value.get('path'), str):
            yield value['path'], value.get('name')
        # A published thumbnail imported during initial installation lives beside the original.
        thumbnail = value.get('thumbnail')
        if isinstance(thumbnail, str) and thumbnail.startswith('assets/gallery-published/'):
            yield 'api/gallery-assets/' + thumbnail.rsplit('/', 1)[-1], '相册缩略图'
        for item in value.values():
            yield from references(item)


def plain_folder(folder):
    return folder.is_dir() and not folder.is_symlink() and not getattr(folder, 'is_junction', lambda: False)()


def files_in(folder):
    if plain_folder(folder):
        for path in folder.iterdir():
            if not path.is_symlink() and path.is_file():
                yield path


def report(store, accounts, owners, online):
    disk = shutil.disk_usage(store.root)
    with store.lock:
        site, drafts = store.read()
        metadata = sum(p.stat().st_size for p in (store.public, store.private) if p.is_file())
    refs = defaultdict(set)
    names = {}
    for source in (site, drafts):
        for key, label in SECTIONS.items():
            for url, name in references(source.get(key)):
                refs[url].add(label)
                if isinstance(name, str) and name:
                    names[url] = name

    totals = dict.fromkeys(SECTIONS.values(), 0)
    users = {user['id']: user for user in accounts}
    totals['社交头像'] = sum(user['bytes'] for user in accounts)
    unknown = 0
    large, unused = [], []
    for prefix, folder in FOLDERS.items():
        for path in files_in(store.root / folder):
            if not re.fullmatch(r'[a-f0-9]{64}\.(?:png|jpg|webp|pdf|bin)', path.name):
                continue
            url = prefix + '/' + path.name
            size = path.stat().st_size
            labels = refs.get(url, set())
            label = ('跨板块共用' if len(labels) > 1 else next(iter(labels), '未引用附件'))
            totals[label] = totals.get(label, 0) + size
            user = users.get(owners.get(url))
            if user:
                user['bytes'] += size
            else:
                unknown += size
            if not labels or size >= LARGE:
                item = dict(name=names.get(url) or path.name[:12] + '…' + path.suffix,
                            section=label, bytes=size, modified=int(path.stat().st_mtime))
                if not labels:
                    unused.append(item)
                if size >= LARGE:
                    large.append(item)

    private = store.root / '.local'
    totals['画廊预览缓存'] = sum(p.stat().st_size for p in files_in(private / 'gallery-previews'))
    totals['正文与记录'] = metadata
    backups = private / 'backups'
    totals['内容备份'] = 0
    if plain_folder(backups):
        for directory in backups.iterdir():
            totals['内容备份'] += sum(p.stat().st_size for p in files_in(directory))
    for items in (large, unused):
        items.sort(key=lambda item: -item['bytes'])
    return dict(online=online, disk=dict(total=disk.total, free=disk.free, used=disk.used),
                sections=totals, users=accounts, unassigned=unknown, large=large, unused=unused,
                largeThreshold=LARGE)
