"""Persist live site content outside the code checkout and the public web root."""
import hashlib
from pathlib import Path
import re
import tempfile

if __package__:
    from .server import Store, Problem, atomic_json
else:
    from server import Store, Problem, atomic_json


def attachments(value):
    if isinstance(value, list):
        for item in value:
            yield from attachments(item)
    elif isinstance(value, dict):
        if isinstance(value.get('path'), str):
            yield value
        for item in value.values():
            yield from attachments(item)


def initialize_content(target, public):
    """Only the first installation imports the already published files."""
    installed = target.parent / 'content-initialized'
    if target.exists():
        if not (target / 'data/site.json').is_file():
            raise RuntimeError('Missing online site file. Restore the server backup before starting.')
        if not installed.exists():
            installed.touch()
        return
    if installed.exists():
        raise RuntimeError('Online content directory missing. Restore from backup.')
    site = Store.load(public / 'data/site.published.json')
    if (site.get('schemaVersion') != 1 or not site.get('initialized')
            or not isinstance(site.get('revision'), int) or 'blogGallery' in site
            or any(v.get('status') != 'published' for k in ('updates', 'blogArticles') for v in site.get(k, []))):
        raise RuntimeError('A valid public snapshot is required for the first installation')
    site.pop('canEdit', None)
    gallery = Store.load(public / 'data/gallery.published.json')
    target.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=target.parent) as temp:
        seed = Path(temp) / 'content'

        def copy_asset(url, gallery=False):
            prefix = 'assets/gallery-published/' if gallery else 'assets/published/'
            if not url.startswith(prefix) or not re.fullmatch(r'[a-f0-9]{64}\.(png|jpg|webp|pdf|bin)', url[len(prefix):]):
                raise ValueError('Unexpected file in published content')
            source = public / url
            data = source.read_bytes()
            if hashlib.sha256(data).hexdigest() != source.stem:
                raise ValueError('Published attachment checksum mismatch')
            folder = seed / ('.local/gallery-uploads' if gallery else 'assets/uploads')
            folder.mkdir(parents=True, exist_ok=True)
            (folder / source.name).write_bytes(data)
            return ('api/gallery-assets/' if gallery else 'assets/uploads/') + source.name

        for asset in attachments(site):
            asset['path'] = copy_asset(asset['path'])
        for album in gallery['albums']:
            album['public'] = True
        for photo in gallery['photos']:
            photo['image']['path'] = copy_asset(photo['image']['path'], True)
            if photo.get('thumbnail'):
                copy_asset(photo['thumbnail'], True)
        site['blogGallery'] = dict(gallery, revision=0, imported=[])
        atomic_json(seed / 'data/site.json', site)
        atomic_json(seed / '.local/backups/initial/site.json', site)
        atomic_json(seed / '.local/backups/initial/drafts.json', {'updates': [], 'blogArticles': []})
        seed.rename(target)
        installed.touch()


class OnlineStore(Store):
    def __init__(self, root, public):
        initialize_content(root, public)
        super().__init__(root)
        if not self.read()[0]['initialized']:
            raise RuntimeError('Online site is not initialized')

    def save_course(self, site, payload, prepared=None):
        super().save_course(site, payload, prepared)
        value = payload['value']
        if prepared and prepared[1] == 'application/pdf' and value.get('firstPage'):
            first = value['firstPage']
            if (not isinstance(first, dict) or type(first.get('pages')) is not int or first['pages'] < 1
                    or not isinstance(first.get('data'), str) or not first['data'].startswith('data:image/webp;base64,')):
                raise Problem('课程首页图格式无效。')
            image = self.asset({'name': 'first.webp', 'data': first['data']}, 'image')
            course = next(c for c in site['courseNotes']['courses'] if c['id'] == value['id'])
            course['files'][-1]['firstPage'] = {'path': image['path'], 'pages': first['pages']}

    def mutate(self, action, payload):
        if action == 'course-notes' and isinstance(payload.get('value'), dict):
            value = payload['value']
            if value.get('action') == 'add-file':
                upload = value.get('upload')
                if not isinstance(upload, dict) or not str(upload.get('name')).lower().endswith(('.pdf', '.jpg', '.jpeg', '.png')):
                    raise Problem('线上支持 PDF、JPG 和 PNG。请将 Office 文档导出为 PDF 后上传。')
        if action == 'blog-gallery' and payload.get('action') in ('import-album', 'import-photo'):
            raise Problem('旧照片只在本机导入。', 403)
        return super().mutate(action, payload)

    def gallery(self):
        with self.lock:
            gallery = self.read()[0]['blogGallery']
        albums = [{'id': a['id'], 'name': a['name']} for a in gallery['albums']
                  if a.get('public') is True and a['id'] != 'unfiled']
        ids = {a['id'] for a in albums}
        photos = []
        for photo in gallery['photos']:
            if photo['albumId'] in ids:
                image = photo['image']
                image['path'] = 'assets/gallery-published/' + image['path'].rsplit('/', 1)[1]
                if not photo.get('thumbnail'):
                    photo['thumbnail'] = image['path'].replace('/gallery-published/', '/gallery-published/previews/', 1)
                photos.append(photo)
        return {'albums': albums, 'photos': photos}

    def visible_file(self, url):
        # Old links still work while the file is in the current public content.
        if url.startswith('assets/gallery-published/'):
            photos = self.gallery()['photos']
            if url.startswith('assets/gallery-published/previews/'):
                photo = next((p for p in photos if p['thumbnail'] == url), None)
                if photo:
                    original = photo['image']['path'].replace('assets/gallery-published/', 'api/gallery-assets/', 1)
                    return self.gallery_preview_path(self.asset_path(original, gallery=True))
            if any(url in (p['image']['path'], p.get('thumbnail')) for p in photos):
                return self.asset_path('api/gallery-assets/' + url.rsplit('/', 1)[1], gallery=True)
        else:
            url = url.replace('assets/published/', 'assets/uploads/', 1)
            site = self.state()
            if url == (site['profile'].get('cv') or {}).get('path'):
                raise Problem('附件未公开。', 404)
            if url.startswith('assets/uploads/') and any(asset['path'] == url for asset in attachments(site)):
                return self.asset_path(url)
        raise Problem('附件未公开或已移除。', 404)
