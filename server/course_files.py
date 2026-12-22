"""Local-only material validation and Office-to-PDF preview generation."""
import base64
import io
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import threading
import zipfile

MAX_BYTES = 100 * 1024 * 1024
# Base64 for the original, an optional first-page preview and JSON metadata.
REQUEST_MB = 144
TYPES = {
    '.jpg': 'image/jpeg', '.jpeg': 'image/jpeg', '.png': 'image/png', '.pdf': 'application/pdf',
    '.doc': 'application/msword', '.ppt': 'application/vnd.ms-powerpoint',
    '.docx': 'application/vnd.openxmlformats-officedocument.wordprocessingml.document',
    '.pptx': 'application/vnd.openxmlformats-officedocument.presentationml.presentation',
}
_conversion = threading.Lock()


def check_format(data, suffix):
    if suffix == '.pdf':
        return data.startswith(b'%PDF-') and b'%%EOF' in data[-4096:]
    if suffix in ('.jpg', '.jpeg'):
        return data.startswith(b'\xff\xd8\xff') and b'\xff\xd9' in data[-4096:]
    if suffix == '.png':
        return data.startswith(b'\x89PNG\r\n\x1a\n') and data[12:16] == b'IHDR' and b'IEND' in data[-64:]
    if suffix in ('.doc', '.ppt'):
        stream = 'WordDocument' if suffix == '.doc' else 'PowerPoint Document'
        return data.startswith(bytes.fromhex('d0cf11e0a1b11ae1')) and stream.encode('utf-16-le') in data
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            main = 'word/document.xml' if suffix == '.docx' else 'ppt/presentation.xml'
            return (main in archive.namelist() and '[Content_Types].xml' in archive.namelist()
                    and not any(i.filename.lower().endswith('vbaproject.bin') or i.flag_bits & 1
                                for i in archive.infolist())
                    and sum(i.file_size for i in archive.infolist()) <= 512 * 1024 * 1024)
    except (zipfile.BadZipFile, UnicodeError):
        return False


def office_pdf(data, suffix):
    # Use a private copy with a fixed basename. Never send documents to an online viewer.
    with _conversion, tempfile.TemporaryDirectory(prefix='course-') as tmp:
        source = Path(tmp) / ('material' + suffix)
        target = source.with_suffix('.pdf')
        source.write_bytes(data)
        office = shutil.which('soffice')
        if office:
            command = [office, '-env:UserInstallation=' + (Path(tmp) / 'profile').as_uri(),
                       '--headless', '--convert-to', 'pdf', '--outdir', tmp, str(source)]
        elif os.name == 'nt':
            command = ['powershell.exe', '-NoProfile', '-NonInteractive', '-File',
                       str(Path(__file__).with_name('course_office.ps1')), str(source), str(target)]
        else:
            raise ValueError('生成预览需要本机 Office 或 LibreOffice。也可以直接上传 PDF。')
        try:
            subprocess.run(command, check=True, timeout=90, stdin=subprocess.DEVNULL,
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                           creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
            if target.stat().st_size > 100 * 1024 * 1024:
                raise ValueError('生成的预览超过 100 MB，请压缩文档后重试。')
            pdf = target.read_bytes()
        except (OSError, subprocess.SubprocessError) as exc:
            raise ValueError('无法生成预览，请检查本机 Office、文档格式和密码保护，或改传 PDF。') from exc
        if not check_format(pdf, '.pdf'):
            raise ValueError('未生成有效的文档预览，请重试或改传 PDF。')
        return pdf


def prepare(upload):
    if not isinstance(upload, dict):
        raise ValueError('请选择资料文件。')
    name, encoded = upload.get('name'), upload.get('data')
    if not isinstance(name, str) or not 1 <= len(name) <= 200 or re.search(r'[\x00-\x1f/\\<>:"|?*]', name):
        raise ValueError('文件名无效或超过 200 字符。')
    suffix = Path(name).suffix.lower()
    if suffix not in TYPES:
        raise ValueError('仅支持 PDF、PPT、PPTX、JPG、JPEG、PNG、DOC 和 DOCX。')
    if not isinstance(encoded, str) or len(encoded) > (MAX_BYTES + 2) // 3 * 4:
        raise ValueError('资料文件不能超过 100 MB。')
    try:
        data = base64.b64decode(encoded, validate=True)
    except ValueError as exc:
        raise ValueError('无法读取文件，请重新选择。') from exc
    if len(data) > MAX_BYTES:
        raise ValueError('资料文件不能超过 100 MB。')
    if not data or not check_format(data, suffix):
        raise ValueError('文件为空、格式与扩展名不符或文档受保护。请检查后重试。')
    preview = office_pdf(data, suffix) if suffix in ('.doc', '.docx', '.ppt', '.pptx') else None
    return name, TYPES[suffix], data, preview
