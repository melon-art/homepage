"""Export only displayed content and referenced attachments for GitHub Pages.

Run from the project root: python server/export_public.py
This command never uploads files or changes the local content store.
"""
import argparse
import copy
import hashlib
from io import BytesIO
import json
from pathlib import Path
import re
import tempfile

ROOT = Path(__file__).resolve().parents[1]


def first_page(content):
    """Render one bounded, static WebP locally. The PDF stays byte-for-byte intact."""
    import pypdfium2 as pdfium
    with pdfium.PdfDocument(content) as document:
        page = document[0]
        try:
            width, height = page.get_size()
            scale = min(1600 / width, 2400 / height)
            bitmap = page.render(scale=scale)
            try:
                output = BytesIO()
                bitmap.to_pil().save(output, 'WEBP', quality=84, method=4)
                return output.getvalue(), len(document)
            finally:
                bitmap.close()
        finally:
            page.close()


def export_public(root=ROOT):
    root = Path(root).resolve()
    source = root / 'data/site.json'
    site = json.loads(source.read_text(encoding='utf-8-sig'))
    if site.get('schemaVersion') != 1 or not site.get('initialized'):
        raise ValueError('请先在本机完成资料保存，未导出空白或无效数据。')
    keys = ('schemaVersion', 'revision', 'initialized', 'profileRevision',
            'profile', 'news', 'updates', 'explore', 'blogAppearance', 'blogArticles', 'courseNotes', 'foodShops', 'cc')
    snapshot = {key: copy.deepcopy(site[key]) for key in keys if key in site}
    # Static hosts cannot enforce account permissions.
    snapshot.get('profile', {}).pop('cv', None)
    snapshot['updates'] = [x for x in snapshot.get('updates', [])
                           if x.get('status') == 'published']
    snapshot['blogArticles'] = [x for x in snapshot.get('blogArticles', [])
                                if x.get('status') == 'published']
    snapshot['canEdit'] = False
    assets = {}

    def rewrite(value):
        if isinstance(value, dict):
            for key, child in value.items():
                if key == 'path' and isinstance(child, str):
                    if child.startswith('assets/uploads/'):
                        filename = child.removeprefix('assets/uploads/')
                        if not re.fullmatch(r'[a-f0-9]{64}\.(png|jpg|webp|pdf|bin)', filename):
                            raise ValueError('附件路径不合法，导出已停止。')
                        original = root / 'assets/uploads' / filename
                        if not original.is_file():
                            raise ValueError('展示内容引用了缺失附件，导出已停止。')
                        assets[filename] = original.read_bytes()
                        value[key] = 'assets/published/' + filename
                    elif child.startswith(('api/', '.local/')):
                        raise ValueError('展示内容引用了私有附件，导出已停止。')
                else:
                    rewrite(child)
        elif isinstance(value, list):
            for child in value:
                rewrite(child)

    rewrite(snapshot)
    previews = {}
    for course in snapshot.get('courseNotes', {}).get('courses', []):
        for entry in course.get('files', []):
            source = entry.get('preview') or entry['file']
            filename = source['path'].rsplit('/', 1)[-1]
            if not filename.endswith('.pdf') or filename not in assets:
                continue
            if filename not in previews:
                try:
                    data, count = first_page(assets[filename])
                except (ImportError, RuntimeError, ValueError, IndexError, OSError, ZeroDivisionError) as exc:
                    print(f'课程首页图未生成，将使用 PDF 阅读器：{exc}')
                    continue
                name = hashlib.sha256(data).hexdigest() + '.webp'
                assets[name] = data
                previews[filename] = {'path': 'assets/published/' + name, 'pages': count}
            entry['firstPage'] = previews[filename]
    # Read and validate every attachment before replacing the previous snapshot.
    output = root / 'public/data/site.published.json'
    target = root / 'public/assets/published'
    target.mkdir(parents=True, exist_ok=True)
    for filename, content in assets.items():
        (target / filename).write_bytes(content)
    output.parent.mkdir(parents=True, exist_ok=True)
    temporary = output.with_suffix('.tmp')
    temporary.write_text(json.dumps(snapshot, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    temporary.replace(output)
    for old in target.iterdir():
        if old.is_file() and old.name not in assets:
            old.unlink()
    print(f'公开快照已生成：News {len(snapshot.get("news", []))}，'
          f'Updates {len(snapshot["updates"])}，文章 {len(snapshot["blogArticles"])}，附件 {len(assets)}。')
    print('尚未上传；请检查差异后提交并推送 GitHub。草稿和备份未导出。')
    return snapshot


def export_gallery(root=ROOT):
    root = Path(root).resolve()
    site = json.loads((root / 'data/site.json').read_text(encoding='utf-8-sig'))
    if site.get('schemaVersion') != 1 or not site.get('initialized'):
        raise ValueError('请先在本机完成资料保存。')
    gallery = site.get('blogGallery', {'albums': [], 'photos': []})
    albums = [{'id': album['id'], 'name': album['name']}
              for album in gallery['albums'] if album.get('public') is True and album['id'] != 'unfiled']
    selected = {album['id'] for album in albums}
    photos, assets, previews = [], {}, {}
    originals = root / '.local/gallery-uploads'
    for photo in gallery['photos']:
        if photo['albumId'] not in selected:
            continue
        image = photo['image']
        match = re.fullmatch(r'api/gallery-assets/([a-f0-9]{64})\.(png|jpg|webp)', image['path'])
        if not match:
            raise ValueError('画廊附件路径无效。')
        filename = match[0].rsplit('/', 1)[1]
        original = originals / filename
        if original.is_symlink() or not original.is_file():
            raise ValueError('公开相册引用了缺失附件，原快照已保留。')
        content = original.read_bytes()
        if hashlib.sha256(content).hexdigest() != match[1]:
            raise ValueError('公开相册的图片校验失败，原快照已保留。')
        assets[filename] = content
        photos.append({key: photo[key] for key in ('id', 'albumId', 'width', 'height')})
        photos[-1]['image'] = {'name': image['name'], 'path': f'assets/gallery-published/{filename}'}
        if filename not in previews:
            previews[filename] = gallery_preview(content)
        preview_name, preview = previews[filename]
        assets[preview_name] = preview
        photos[-1]['thumbnail'] = f'assets/gallery-published/{preview_name}'
    snapshot = {'albums': albums, 'photos': photos}
    output = root / 'public/data/gallery.published.json'
    target = root / 'public/assets/gallery-published'
    target.mkdir(parents=True, exist_ok=True)
    for filename, content in assets.items():
        destination = target / filename
        if not destination.is_file() or destination.read_bytes() != content:
            with tempfile.NamedTemporaryFile(dir=target, delete=False) as temp:
                temp.write(content)
            Path(temp.name).replace(destination)
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(mode='w', encoding='utf-8', dir=output.parent, delete=False) as temp:
        json.dump(snapshot, temp, ensure_ascii=False, indent=2)
        temp.write('\n')
    Path(temp.name).replace(output)
    for old in target.iterdir():
        if re.fullmatch(r'[a-f0-9]{64}\.(png|jpg|webp)', old.name) and old.name not in assets:
            old.unlink()
    print(f'画廊快照：{len(albums)} 本相册、{len(photos)} 张照片，等待部署。')
    return snapshot


def gallery_preview(content):
    data = image_preview(content, 768, quality=78, method=6)
    return f'{hashlib.sha256(data).hexdigest()}.webp', data


def image_preview(content, size, *, quality=76, method=4):
    try:
        from PIL import Image, ImageOps
    except ImportError as error:
        raise RuntimeError('请先安装画廊导出依赖：python -m pip install -r server/requirements-export.txt') from error

    try:
        with Image.open(BytesIO(content)) as original:
            original.draft('RGB', (size, size))
            preview = ImageOps.exif_transpose(original)
    except Image.DecompressionBombError as error:
        raise ValueError('照片像素数超过预览处理上限。') from error
    preview.thumbnail((size, size), Image.Resampling.LANCZOS)
    has_alpha = 'A' in preview.getbands() or 'transparency' in preview.info
    preview = preview.convert('RGBA' if has_alpha else 'RGB')
    buffer = BytesIO()
    preview.save(buffer, 'WEBP', quality=quality, method=method)
    return buffer.getvalue()


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--gallery-only', action='store_true', help='只导出选择公开的画廊相册')
    if parser.parse_args().gallery_only:
        export_gallery()
    else:
        export_public()
