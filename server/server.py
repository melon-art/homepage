"""Local file-backed homepage server. Standard library only; no Git operations."""
import argparse
import base64
import copy
import hashlib
import hmac
import io
import ipaddress
import json
import mimetypes
import os
from pathlib import Path
import re
import secrets
import sqlite3
import tempfile
import threading
import time
from datetime import date
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qsl, unquote, urlsplit
import uuid
import zipfile
try:
    from .auth import AuthStore
    from . import course_cover, course_files, storage_report
    from .export_public import gallery_preview, image_preview
except ImportError:
    from auth import AuthStore
    import course_cover, course_files, storage_report
    from export_public import gallery_preview, image_preview

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_EXPLORE = json.loads((ROOT / 'public/data/explore-defaults.json').read_text(encoding='utf-8'))
LIMITS = dict(name=80, degree=120, englishName=80, school=120, department=120,
              major=120, introduction=10000, introductionZh=10000, noticeZh=10000, noticeEn=10000,
              phone=80, email=254, wechat=300,
              instagram=500, xiaohongshu=500, bilibili=500)
IMAGE_TYPES = {'image/png': '.png', 'image/jpeg': '.jpg', 'image/webp': '.webp'}
BLOG_IMAGE_SIZES = {'cover-small': 720, 'cover': 1440, 'avatar': 480, 'background': 960}
BLOG_IMAGE_ROUTE = re.compile(r'/api/blog/image/(cover-small|cover|avatar|background)/([a-f0-9]{64}\.(?:png|jpg|webp))')
COURSE_SAMPLES = {
    'fall-2025': ('wave', 'lattice', 'orbits', 'tree'),
    'spring-2026': ('bell', 'graph', 'mesh', 'field'),
    'fall-2026': ('rings', 'stack', 'flow', 'signal'),
}
COURSE_FIGURES = {name for group in COURSE_SAMPLES.values() for name in group}
COURSE_FIGURES.update({
    'helix', 'spiral', 'fourier', 'interference', 'lens', 'pendulum', 'coil', 'prism',
    'galaxy', 'globe', 'contour', 'rose', 'lissajous', 'conic', 'polygon', 'fractal',
    'neural', 'circuit', 'database', 'binary', 'histogram', 'scatter', 'honeycomb', 'molecule',
})
COURSE_COLORS = ('pine', 'clay', 'ocean', 'ochre', 'slate', 'moss', 'wine', 'teal')
SECTION_PAGES = {'about': 'home', 'news': 'home', 'hobbies': 'hobbies', 'activities': 'activities', 'food-map': 'activities', 'coursework': 'coursework', 'social': 'social'}
ANCHORS = {'about': {'', 'about-title', 'news-title', 'updates-title'}, 'news': {''}, 'hobbies': {''}, 'activities': {''}, 'food-map': {''}, 'coursework': {''}, 'social': {''}}


class Problem(Exception):
    def __init__(self, message, status=400):
        super().__init__(message)
        self.status = status


def atomic_json(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temporary = tempfile.mkstemp(prefix='.writing-', dir=path.parent)
    try:
        with os.fdopen(fd, 'w', encoding='utf-8', newline='\n') as handle:
            json.dump(value, handle, ensure_ascii=False, indent=2, allow_nan=False)
            handle.write('\n')
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, path)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


def text(value, maximum, label, default=''):
    if value is None:
        value = default
    if not isinstance(value, str) or len(value) > maximum:
        raise Problem(f'{label}格式错误或超过长度限制。')
    return value.strip()


def stamp():
    return time.time_ns() // 1_000_000


def attachments(value):
    if isinstance(value, list):
        for item in value:
            yield from attachments(item)
    elif isinstance(value, dict):
        if isinstance(value.get('path'), str):
            yield value
        for item in value.values():
            yield from attachments(item)


class Store:
    def __init__(self, root):
        self.root = Path(root).resolve()
        self.public = self.root / 'data/site.json'
        self.private = self.root / '.local/drafts.json'
        self.journal = self.root / '.local/transaction.json'
        self.lock = threading.RLock()
        self.private.parent.mkdir(parents=True, exist_ok=True)
        # One writer process per project. The OS releases this lock after a crash.
        self.process_lock = (self.private.parent / 'server.lock').open('a+b')
        self.process_lock.write(b'0')
        self.process_lock.flush()
        self.process_lock.seek(0)
        try:
            if os.name == 'nt':
                import msvcrt
                msvcrt.locking(self.process_lock.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(self.process_lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as error:
            raise RuntimeError('这个项目已有文件服务正在运行，请使用已有窗口。') from error
        if self.journal.exists():
            transaction = self.load(self.journal)
            atomic_json(self.private, transaction['drafts'])
            atomic_json(self.public, transaction['site'])
            self.journal.unlink()
        if not self.public.exists():
            atomic_json(self.public, dict(schemaVersion=1, revision=0, initialized=False,
                                         profileRevision=0, profile={}, news=[], updates=[]))
        self.read()

    @staticmethod
    def load(path):
        try:
            return json.loads(path.read_text(encoding='utf-8-sig'))
        except (ValueError, OSError) as error:
            raise Problem('数据文件无法读取，请检查文件或从 .local/backups 恢复；未覆盖原文件。', 500) from error

    def read(self):
        site = self.load(self.public)
        if not isinstance(site, dict) or site.get('schemaVersion') != 1 or not all(
                isinstance(site.get(key), list) for key in ('news', 'updates')) or not isinstance(site.get('profile'), dict):
            raise Problem('数据文件结构不正确，原文件未被修改。', 500)
        drafts = self.load(self.private) if self.private.exists() else {'updates': []}
        if not isinstance(drafts, dict) or not isinstance(drafts.get('updates'), list):
            raise Problem('草稿文件结构不正确。', 500)
        # Additive compatibility: absent means the original cards; [] means all deleted.
        if 'explore' not in site:
            site['explore'] = copy.deepcopy(DEFAULT_EXPLORE)
        if not isinstance(site['explore'], list) or any(not isinstance(e, dict) for e in site['explore']):
            raise Problem('探索卡牌数据格式不正确，原文件未被修改。', 500)
        blog = site.setdefault('blogAppearance', {'revision': 0, 'avatar': None, 'background': None})
        if not isinstance(blog, dict) or type(blog.get('revision')) is not int:
            raise Problem('博客外观数据格式不正确，原文件未被修改。', 500)
        for content in (site, drafts):
            articles = content.setdefault('blogArticles', [])
            if not isinstance(articles, list) or any(not isinstance(article, dict) for article in articles):
                raise Problem('博客文章数据格式不正确，原文件未被修改。', 500)
        return site, drafts

    def backup(self, site, drafts, prefix='save'):
        target = self.root / '.local/backups' / f'{prefix}-{stamp()}-{uuid.uuid4().hex[:8]}'
        atomic_json(target / 'site.json', site)
        atomic_json(target / 'drafts.json', drafts)
        return target

    def commit(self, site, drafts):
        previous, old_drafts = self.read()
        self.backup(previous, old_drafts)
        site['revision'] = previous['revision'] + 1
        site['initialized'] = True
        # Write-ahead journal permits crash recovery across public/private files.
        atomic_json(self.journal, {'site': site, 'drafts': drafts})
        try:
            atomic_json(self.private, drafts)
            atomic_json(self.public, site)
        except OSError:
            # A normal I/O failure rolls back; a killed process rolls forward on restart.
            atomic_json(self.private, old_drafts)
            atomic_json(self.public, previous)
            self.journal.unlink(missing_ok=True)
            raise Problem('文件保存失败，原数据未更改；当前输入仍保留。', 500)
        self.journal.unlink(missing_ok=True)

    def asset_path(self, url, gallery=False):
        if not isinstance(url, str):
            raise Problem('附件路径无效。')
        folders = {'assets/uploads': 'assets/uploads', 'api/draft-assets': '.local/uploads'}
        if gallery:
            folders = {'api/gallery-assets': '.local/gallery-uploads'}
        prefix, _, filename = url.rpartition('/')
        if prefix not in folders or not re.fullmatch(r'[a-f0-9]{64}\.(?:png|jpg|webp|pdf|bin)', filename):
            raise Problem('附件路径无效。')
        folder = self.root / folders[prefix]
        path = folder / filename
        if not path.resolve().is_relative_to(folder.resolve()) or path.is_symlink():
            raise Problem('附件路径无效。')
        return path

    def gallery_preview_path(self, original):
        if not original.is_file():
            raise Problem('画廊照片不存在。', 404)
        cache = self.root / '.local/gallery-previews'
        preview = cache / (original.name + '.webp')
        if preview.is_file():
            return preview
        try:
            _, content = gallery_preview(original.read_bytes())
            cache.mkdir(parents=True, exist_ok=True)
            with tempfile.NamedTemporaryFile(dir=cache, delete=False) as stream:
                temporary = Path(stream.name)
            try:
                temporary.write_bytes(content)
                temporary.replace(preview)
            finally:
                temporary.unlink(missing_ok=True)
        except (OSError, ValueError, RuntimeError, SyntaxError):
            raise Problem('画廊预览暂不可用。', 404) from None
        return preview

    def blog_image(self, variant, filename):
        url = 'assets/uploads/' + filename
        with self.lock:
            site, _ = self.read()
            if variant.startswith('cover'):
                images = (article.get('cover') for article in site['blogArticles']
                          if article.get('status') == 'published')
            else:
                images = (site['blogAppearance'].get(variant),)
            if not any(image and image.get('path') == url for image in images):
                raise Problem('博客图片未公开。', 404)
            original = self.asset_path(url)
        cache = self.root / '.local/blog-previews' / variant
        preview = cache / (filename + '.webp')
        if preview.is_file():
            return preview.read_bytes()
        try:
            converted = image_preview(original.read_bytes(), BLOG_IMAGE_SIZES[variant])
            cache.mkdir(parents=True, exist_ok=True)
            with tempfile.NamedTemporaryFile(dir=cache, delete=False) as stream:
                temporary = Path(stream.name)
            try:
                temporary.write_bytes(converted)
                temporary.replace(preview)
            finally:
                temporary.unlink(missing_ok=True)
            return converted
        except (OSError, ValueError, RuntimeError, SyntaxError):
            raise Problem('博客图片预览暂不可用。', 404) from None

    def asset(self, value, kind, private=False):
        if value is None:
            return None
        if not isinstance(value, dict):
            raise Problem('附件格式无效。')
        name = re.sub(r'[\x00-\x1f/\\<>:"|?*]', '', text(value.get('name'), 200, '附件名')) or 'attachment'
        limit = {'photo': 1, 'cv': 2, 'image': 5, 'file': 10, 'gallery': 30}[kind] * 1024 * 1024
        mime = value.get('type', '')
        if isinstance(value.get('data'), str):
            match = re.fullmatch(r'data:([^;,]+);base64,([A-Za-z0-9+/]*={0,2})', value['data'])
            if not match or len(match[2]) > (limit + 2) // 3 * 4:
                raise Problem('附件编码无效或大小超限。')
            mime = match[1]
            try:
                content = base64.b64decode(match[2], validate=True)
            except ValueError as error:
                raise Problem('附件编码无效。') from error
        elif 'path' in value and kind != 'gallery':
            if str(value['path']).lower().endswith('.pdf') and kind != 'cv':
                raise Problem('请重新选择要公开的附件。')
            try:
                content = self.asset_path(value['path']).read_bytes()
            except OSError as error:
                raise Problem('原附件不存在，请重新选择文件。') from error
        else:
            raise Problem('附件缺少内容。')
        if not content or len(content) > limit:
            raise Problem('附件为空或大小超限。')
        if kind in ('photo', 'image', 'gallery'):
            valid = ((mime == 'image/png' and content.startswith(b'\x89PNG\r\n\x1a\n')) or
                     (mime == 'image/jpeg' and content.startswith(b'\xff\xd8\xff')) or
                     (mime == 'image/webp' and content.startswith(b'RIFF') and content[8:12] == b'WEBP'))
            if not valid:
                raise Problem('图片仅支持有效的 JPG、PNG、WebP。')
            extension = IMAGE_TYPES[mime]
        elif kind == 'cv':
            if not content.startswith(b'%PDF-'):
                raise Problem('简历必须是 PDF。')
            mime, extension = 'application/pdf', '.pdf'
        else:
            mime, extension = 'application/octet-stream', '.bin'
        return self.write_asset(name, mime, content, extension, kind, private)

    def write_asset(self, name, mime, content, extension, kind='file', private=False):
        filename = hashlib.sha256(content).hexdigest() + extension
        if kind == 'gallery':
            prefix = 'api/gallery-assets'
        else:
            prefix = 'api/draft-assets' if private else 'assets/uploads'
        url = f'{prefix}/{filename}'
        path = self.asset_path(url, gallery=kind == 'gallery')
        path.parent.mkdir(parents=True, exist_ok=True)
        if not path.exists():
            fd, temporary = tempfile.mkstemp(prefix='.upload-', dir=path.parent)
            try:
                with os.fdopen(fd, 'wb') as handle:
                    handle.write(content)
                    handle.flush()
                    os.fsync(handle.fileno())
                os.replace(temporary, path)
                storage_report.created(url)
            finally:
                if os.path.exists(temporary):
                    os.unlink(temporary)
        return dict(name=name, path=url, type=mime, size=len(content))

    def blog_picture(self, value):
        if value is None:
            return None
        crop = value.get('crop', {}) if isinstance(value, dict) else None
        if not isinstance(crop, dict):
            raise Problem('博客图片裁切参数无效。')
        bounds = {'x': (50, 0, 100), 'y': (50, 0, 100), 'zoom': (100, 100, 300)}
        framing = {}
        for key, (default, minimum, maximum) in bounds.items():
            position = crop.get(key, default)
            if type(position) is not int or not minimum <= position <= maximum:
                raise Problem('博客图片裁切参数超出范围。')
            framing[key] = position
        return {**self.asset(value, 'image'), 'crop': framing}

    def profile(self, value):
        if not isinstance(value, dict):
            raise Problem('个人资料格式无效。')
        result = {key: text(value.get(key), maximum, key) for key, maximum in LIMITS.items()}
        for key in ('introduction', 'introductionZh'):
            runs_key = key + 'Runs'
            runs = value.get(runs_key) or []
            if not isinstance(runs, list) or len(runs) > 10000:
                raise Problem('About格式无效。')
            result[runs_key] = []
            for run in runs:
                if not isinstance(run, dict) or not isinstance(run.get('text'), str):
                    raise Problem('About格式无效。')
                item = {'text': run['text']}
                if run.get('bold'):
                    item['bold'] = True
                if re.fullmatch(r'#[0-9a-fA-F]{6}', str(run.get('color', ''))):
                    item['color'] = run['color']
                result[runs_key].append(item)
            if runs and ''.join(run['text'] for run in runs) != result[key]:
                result[runs_key] = []
        result['photo'] = self.asset(value.get('photo'), 'photo')
        result['cv'] = self.asset(value.get('cv'), 'cv')
        return result

    def entry(self, value, collection, previous=None, migrating=False):
        if not isinstance(value, dict):
            raise Problem('记录格式无效。')
        identifier = value.get('id') or str(uuid.uuid4())
        if not isinstance(identifier, str) or not re.fullmatch(r'[A-Za-z0-9_-]{1,100}', identifier):
            raise Problem('记录编号无效。')
        day = value.get('date')
        try:
            if not re.fullmatch(r'\d{4}-\d{2}-\d{2}', day or '') or date.fromisoformat(day).isoformat() != day:
                raise ValueError()
        except (ValueError, TypeError) as error:
            raise Problem('请选择有效日期。') from error
        result = dict(id=identifier, date=day, body=text(value.get('body'), 2000 if collection == 'news' else 500, '正文'))
        if collection == 'updates':
            if not '1900-01-01' <= day <= '2100-12-31':
                raise Problem('更新日期应在1900—2100年之间。')
            for key in ('sectionId', 'pageId', 'anchorId'):
                result[key] = text(value.get(key), 100, key)
            result['status'] = value.get('status')
            result['imageAlt'] = text(value.get('imageAlt'), 160, '图片说明')
            if result['status'] not in ('draft', 'published'):
                raise Problem('更新状态无效。')
            if result['status'] == 'published' and (not result['body'] or
                    SECTION_PAGES.get(result['pageId']) != result['sectionId'] or
                    result['anchorId'] not in ANCHORS.get(result['pageId'], set())):
                raise Problem('展示更新需要正文和已建立的站内目标。')
        elif not result['body']:
            raise Problem('请填写新闻正文。')
        private = collection == 'updates' and result['status'] == 'draft'
        result['image'] = self.asset(value.get('image'), 'image', private)
        if collection == 'news':
            result['file'] = self.asset(value.get('file'), 'file')
        for key in ('createdAt', 'updatedAt'):
            original = (previous or value).get(key)
            if migrating and original is not None and (not isinstance(original, (int, float)) or original < 0):
                raise Problem('记录时间无效。')
        result['createdAt'] = (previous or value).get('createdAt') or stamp()
        result['updatedAt'] = (value.get('updatedAt') or result['createdAt']) if migrating else max(stamp(), (previous or {}).get('updatedAt', 0) + 1)
        return result

    def state(self, editor=False):
        with self.lock:
            site, drafts = self.read()
            result = copy.deepcopy(site)
            if editor:
                result['updates'] += drafts['updates']
                result['blogArticles'] += drafts['blogArticles']
            else:
                result.pop('blogGallery', None)
            return result

    def save_cc(self, site, payload):
        previous = site.get('cc', {})
        revision = previous.get('revision', 0)
        if type(payload.get('expected')) is not int or payload['expected'] != revision:
            raise Problem('CC 已在其他窗口更新。请先保留输入，重新打开编辑器后再修改。', 409)
        if not any(item['id'] == 'concepts' for item in site['explore']):
            raise Problem('CC 板块已移除。', 409)
        value = payload.get('value')
        if not isinstance(value, dict) or not all(isinstance(value.get(k), list) for k in ('notes', 'photos')):
            raise Problem('请同时提交 CC 文字和照片。')
        result = {'revision': revision + 1, 'notes': [], 'photos': []}
        # Samples stay in the bundled catalog. Only explicit references survive a save.
        for kind, count in [('notes', 9), ('photos', 14)]:
            old = previous.get(kind, [])
            samples = set(range(count)) if not previous else {row['sample'] for row in old if 'sample' in row}
            kept = set()
            for row in value[kind]:
                if not isinstance(row, dict):
                    raise Problem('CC 内容格式无效。')
                if 'sample' in row:
                    index = row['sample']
                    if type(index) is not int or index not in samples:
                        raise Problem('示例内容无效或重复。')
                    samples.remove(index)
                    entry = {'sample': index}
                elif kind == 'notes':
                    body = text(row.get('text'), 10000, '文字')
                    if not body:
                        raise Problem('文字不能为空。')
                    entry = {'text': body}
                elif 'keep' in row:
                    index = row['keep']
                    if (type(index) is not int or not 0 <= index < len(old)
                            or index in kept or 'image' not in old[index]):
                        raise Problem('照片不存在或重复，请刷新后重试。', 409)
                    kept.add(index)
                    entry = dict(old[index])
                else:
                    photo = row.get('image')
                    if not isinstance(photo, dict) or not isinstance(photo.get('data'), str):
                        raise Problem('请选择要上传的照片。')
                    image = self.asset(photo, 'image')
                    try:
                        preview = image_preview(self.asset_path(image['path']).read_bytes(), 960, quality=84)
                    except (OSError, ValueError, RuntimeError, SyntaxError) as error:
                        raise Problem('无法处理照片，请检查图片格式和图片处理依赖。') from error
                    entry = {'image': image, 'preview': self.write_asset(
                        'cc-preview.webp', 'image/webp', preview, '.webp', 'image')}
                if kind == 'photos':
                    entry['alt'] = text(row.get('alt'), 160, '图片说明')
                result[kind].append(entry)
        site['cc'] = result

    def save_food_shop(self, site, payload):
        value = payload.get('value')
        if not isinstance(value, dict) or value.get('id') not in (
                'gulunuannuan', 'laicai', 'huhucha', 'moji', 'qianye',
                'niaotun', 'amoo', 'mudboots', 'ropamu', 'oeat'):
            raise Problem('请选择已有的大融城餐厅。')
        shops = site.setdefault('foodShops', {})
        previous = shops.get(value['id'], {})
        revision = previous.get('revision', 0)
        if type(payload.get('expected')) is not int or payload['expected'] != revision:
            raise Problem('这家餐厅已在其他窗口更新，请保留输入并刷新后重试。', 409)
        entry = {'revision': revision + 1}
        for key, limit, label in [('name', 40, '店名'), ('location', 100, '位置'), ('cuisine', 24, '种类'),
                                  ('review', 100, '一句话评价'), ('reason', 500, '推荐理由')]:
            entry[key] = text(value.get(key), limit, label)
            if not entry[key]:
                raise Problem(f'请填写{label}。')
        dishes = value.get('dishes')
        if not isinstance(dishes, list) or len(dishes) not in (3, 4):
            raise Problem('请填写三至四道推荐菜。')
        entry['dishes'] = [text(dish, 40, '推荐菜') for dish in dishes]
        if not all(entry['dishes']) or len(set(entry['dishes'])) != len(dishes):
            raise Problem('推荐菜不能为空或重复。')
        if 'image' in value:
            photo = value['image']
            if not isinstance(photo, dict) or not isinstance(photo.get('data'), str):
                raise Problem('请重新选择照片。')
            image = self.asset(photo, 'image')
            try:
                preview = image_preview(self.asset_path(image['path']).read_bytes(), 640)
            except (OSError, ValueError, RuntimeError, SyntaxError) as error:
                raise Problem('无法处理照片，请更换有效图片或检查图片处理依赖。') from error
            entry['image'] = image
            entry['preview'] = self.write_asset('preview.webp', 'image/webp', preview, '.webp', 'image')
        elif previous.get('image'):
            entry.update(image=previous['image'], preview=previous['preview'])
        shops[value['id']] = entry

    def save_course(self, site, payload, prepared=None):
        # Store overrides and additions only. Never seed demo notes into the site file.
        catalog = site.setdefault('courseNotes', {'revision': 0, 'courses': []})
        if type(payload.get('expected')) is not int or payload['expected'] != catalog['revision']:
            raise Problem('课程目录已更新，请保留输入并刷新后重试。', 409)
        value = payload.get('value')
        if not isinstance(value, dict):
            raise Problem('科目格式无效。')
        term = text(value.get('termId'), 20, '学期')
        if term not in COURSE_SAMPLES:
            raise Problem('请选择已有学期。')
        identifier = text(value.get('id'), 64, '科目编号')
        courses = catalog['courses']
        previous = next((c for c in courses if c['id'] == identifier), None)
        if previous and previous['termId'] != term:
            raise Problem('原科目学期不能改变。')
        sample = identifier in {'sample-' + f for f in COURSE_SAMPLES[term]}
        if identifier in catalog.get('deletedSamples', []) or (identifier and not previous and not sample):
            raise Problem('原科目不存在，请重新打开课程目录。', 409)
        if value.get('action') in ('add-file', 'remove-file'):
            if not identifier:
                raise Problem('请选择已有课程。')
            if not previous:
                # A page-only sample needs a persistent record before it can own files.
                if not sample or value['action'] != 'add-file':
                    raise Problem('原科目不存在。', 409)
                fields = ('termId', 'id', 'title', 'english', 'color', 'figure', 'variant')
                self.save_course(site, dict(expected=payload['expected'], value={k: value.get(k) for k in fields}))
                previous = courses[-1]
            else:
                catalog['revision'] += 1
            files = previous.setdefault('files', [])
            if value['action'] == 'remove-file':
                item = next((f for f in files if f['id'] == value.get('fileId')), None)
                if not item:
                    raise Problem('这份资料已移除，请刷新页面。', 409)
                files.remove(item)
                return
            title = text(value.get('fileTitle'), 200, '资料名称')
            if not title or '\n' in title or '\r' in title:
                raise Problem('请填写单行资料名称。')
            if any(f['title'] == title for f in files):
                raise Problem('已有同名文件，请换一个资料名称。')
            name, mime, data, pdf = prepared
            extension = IMAGE_TYPES.get(mime, '.pdf' if mime == 'application/pdf' else '.bin')
            original = self.write_asset(name, mime, data, extension)
            item = dict(id=uuid.uuid4().hex, title=title, file=original)
            if pdf:
                item['preview'] = self.write_asset('preview.pdf', 'application/pdf', pdf, '.pdf')
            files.append(item)
            return
        if 'action' in value:
            if value['action'] != 'delete' or not identifier or set(value) != {'id', 'termId', 'action'}:
                raise Problem('删除科目请求无效。')
            if previous:
                courses.remove(previous)
            if sample:
                # Samples also exist in the static page, even without a saved override.
                catalog.setdefault('deletedSamples', []).append(identifier)
            catalog['revision'] += 1
            return
        title = text(value.get('title'), 32, '科目标题')
        english = text(value.get('english'), 100, '英文名')
        if not title or not english:
            raise Problem('请填写科目标题和英文名。')
        # Cover-only edits omit these fields. An explicit empty string clears them.
        existing = previous or {}
        overview = text(value.get('overview', existing.get('overview')), 5000, '课程概述')
        materials = text(value.get('materials', existing.get('materials')), 5000, '包含的资料')
        figure, color, variant = value.get('figure'), value.get('color'), value.get('variant', 0)
        if (not isinstance(figure, str) or figure not in COURSE_FIGURES or color not in COURSE_COLORS
                or type(variant) is not int or not 0 <= variant <= 9999):
            raise Problem('书封样式无效，请重新生成。')
        lines = value.get('lineArt', existing.get('lineArt'))
        if lines is not None:
            if not isinstance(lines, dict):
                raise Problem('线稿参数格式无效。')
            angle, density, overlay = (lines.get(key) for key in ('angle', 'density', 'overlay'))
            if (type(angle) is not int or not -180 <= angle <= 180
                    or type(density) is not int or density not in (1, 2, 3)
                    or not isinstance(overlay, str) or (overlay and overlay not in COURSE_FIGURES)):
                raise Problem('线稿参数无效，请重新生成。')
            lines = dict(angle=angle, density=density, overlay=overlay)
        image = None
        if value.get('keepImage') is True:
            if not previous or not previous.get('image'):
                raise Problem('原插图不存在，请重新生成。', 409)
            image = previous['image']
        elif value.get('image') is not None:
            data = value['image']
            if not isinstance(data, str) or not data.startswith('data:image/webp;base64,'):
                raise Problem('请使用生成器提供的插图。')
            image = self.asset({'name': 'course-cover.webp', 'data': data}, 'image')
        entry = dict(id=identifier or uuid.uuid4().hex, termId=term, title=title, english=english,
                     figure=figure, color=color, variant=variant, image=image,
                     overview=overview, materials=materials)
        if 'files' in existing:
            entry['files'] = existing['files']
        if lines is not None:
            entry['lineArt'] = lines
        if previous:
            courses[courses.index(previous)] = entry
        else:
            courses.append(entry)
        catalog['revision'] += 1

    def save_gallery(self, site, payload):
        gallery = site.setdefault('blogGallery', {'revision': 0, 'albums': [], 'photos': [], 'imported': []})
        if payload.get('expected') != gallery['revision']:
            raise Problem('画廊已在另一个页面修改，请刷新后重试。', 409)
        action = payload.get('action')
        value = payload.get('value')
        if not isinstance(value, dict):
            raise Problem('画廊记录格式无效。')
        identifier = value.get('id')
        if not isinstance(identifier, str) or not re.fullmatch(r'[a-z0-9-]{1,64}', identifier):
            raise Problem('画廊记录编号无效。')
        albums, photos = gallery['albums'], gallery['photos']
        album = next((item for item in albums if item['id'] == identifier), None)
        photo = next((item for item in photos if item['id'] == identifier), None)
        legacy = action in ('import-album', 'import-photo')
        import_key = f'{action}:{identifier}'
        if legacy and import_key in gallery['imported']:
            return False
        if action in ('create-album', 'import-album'):
            name = text(value.get('name'), 24, '相册名称')
            if not name or identifier == 'unfiled' or album or any(item['name'].casefold() == name.casefold() for item in albums):
                raise Problem('请输入不重复的相册名称，最多24字。', 409)
            albums.append(dict(id=identifier, name=name, public=False))
        elif action == 'visibility' and album and type(value.get('public')) is bool:
            album['public'] = value['public']
        elif action == 'order-photos' and (album or identifier == 'unfiled'):
            order = value.get('photoIds')
            slots = [i for i, item in enumerate(photos) if item['albumId'] == identifier]
            members = {photos[i]['id']: photos[i] for i in slots}
            if (not isinstance(order, list) or len(order) != len(slots)
                    or not all(isinstance(key, str) for key in order)
                    or set(order) != members.keys()):
                raise Problem('相册照片已变化，请刷新后重新排序。', 409)
            for index, key in zip(slots, order):
                photos[index] = members[key]
        elif action == 'delete-album' and album:
            albums.remove(album)
            for item in photos:
                if item['albumId'] == identifier:
                    item['albumId'] = 'unfiled'
        elif action in ('add-photo', 'import-photo', 'move-photo'):
            destination = value.get('albumId')
            target = next((item for item in albums if item['id'] == destination), None)
            if destination != 'unfiled' and not target:
                raise Problem('目标相册不存在，请刷新后重试。', 409)
            if action == 'import-photo' and target and target['public']:
                raise Problem('请先将目标相册改为私有，再继续导入旧照片。', 409)
            if action == 'move-photo' and photo:
                photo['albumId'] = destination
            elif action != 'move-photo' and not photo:
                dimensions = [value.get(key) for key in ('width', 'height')]
                if any(type(size) is not int or not 0 < size <= 100000 for size in dimensions):
                    raise Problem('图片尺寸无效。')
                image = self.asset(value.get('image'), 'gallery')
                if not image:
                    raise Problem('照片缺少图片。')
                photos.append(dict(id=identifier, albumId=destination, width=dimensions[0], height=dimensions[1], image=image))
            else:
                raise Problem('照片记录已变化，请刷新后重试。', 409)
        elif action == 'delete-photo' and photo:
            photos.remove(photo)
        else:
            raise Problem('画廊操作无效或记录已不存在。', 409)
        if legacy:
            gallery['imported'].append(import_key)
        gallery['revision'] += 1
        return True

    def save_blog_article(self, site, drafts, payload):
        value = payload.get('value')
        if not isinstance(value, dict):
            raise Problem('文章格式无效。')
        identifier = value.get('id')
        entries = site['blogArticles'] + drafts['blogArticles']
        previous = next((article for article in entries if article['id'] == identifier), None)
        expected = payload.get('expected')
        if (identifier is not None and (previous is None or previous['updatedAt'] != expected)
                or identifier is None and expected is not None):
            raise Problem('文章已被修改或不存在，请保留输入并重新打开。', 409)
        title = text(value.get('title'), 120, '文章标题')
        body = text(value.get('body'), 50000, '文章正文')
        excerpt = text(value.get('excerpt'), 300, '文章摘要')
        status = value.get('status')
        if not title or status not in ('draft', 'published'):
            raise Problem('请填写标题并选择有效的文章状态。')
        day = text(value.get('publishedAt'), 10, '发表日期')
        if day:
            try:
                if date.fromisoformat(day).isoformat() != day or not '1900-01-01' <= day <= '2100-12-31':
                    raise ValueError()
            except ValueError as error:
                raise Problem('请选择有效的发表日期（1900—2100年）。') from error
        if status == 'published' and (not body or not day):
            raise Problem('展示文章前请填写正文和发表日期。')
        tags = value.get('tags', [])
        if not isinstance(tags, list) or len(tags) > 10:
            raise Problem('最多可添加 10 个标签。')
        tags = list(dict.fromkeys(text(tag, 30, '标签') for tag in tags))
        cover = self.asset(value.get('cover'), 'image', private=status == 'draft')
        now = max(stamp(), (previous or {}).get('updatedAt', 0) + 1)
        article = dict(id=identifier if previous else str(uuid.uuid4()), title=title, body=body,
                       excerpt=excerpt, tags=[tag for tag in tags if tag], publishedAt=day,
                       cover=cover, status=status, createdAt=previous['createdAt'] if previous else now,
                       updatedAt=now)
        for storage in (site, drafts):
            storage['blogArticles'] = [item for item in storage['blogArticles'] if item['id'] != identifier]
        (drafts if status == 'draft' else site)['blogArticles'].append(article)
        return article['id']

    def explore_entry(self, value, previous):
        name = text(value.get('name'), 24, '标题')
        description = text(value.get('description'), 160, '介绍')
        if not name or not description:
            raise Problem('请填写卡牌标题和介绍。')
        return {**previous, 'name': name, 'description': description,
                'image': self.asset(value.get('image'), 'image'),
                'updatedAt': max(stamp(), previous['updatedAt'] + 1)}

    def mutate(self, action, payload):
        prepared = None
        value = payload.get('value')
        if action == 'course-notes' and isinstance(value, dict) and value.get('action') == 'add-file':
            # Do not block readers during conversion. save_course checks the revision again.
            with self.lock:
                current, _ = self.read()
                if payload.get('expected') != current.get('courseNotes', {}).get('revision', 0):
                    raise Problem('课程目录已更新，请刷新后重试。', 409)
            try:
                prepared = course_files.prepare(value.get('upload'))
            except ValueError as error:
                raise Problem(str(error)) from error
        with self.lock:
            site, drafts = self.read()
            saved_article = None
            if action in ('migrate', 'initialize'):
                if site['initialized'] or payload.get('expectedRevision') != site['revision']:
                    raise Problem('文件已初始化或已被修改，请刷新；不会覆盖已有文件。', 409)
                if action == 'migrate':
                    snapshot = payload.get('snapshot')
                    if not isinstance(snapshot, dict) or not isinstance(snapshot.get('profile'), dict):
                        raise Problem('迁移数据格式无效。')
                    incoming = {}
                    incoming['profile'] = self.profile(snapshot['profile'])
                    for collection in ('news', 'updates'):
                        values = snapshot.get(collection)
                        if not isinstance(values, list) or len(values) > 5000:
                            raise Problem('迁移列表格式无效或数量超限。')
                        incoming[collection] = [self.entry(value, collection, migrating=True) for value in values]
                        if len({value['id'] for value in incoming[collection]}) != len(values):
                            raise Problem('存在重复记录编号，迁移未执行。')
                    # Embedded backup includes the original browser attachment bytes.
                    target = self.backup(site, drafts, 'migration')
                    atomic_json(target / 'browser-snapshot.json', snapshot)
                    site.update(profile=incoming['profile'], news=incoming['news'],
                                updates=[e for e in incoming['updates'] if e['status'] == 'published'])
                    drafts['updates'] = [e for e in incoming['updates'] if e['status'] == 'draft']
                site['profileRevision'] = stamp()
            else:
                if not site['initialized']:
                    raise Problem('请先在设置页迁移旧数据，或确认使用空白文件开始。', 409)
                if action == 'profile':
                    if payload.get('expected') != site['profileRevision']:
                        raise Problem('资料已在其他页面修改，请保留输入并重新打开设置。', 409)
                    value = payload.get('value')
                    # Preserve optional fields when an older settings tab omits them.
                    if isinstance(value, dict):
                        value = dict(value)
                        if 'introductionZh' not in value:
                            value['introductionZh'] = site['profile'].get('introductionZh', '')
                            value['introductionZhRuns'] = site['profile'].get('introductionZhRuns', [])
                        for field in ('noticeZh', 'noticeEn'):
                            value.setdefault(field, site['profile'].get(field, ''))
                    if isinstance(value, dict) and value.get('cv') == {'keep': True}:
                        # The settings form never needs to fetch or re-upload a protected PDF.
                        profile = self.profile(dict(value, cv=None))
                        profile['cv'] = site['profile'].get('cv')
                        site['profile'] = profile
                    else:
                        site['profile'] = self.profile(value)
                    site['profileRevision'] = max(stamp(), site['profileRevision'] + 1)
                elif action == 'blog-appearance':
                    revision = site['blogAppearance']['revision']
                    if payload.get('expected') != revision:
                        raise Problem('博客外观已在其他页面修改，请保留输入并重新打开设置。', 409)
                    value = payload.get('value')
                    if not isinstance(value, dict) or not {'avatar', 'background'} <= value.keys():
                        raise Problem('博客外观格式无效。')
                    nickname = text(value.get('nickname', site['blogAppearance'].get('nickname')), 80, '博客昵称')
                    site['blogAppearance'] = {
                        'revision': revision + 1,
                        'nickname': nickname,
                        'avatar': self.blog_picture(value['avatar']),
                        'background': self.blog_picture(value['background']),
                    }
                elif action == 'cc':
                    self.save_cc(site, payload)
                elif action == 'food-shops':
                    self.save_food_shop(site, payload)
                elif action == 'course-notes':
                    self.save_course(site, payload, prepared)
                elif action == 'blog-gallery':
                    if not self.save_gallery(site, payload):
                        return self.state(True)
                elif action == 'blog-articles':
                    saved_article = self.save_blog_article(site, drafts, payload)
                elif action in ('news', 'updates', 'explore'):
                    entries = site[action] + (drafts['updates'] if action == 'updates' else [])
                    identifier = payload.get('id') or (payload.get('value') or {}).get('id')
                    previous = next((e for e in entries if e['id'] == identifier), None)
                    if action == 'explore' and previous is None:
                        raise Problem('这个板块已被删除，请返回探索广场管理页。', 409)
                    expected = payload.get('expected')
                    version = None if previous is None else previous.get('updatedAt', previous['createdAt'])
                    if (expected is None and previous) or (expected is not None and (not previous or version != expected)):
                        raise Problem('记录已被修改或删除，请保留输入并重新打开，不能覆盖新版本。', 409)
                    deleting = payload.get('action') == 'delete'
                    if deleting and not previous:
                        raise Problem('记录已被删除。', 409)
                    entries = [e for e in entries if e is not previous]
                    if not deleting:
                        value = dict(payload.get('value') or {})
                        if previous:
                            value['id'] = previous['id']
                        if action == 'explore':
                            # Keep order, routes and card identity fixed; edit only the three fields.
                            entries = [self.explore_entry(value, previous) if e is previous else e for e in site['explore']]
                        else:
                            entries.append(self.entry(value, action, previous))
                    if action == 'updates':
                        site['updates'] = [e for e in entries if e['status'] == 'published']
                        drafts['updates'] = [e for e in entries if e['status'] == 'draft']
                    else:
                        site[action] = entries
                else:
                    raise Problem('未知操作。', 404)
            self.commit(site, drafts)
            state = self.state(True)
            if saved_article:
                state['savedBlogArticleId'] = saved_article
            return state

    def export(self):
        with self.lock:
            site, drafts = self.read()
            archive = io.BytesIO()
            with zipfile.ZipFile(archive, 'w', zipfile.ZIP_DEFLATED) as output:
                output.writestr('data/site.json', json.dumps(site, ensure_ascii=False, indent=2))
                output.writestr('.local/drafts.json', json.dumps(drafts, ensure_ascii=False, indent=2))
                assets = set()
                for value in [site['profile'], site['blogAppearance'], *site['news'], *site['updates'], *site['explore'],
                              *site['blogArticles'], *drafts['updates'], *drafts['blogArticles'],
                              *site.get('cc', {}).get('photos', []),
                              *site.get('foodShops', {}).values(),
                              *site.get('courseNotes', {}).get('courses', []),
                              *(item for course in site.get('courseNotes', {}).get('courses', [])
                                for item in course.get('files', []))]:
                    for key in ('photo', 'cv', 'avatar', 'background', 'image', 'file', 'cover', 'preview', 'firstPage'):
                        asset = value.get(key)
                        if isinstance(asset, dict) and asset['path'] not in assets:
                            assets.add(asset['path'])
                            path = self.asset_path(asset['path'])
                            output.write(path, path.relative_to(self.root).as_posix())
                for photo in site.get('blogGallery', {}).get('photos', []):
                    url = photo['image']['path']
                    if url not in assets:
                        assets.add(url)
                        path = self.asset_path(url, gallery=True)
                        output.write(path, path.relative_to(self.root).as_posix())
            return archive.getvalue()


class Handler(SimpleHTTPRequestHandler):
    server_version = 'HomepageLocal/1'
    editor_pages = {
        '/settings.html', '/news-edit.html', '/updates-edit.html', '/updates-manage.html',
        '/explore-edit.html', '/explore-manage.html', '/blog-settings.html', '/blog-articles-settings.html',
    }

    def __init__(self, request, client_address, server):
        self.public_root = getattr(server, 'public_root', server.store.root / 'public')
        super().__init__(request, client_address, server, directory=str(self.public_root))

    def log_message(self, format, *args):
        # Do not log request bodies, tokens, contact data or query strings.
        pass

    def is_editor(self):
        try:
            local = ipaddress.ip_address(self.client_address[0]).is_loopback
            host = urlsplit('http://' + self.headers.get('Host', '')).hostname
            return local and host in ('127.0.0.1', 'localhost', '::1')
        except ValueError:
            return False

    def session_token(self):
        return self.cookie_value('homepage_session')

    def cookie_value(self, key):
        cookies = self.headers.get('Cookie', '')
        for item in cookies.split(';'):
            name, _, value = item.strip().partition('=')
            if name == key:
                return value
        return None

    cc_lifetime = 30 * 86400

    def cc_config(self):
        path = self.server.store.private.parent / 'cc-answer.json'
        if not path.is_file():
            raise Problem('CC 暂时无法验证，请稍后重试。', 503)
        config = self.server.store.load(path)
        if not (isinstance(config, dict) and isinstance(config.get('verifier'), str)
                and re.fullmatch('[0-9a-f]{64}', str(config.get('key', '')))):
            raise Problem('CC 验证设置无效。', 503)
        return config

    @staticmethod
    def cc_signature(config, expires):
        message = (config['verifier'] + ':' + expires).encode()
        return hmac.digest(bytes.fromhex(config['key']), message, 'sha256').hex()

    def require_cc(self):
        self.require_same_origin()
        token = self.cookie_value('cc_pass') or ''
        match = re.fullmatch(r'([0-9]{1,12})[.]([0-9a-f]{64})', token)
        if (not match or int(match[1]) <= time.time()
                or not hmac.compare_digest(match[2], self.cc_signature(self.cc_config(), match[1]))):
            raise Problem('请先回答 CC 的问题。', 403)

    def cc_access(self):
        self.require_same_origin()
        answer = text(self.read_json().get('answer'), 100, '答案')
        if not answer:
            raise Problem('请先输入答案。')
        config = self.cc_config()
        if not AuthStore.verify_password(answer, config['verifier']):
            raise Problem('答错了，再试一次吧。', 403)
        expires = str(int(time.time()) + self.cc_lifetime)
        token = expires + '.' + self.cc_signature(config, expires)
        secure = '; Secure' if self.headers.get('X-Forwarded-Proto') == 'https' else ''
        self.send_response(204)
        self.send_header('Set-Cookie', f'cc_pass={token}; Path=/; HttpOnly; SameSite=Strict; Max-Age={self.cc_lifetime}{secure}')
        self.send_header('Cache-Control', 'no-store')
        self.end_headers()

    def cc_read(self, route):
        self.require_cc()
        cc = self.server.store.state().get('cc')
        if route == '/api/cc':
            self.json({'cc': cc})
            return
        url = 'assets/uploads/' + route.removeprefix('/api/cc/assets/')
        if not any(asset['path'] == url for asset in attachments(cc)):
            raise Problem('照片不可用。', 404)
        path = self.server.store.asset_path(url)
        mime = 'image/webp' if path.suffix == '.webp' else mimetypes.guess_type(path.name)[0]
        self.send_bytes(path.read_bytes(), mime, cache_control='private, no-store')

    def account_user(self):
        token = self.session_token()
        if token is not None:
            auth = getattr(self.server, 'auth', None)
            return auth.user_for_token(token) if auth else None
        if self.is_editor():
            return {'id': 0, 'username': 'local', 'role': 'editor'}
        return None

    def current_user(self):
        return self.account_user()

    def can_edit(self):
        user = self.current_user()
        return bool(user and user['role'] == 'editor')

    def account_management_origin(self):
        return self.is_editor()

    def course_editor_origin(self):
        return self.is_editor()

    def auth_accounts(self, *, update=None):
        self.require_same_origin()
        if not self.account_management_origin() or not self.session_token():
            raise Problem('请使用管理员账号登录。', 403)
        change = None
        if update:
            change = self.read_json()
            choices = ('inherit', 'allow', 'deny') if update == 'cvDownload' else ('editor', 'viewer')
            if (set(change) != {'actorId', 'id', 'version', update}
                    or any(type(change[key]) is not int or not 0 < change[key] < 2**63
                           for key in ('actorId', 'id'))
                    or not isinstance(change['version'], str)
                    or change[update] not in choices):
                raise Problem('权限修改参数无效。')
        try:
            result = self.server.auth.managed_accounts(self.session_token(), change)
        except ValueError as error:
            raise Problem(str(error), 409) from error
        if result is None:
            raise Problem('请使用管理员账号登录。', 403)
        self.json(result)

    def can_download_cv(self):
        auth = getattr(self.server, 'auth', None)
        return bool(auth and self.account_management_origin() and auth.can_download_cv(self.session_token()))

    def without_cv(self, state, *, session=False):
        profile = dict(state['profile'])
        cv = profile.get('cv')
        if cv:
            profile['cv'] = None
            allowed = session and self.can_download_cv()
            profile['cvAccess'] = dict(allowed=allowed, name=cv['name'] if allowed else '已上传简历')
        result = dict(state, profile=profile)
        # CC never travels with general site responses, even after a correct answer.
        result.pop('cc', None)
        return result

    def editor_state(self, state, user):
        state = self.without_cv(state, session=True)
        editor = bool(user and user['role'] == 'editor')
        local_token = self.server.token if editor and self.is_editor() else None
        can_edit_courses = editor and bool(user.get('id')) and self.course_editor_origin()
        return dict(state, canEdit=editor, canEditGallery=editor, token=local_token, user=user,
                    canEditCC=editor and bool(user.get('id')) and self.account_management_origin(),
                    canEditFoodShops=editor and bool(user.get('id')) and self.account_management_origin(),
                    canEditCourses=can_edit_courses, canEditCourseDetails=can_edit_courses,
                    canEditCourseArt=can_edit_courses, canDeleteCourses=can_edit_courses,
                    canEditCourseFiles=can_edit_courses,
                    canGenerateCourseImage=can_edit_courses and self.is_editor() and course_cover.available())

    def send_bytes(self, content, mime, status=200, attachment=None, cache_control='no-store', etag=None):
        self.send_response(status)
        self.send_header('Content-Type', mime)
        self.send_header('Content-Length', str(len(content)))
        self.send_header('Cache-Control', cache_control)
        self.send_header('X-Content-Type-Options', 'nosniff')
        self.send_header('Referrer-Policy', 'same-origin')
        if etag:
            self.send_header('ETag', etag)
        if attachment:
            self.send_header('Content-Disposition', 'attachment; filename="' + attachment + '"')
        self.end_headers()
        if self.command != 'HEAD':
            self.wfile.write(content)

    def json(self, value, status=200):
        self.send_bytes(json.dumps(value, ensure_ascii=False).encode('utf-8'), 'application/json; charset=utf-8', status)

    def do_GET(self):
        try:
            route = unquote(urlsplit(self.path).path)
            if route == '/api/cc' or route.startswith('/api/cc/assets/'):
                self.cc_read(route)
                return
            if route == '/api/auth/me':
                user = self.account_user()
                admin = bool(user and user['id'] and user['role'] == 'editor' and self.account_management_origin())
                self.json({'user': user, 'canManageAccounts': admin})
                return
            if route == '/api/auth/planet':
                self.require_same_origin()
                if not self.account_management_origin():
                    raise Problem('请在本站登录后查看星体设置。', 403)
                planet = self.server.auth.planet_for_token(self.session_token())
                if not planet:
                    raise Problem('请登录后再修改星球。', 401)
                self.json(planet)
                return
            if route == '/api/auth/accounts':
                self.auth_accounts()
                return
            if route == '/api/auth/storage':
                self.require_same_origin()
                token = self.session_token()
                if not token or not self.account_management_origin():
                    raise Problem('请使用管理员账号登录。', 403)
                try:
                    ownership = self.server.auth.storage_accounts(token)
                    if ownership is None:
                        raise Problem('请使用管理员账号登录。', 403)
                    result = storage_report.report(self.server.store, *ownership, online=not self.is_editor())
                except (sqlite3.Error, OSError, ValueError):
                    raise Problem('暂时无法统计存储空间，请刷新重试。', 503) from None
                self.json(result)
                return
            if route == '/api/food-map/comments':
                self.social_messages(board='darongcheng')
                return
            if route == '/api/social/messages':
                self.social_messages()
                return
            if route == '/api/blog/comments':
                self.blog_comments()
                return
            if image := BLOG_IMAGE_ROUTE.fullmatch(route):
                variant, filename = image.groups()
                content = self.server.store.blog_image(variant, filename)
                tag = '"' + hashlib.sha256(content).hexdigest() + '"'
                if self.headers.get('If-None-Match') == tag:
                    self.send_response(304)
                    self.send_header('Cache-Control', 'no-cache')
                    self.send_header('ETag', tag)
                    self.end_headers()
                else:
                    self.send_bytes(content, 'image/webp', cache_control='no-cache', etag=tag)
                return
            if route == '/api/social/planets':
                self.require_same_origin()
                token = self.session_token() if self.account_management_origin() else None
                self.json(self.server.auth.social_planets(token))
                return
            if re.fullmatch(r'/api/social/avatar/[a-f0-9]{24}', route):
                avatar = self.server.auth.public_avatar(route.rsplit('/', 1)[1])
                if not avatar:
                    raise Problem('头像不存在。', 404)
                if urlsplit(self.path).query == 'size=96':
                    try:
                        thumbnail = image_preview(avatar, 96)
                        if len(thumbnail) < len(avatar):
                            self.send_bytes(thumbnail, 'image/webp')
                            return
                    except (OSError, ValueError, RuntimeError, SyntaxError):
                        pass
                self.send_bytes(avatar, 'image/png')
                return
            if route == '/api/cv':
                self.require_same_origin()
                if not self.can_download_cv():
                    raise Problem('当前账号没有简历下载权限。', 403)
                cv = self.server.store.state()['profile'].get('cv')
                if not cv:
                    raise Problem('简历尚未上传。', 404)
                path = self.server.store.asset_path(cv['path'])
                self.send_bytes(path.read_bytes(), 'application/pdf', attachment='resume.pdf')
                return
            if route == '/api/state':
                user = self.current_user()
                state = self.server.store.state(bool(user and user['role'] == 'editor'))
                self.json(self.editor_state(state, user))
                return
            if route == '/api/export':
                if not (self.is_editor() and self.can_edit()) or self.headers.get('X-Homepage-Token') != self.server.token:
                    raise Problem('备份只能在电脑本机下载。', 403)
                with self.server.store.lock:
                    if self.server.store.read()[0]['profile'].get('cv') and not self.can_download_cv():
                        raise Problem('完整备份含简历，请使用有下载权限的管理员账号登录。', 403)
                    if self.server.store.read()[0].get('cc'):
                        self.require_cc()
                    archive = self.server.store.export()
                self.send_bytes(archive, 'application/zip', attachment='homepage-backup.zip')
                return
            if route in ('/data/site.json', '/data/site.published.json'):
                self.json(self.without_cv(self.server.store.state(False)))
                return
            if route == '/data/explore-defaults.json':
                self.json(DEFAULT_EXPLORE)
                return
            if route == '/data/site.example.json':
                self.json(json.loads((self.server.store.root / 'public/data/site.example.json').read_text(encoding='utf-8')))
                return
            if route.startswith('/api/gallery-assets/'):
                if not self.can_edit():
                    raise Problem('画廊原图只允许编辑者读取。', 403)
                original = route.replace('/api/gallery-assets/previews/', '/api/gallery-assets/', 1)
                path = self.server.store.asset_path(original[1:], gallery=True)
                if original != route:
                    path = self.server.store.gallery_preview_path(path)
                mime = 'image/webp' if path.suffix == '.webp' else mimetypes.guess_type(path.name)[0]
                self.send_bytes(path.read_bytes(), mime)
                return
            if route == '/data/gallery.published.json':
                path = self.server.store.root / 'public/data/gallery.published.json'
                self.send_bytes(path.read_bytes(), 'application/json; charset=utf-8')
                return
            if route.startswith('/api/draft-assets/'):
                if not self.can_edit():
                    raise Problem('草稿只允许编辑者读取。', 403)
                path = self.server.store.asset_path(route[1:])
                self.send_bytes(path.read_bytes(), mimetypes.guess_type(path.name)[0] or 'application/octet-stream')
                return
            if route.startswith('/api/'):
                raise Problem('接口不存在。', 404)
            relative = route.lstrip('/') or 'index.html'
            parts = Path(relative).parts
            if any(part.startswith('.') or part in ('server', 'src', 'tests', 'node_modules', '__pycache__') for part in parts) or '..' in parts:
                raise Problem('文件不可访问。', 404)
            # Public assets and existing uploads have separate physical roots.
            # Content JSON retains its original assets/uploads/... references.
            asset_root = (self.server.store.root / 'assets/uploads' if relative.startswith('assets/uploads/') else self.public_root).resolve()
            path = ((self.server.store.root / relative) if relative.startswith('assets/uploads/') else (asset_root / relative)).resolve()
            if not path.is_relative_to(asset_root) or not path.is_file():
                raise Problem('文件不存在。', 404)
            public_root = self.public_root.resolve()
            if path.is_relative_to((self.server.store.root / 'assets/uploads').resolve()):
                if path.name.lower() == 'cc-letters.txt':
                    self.require_cc()
                else:
                    site = self.server.store.state()
                    site.pop('cc', None)
                    if not any(asset['path'] == relative for asset in attachments(site)):
                        raise Problem('附件未公开。', 404)
            if path.suffix.lower() == '.pdf' and (path.is_relative_to((self.server.store.root / 'assets/uploads').resolve())
                                                  or path.is_relative_to(public_root / 'assets/published')):
                # Historical and current CV filenames must not work as static URLs.
                site = self.server.store.state()
                original = 'assets/uploads/' + path.name
                course_pdfs = {item[key].get('path') for course in site.get('courseNotes', {}).get('courses', [])
                               for item in course.get('files', []) for key in ('file', 'preview') if item.get(key)}
                if original == (site['profile'].get('cv') or {}).get('path') or original not in course_pdfs:
                    raise Problem('附件未公开。', 404)
            page = '/' + path.name if path.parent == public_root else None
            if page == '/settings.html':
                user = self.current_user()
                if not user or user['role'] == 'viewer':
                    self.send_response(302)
                    target = '/account-settings.html' if user else '/login.html'
                    query = urlsplit(self.path).query
                    if re.fullmatch(r'v=[a-zA-Z0-9_-]{1,48}', query):
                        target += '?' + query
                    self.send_header('Location', target)
                    self.send_header('Cache-Control', 'no-store')
                    self.send_header('Content-Length', '0')
                    self.end_headers()
                    return
            elif page in self.editor_pages and not self.can_edit():
                message = ('<!doctype html><html lang="zh-CN"><meta charset="utf-8">'
                           '<meta name="viewport" content="width=device-width,initial-scale=1">'
                           '<title>需要编辑权限</title><link rel="stylesheet" href="/assets/css/typography.css">'
                           '<style>body{font:1rem/1.65 var(--font-site);margin:2rem}</style><main><h1>需要编辑权限</h1>'
                           '<p>请使用编辑账号登录后管理网站内容。</p>'
                           '<a href="/index.html">返回主页</a> <a href="/settings.html">设置</a></main></html>')
                self.send_bytes(message.encode('utf-8'), 'text/html; charset=utf-8', 403)
                return
            # Only site assets are served; no directory listings, private state or scripts.
            pdf_resource = (relative.startswith('assets/js/pdfjs-5.6.205/') and
                            path.suffix.lower() in ('.bcmap', '.pfb', '.ttf', '.wasm'))
            if not pdf_resource and not (path.suffix.lower() in ('.html', '.css', '.js', '.png', '.jpg', '.jpeg', '.webp', '.svg', '.pdf', '.bin', '.ico', '.txt')
                    and not relative.endswith('.LEGAL.txt')):
                raise Problem('文件不可访问。', 404)
            mime = mimetypes.guess_type(path.name)[0] or 'application/octet-stream'
            # Upload names are content hashes: a replacement has a different URL.
            cache_control = ('private, max-age=31536000, immutable'
                             if re.fullmatch(r'assets/uploads/[a-f0-9]{64}\.(png|jpg|webp|pdf|bin)', relative)
                             else 'no-store')
            if re.fullmatch(r'assets/fonts/hy-tangmeiren-55w/HYTangMeiRen55W-(?:core|[a-f0-9]{12})\.woff2\.bin', relative):
                cache_control = 'public, max-age=86400'
            self.send_bytes(path.read_bytes(), mime, attachment='download' + path.suffix if path.suffix in ('.bin', '.pdf') else None,
                            cache_control=cache_control)
        except Problem as error:
            self.json({'error': str(error)}, error.status)
        except FileNotFoundError:
            self.json({'error': '附件不存在。'}, 404)
        except (OSError, ValueError):
            self.json({'error': '读取失败，请检查本地文件。'}, 500)

    def do_HEAD(self):
        self.do_GET()

    def do_POST(self):
        try:
            route = urlsplit(self.path).path
            if route == '/api/food-map/comments':
                self.social_messages(write=True, board='darongcheng')
                return
            if route == '/api/social/messages':
                self.social_messages(write=True)
                return
            if route == '/api/blog/comments':
                self.blog_comments(write=True)
                return
            if route == '/api/cc/access':
                self.cc_access()
                return
            if route == '/api/auth/login':
                self.auth_login()
                return
            if route in ('/api/auth/register', '/api/auth/register-planet'):
                self.auth_register()
                return
            if route in ('/api/auth/role', '/api/auth/permissions'):
                self.auth_accounts(update='role' if route.endswith('/role') else 'cvDownload')
                return
            if route in ('/api/auth/username', '/api/auth/password', '/api/auth/planet'):
                self.auth_update_account(route)
                return
            if route == '/api/auth/delete-account':
                self.auth_delete_account()
                return
            if route == '/api/auth/logout':
                self.require_same_origin()
                if getattr(self.server, 'auth', None):
                    self.server.auth.delete_session(self.session_token())
                # Keep a signed-out browser from falling back to local editor access.
                self.auth_session_response({'ok': True}, 'signed-out')
                return
            user = self.current_user()
            if not user or user['role'] != 'editor':
                raise Problem('当前没有编辑权限。', 403)
            origin = self.headers.get('Origin')
            local_token = self.is_editor() and self.headers.get('X-Homepage-Token') == self.server.token
            session_request = user['id'] != 0
            host = self.headers.get('Host', '')
            if ((origin and origin not in ('http://' + host, 'https://' + host)) or
                    self.headers.get('Sec-Fetch-Site') == 'cross-site' or
                    (not local_token and not session_request)):
                raise Problem('保存请求无效，请刷新页面重试。', 403)
            if self.headers.get('Content-Type', '').split(';')[0] != 'application/json':
                raise Problem('请求格式无效。', 415)
            length = int(self.headers.get('Content-Length', '0'))
            request_mb = course_files.REQUEST_MB if route == '/api/course-notes' else 128
            if not 0 < length <= request_mb * 1024 * 1024:
                raise Problem(f'请求为空或超过 {request_mb} MB。原数据未修改。', 413)
            payload = json.loads(self.rfile.read(length))
            if not isinstance(payload, dict):
                raise Problem('请求格式无效。')
            if route == '/api/cc' and (not session_request or not self.account_management_origin()):
                raise Problem('请登录管理员账号后编辑 CC。', 403)
            if route == '/api/cc':
                self.require_cc()
            if route == '/api/food-shops' and (not session_request or not self.account_management_origin()):
                raise Problem('请登录管理员账号后编辑餐厅。', 403)
            if route in ('/api/course-notes', '/api/course-cover'):
                if not session_request or not self.course_editor_origin() or (route == '/api/course-cover' and not self.is_editor()):
                    raise Problem('请在本机登录管理员账号后操作。', 403)
                if route == '/api/course-cover':
                    prompt = text(payload.get('prompt'), 500, '插图提示词')
                    if not prompt:
                        raise Problem('请填写插图提示词。')
                    try:
                        self.json({'image': course_cover.generate(prompt)})
                    except course_cover.CoverError as error:
                        raise Problem(str(error), 502) from error
                    return
            if not re.fullmatch(r'/api/(profile|news|updates|explore|blog-appearance|blog-articles|blog-gallery|course-notes|food-shops|cc|migrate|initialize)', route):
                raise Problem('接口不存在。', 404)
            if session_request and self.current_user() != user:
                raise Problem('账号或权限已变化，请重新登录。', 403)
            with storage_report.track_uploads() as created:
                state = self.server.store.mutate(route.rsplit('/', 1)[-1], payload)
            if created and session_request:
                # Content is already committed. An accounting failure must not invite a duplicate save.
                try:
                    self.server.auth.record_uploads(self.session_token(), created)
                except sqlite3.Error:
                    self.log_error('Upload attribution unavailable')
            response = self.editor_state(state, user)
            if route == '/api/cc':
                response['cc'] = state['cc']
            self.json(response)
        except Problem as error:
            self.json({'error': str(error)}, error.status)
        except (ValueError, TypeError, KeyError, OverflowError):
            self.json({'error': '数据格式无效，原文件未被覆盖。'}, 400)
        except OSError:
            self.json({'error': '文件保存失败，请检查磁盘空间和文件权限，输入仍保留。'}, 500)

    def read_json(self):
        if self.headers.get('Content-Type', '').split(';')[0] != 'application/json':
            raise Problem('请求格式无效。', 415)
        length = int(self.headers.get('Content-Length', '0'))
        if not 0 < length <= 2 * 1024 * 1024:
            raise Problem('请求为空或超过限制。', 413)
        value = json.loads(self.rfile.read(length))
        if not isinstance(value, dict):
            raise Problem('请求格式无效。')
        return value

    def blog_comments(self, write=False):
        self.require_same_origin()
        token = self.session_token() if self.account_management_origin() else None
        if write and not token:
            raise Problem('请登录后再参与评论。', 401)

        def entry_id(value):
            if type(value) is not int or not 0 < value < 2**53:
                raise Problem('评论编号无效。')
            return value

        try:
            params = {}
            for key, value in parse_qsl(urlsplit(self.path).query, keep_blank_values=True):
                if key in params or key not in ({'articleId'} if write else {'articleId', 'parentId', 'before'}):
                    raise Problem('评论请求参数无效。')
                if key != 'articleId':
                    if not re.fullmatch(r'[1-9][0-9]{0,15}', value):
                        raise Problem('评论分页参数无效。')
                    value = entry_id(int(value))
                params[key] = value
            article_id = params.get('articleId', '')
            if not re.fullmatch(r'[A-Za-z0-9_-]{1,100}', article_id):
                raise Problem('文章编号无效。')
            change = {}
            if write:
                data = self.read_json()
                fields = set(data)
                if fields in ({'planet', 'body'}, {'planet', 'body', 'parentId'}):
                    body = text(data['body'], 1000, '评论')
                    if not body:
                        raise Problem('请填写评论内容。')
                    change = dict(body=body, parent_id=entry_id(data['parentId']) if 'parentId' in data else None)
                elif fields == {'planet', 'entryId', 'liked'} and type(data['liked']) is bool:
                    change = dict(entry_id=entry_id(data['entryId']), liked=data['liked'])
                else:
                    raise Problem('评论请求参数无效。')
            auth = self.server.auth
            with self.server.store.lock:
                site, _ = self.server.store.read()
                if not any(item.get('id') == article_id and item.get('status') == 'published'
                           for item in site['blogArticles']):
                    raise Problem('文章已不可见。', 404)
                if write:
                    result = auth.change_blog_comment(token, data['planet'], article_id, **change)
                else:
                    result = auth.blog_comments(token, article_id, params.get('parentId'), params.get('before', 2**53))
            if not write:
                if result is None:
                    raise Problem('评论已不可见。', 404)
                self.json(result)
                return
            if result is None:
                raise Problem('请登录后再参与评论。', 401)
            if result is False:
                raise Problem('评论已不可见。', 404)
            self.json(result, 201 if 'body' in change else 200)
        except (json.JSONDecodeError, UnicodeError) as error:
            raise Problem('评论格式无效。') from error
        except ValueError as error:
            raise Problem(str(error), 409) from error
        except sqlite3.Error as error:
            raise Problem('评论服务暂不可用，请稍后重试。', 503) from error

    def social_messages(self, write=False, *, board='social'):
        self.require_same_origin()
        token = self.session_token() if self.account_management_origin() else None
        auth = self.server.auth
        try:
            if not write:
                query = urlsplit(self.path).query
                params = {}
                for key, value in parse_qsl(query, keep_blank_values=True):
                    if (key not in {'before', 'messageId'} or key in params
                            or not re.fullmatch(r'[1-9][0-9]{0,18}', value) or int(value) >= 2**63):
                        raise Problem('留言分页参数无效。')
                    params[key] = int(value)
                result = auth.social_messages(token, params.get('before', 2**63 - 1), params.get('messageId'), board=board)
                if result is None:
                    raise Problem('这条留言已不可见。', 404)
                self.json(result)
                return
            if not token:
                raise Problem('请登录后再留言。', 401)
            data = self.read_json()
            message_id = data.get('messageId')
            if 'messageId' in data:
                if type(message_id) is not int or not 0 < message_id < 2**63:
                    raise Problem('留言编号无效。')
                del data['messageId']
            if set(data) == {'planet', 'body'}:
                label = '评论' if message_id else '留言'
                body = text(data['body'], 500, label)
                if not body:
                    raise Problem(f'请填写{label}内容。')
                result = auth.change_message(token, data['planet'], board=board, message_id=message_id, body=body)
            elif message_id and set(data) == {'planet', 'liked'} and type(data['liked']) is bool:
                result = auth.change_message(token, data['planet'], board=board, message_id=message_id, liked=data['liked'])
            elif (set(data) == {'planet', 'deleteId'} and type(data['deleteId']) is int
                  and 0 < data['deleteId'] < 2**63):
                result = auth.change_message(token, data['planet'], board=board, message_id=message_id, delete_id=data['deleteId'])
            else:
                raise Problem('留言参数无效。')
            if result is None:
                raise Problem('请登录后再留言。', 401)
            if result is False:
                raise Problem('留言或评论已不可见，或无权删除。', 404)
            self.json(result if message_id else {'ok': True}, 201 if 'body' in data else 200)
        except (json.JSONDecodeError, UnicodeError) as error:
            raise Problem('留言格式无效。') from error
        except ValueError as error:
            raise Problem(str(error), 409) from error
        except sqlite3.Error as error:
            raise Problem('留言服务暂不可用，请稍后重试。', 503) from error

    def auth_login(self):
        self.require_same_origin()
        value = self.read_json()
        result = self.server.auth.login(value.get('username', ''), value.get('password', ''), self.session_token())
        if not result:
            raise Problem('用户名或密码错误。', 401)
        user, token = result
        self.auth_session_response({'user': user}, token)

    def auth_session_response(self, value, token):
        body = json.dumps(value, ensure_ascii=False).encode('utf-8')
        self.send_response(200)
        self.send_header('Content-Type', 'application/json; charset=utf-8')
        self.send_header('Cache-Control', 'no-store')
        self.send_header('Content-Length', str(len(body)))
        secure = '; Secure' if self.headers.get('X-Forwarded-Proto') == 'https' or not self.is_editor() else ''
        self.send_header('Set-Cookie', f'homepage_session={token}; Path=/; HttpOnly; SameSite=Lax{secure}')
        self.end_headers()
        self.wfile.write(body)

    def auth_update_account(self, route):
        self.require_same_origin()
        value = self.read_json()
        auth = self.server.auth
        token = self.session_token()
        if not auth.user_for_token(token):
            raise Problem('请登录后再修改账号。', 401)
        try:
            if route == '/api/auth/planet':
                if not self.account_management_origin():
                    raise Problem('请在本站登录后修改星体设置。', 403)
                if set(value) != {'code', 'avatar', 'showAvatar', 'version'}:
                    raise Problem('请求字段无效。')
                planet = auth.update_planet(token, value['code'], value['avatar'], value['showAvatar'], value['version'])
                if planet is None:
                    raise Problem('请登录后再修改星球。', 401)
                self.json(planet)
                return
            if route == '/api/auth/username':
                if set(value) != {'username'}:
                    raise Problem('请求字段无效。')
                username = auth.rename(token, value['username'])
                if username is None:
                    raise Problem('请重新登录。', 401)
                self.json({'username': username})
                return
            if set(value) != {'currentPassword', 'password', 'confirmPassword'}:
                raise Problem('请求字段无效。')
            if value['password'] != value['confirmPassword']:
                raise Problem('两次输入的新密码不一致。')
            new_token = auth.change_password(token, value['currentPassword'], value['password'])
            if not new_token:
                raise Problem('请重新登录。', 401)
            self.auth_session_response({'ok': True}, new_token)
        except ValueError as error:
            raise Problem(str(error)) from error

    def auth_delete_account(self):
        self.require_same_origin()
        value = self.read_json()
        if set(value) != {'username', 'currentPassword'}:
            raise Problem('请求字段无效。')
        try:
            deleted = self.server.auth.delete_account(self.session_token(), value['username'], value['currentPassword'])
        except ValueError as error:
            raise Problem(str(error)) from error
        if not deleted:
            raise Problem('请重新登录后再注销账号。', 401)
        self.auth_session_response({'ok': True}, 'signed-out')

    def auth_register(self):
        self.require_same_origin()
        value = self.read_json()
        try:
            user = self.server.auth.create_user(
                value.get('username', ''), value.get('password', ''), 'viewer',
                code=value.get('planetCode', ''),
                avatar=value.get('avatar', ''), show_avatar=value.get('showAvatar', False))
        except ValueError as error:
            raise Problem(str(error)) from error
        self.json({'user': user}, 201)

    def require_same_origin(self):
        origin = self.headers.get('Origin')
        host = self.headers.get('Host', '')
        if (origin and origin not in (f'http://{host}', f'https://{host}')) or self.headers.get('Sec-Fetch-Site') == 'cross-site':
            raise Problem('请求来源无效。', 403)


def serve(root=ROOT, bind='127.0.0.1', port=8765):
    store = Store(root)
    server = ThreadingHTTPServer((bind, port), Handler)
    server.store, server.token = store, secrets.token_urlsafe(32)
    server.auth = AuthStore(Path(root) / '.local/accounts.sqlite3')
    print(f'电脑编辑 / Edit: http://127.0.0.1:{port}/', flush=True)
    print('手机只读预览 / Phone preview: use this computer Wi-Fi IPv4 address.', flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
        store.process_lock.close()
        server.auth.close()


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--bind', default='0.0.0.0')
    parser.add_argument('--port', type=int, default=8765)
    parser.add_argument('--root', type=Path, default=ROOT, help=argparse.SUPPRESS)
    args = parser.parse_args()
    try:
        serve(args.root, args.bind, args.port)
    except (Problem, RuntimeError) as error:
        parser.exit(1, str(error) + '\n')
    except OSError as error:
        message = ('端口已被占用，请使用已开启的网页，或关闭旧预览服务后重试。'
                   if error.errno in (48, 98, 10048) or getattr(error, 'winerror', None) == 10048
                   else '无法启动本地文件服务，请检查端口、文件权限和数据文件。')
        parser.exit(1, message + '\n')
