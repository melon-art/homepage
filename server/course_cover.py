"""Generate a single, unsaved illustration on an explicit editor request."""
import base64
import http.client
import json
import os
import threading
import urllib.error
import urllib.parse
import urllib.request


_slot = threading.BoundedSemaphore(1)


class CoverError(Exception):
    pass


def available():
    return bool(os.environ.get('OPENAI_API_KEY', '').strip())


def _model():
    return os.environ.get('COURSE_IMAGE_MODEL', '').strip() or 'gpt-image-2.6-flare'


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


def _request(path, data=None):
    key = os.environ.get('OPENAI_API_KEY', '').strip()
    if not key:
        raise CoverError('服务端未配置 AI 生图，可使用本地生成。')
    if not key.isascii() or not key.isprintable() or ' ' in key:
        raise CoverError('OPENAI_API_KEY 格式有误，请在本机检查密钥。')
    body = json.dumps(data).encode() if data is not None else None
    request = urllib.request.Request('https://api.openai.com/v1/' + path, data=body)
    request.add_unredirected_header('Authorization', 'Bearer ' + key)
    if body is not None:
        request.add_header('Content-Type', 'application/json')
    try:
        # Use the OS/environment proxy settings, including Windows Internet Options.
        opener = urllib.request.build_opener(_NoRedirect())
        with opener.open(request, timeout=120 if body else 15) as response:
            return json.loads(response.read(8 * 1024 * 1024))
    except urllib.error.HTTPError as error:
        error.close()
        message = {
            400: '请检查提示词和服务端模型设置。',
            401: '认证失败，请在本机更新 OPENAI_API_KEY 并重启网站服务。',
            403: '请检查项目的接口和模型访问权限。',
            404: '请检查 COURSE_IMAGE_MODEL 和当前项目可用的模型。',
            429: '请检查生图额度或稍后重试。'
        }.get(error.code, '请稍后重试。')
        raise CoverError(f'OpenAI 请求失败（{error.code}）。' + message) from None
    except (OSError, http.client.HTTPException) as error:
        if isinstance(getattr(error, 'reason', error), TimeoutError):
            raise CoverError('OpenAI 请求超时，请检查网络和系统代理。') from None
        raise CoverError('无法连接 OpenAI，请检查网络和系统代理。') from None
    except ValueError:
        raise CoverError('OpenAI 响应格式异常，请检查网络和系统代理。') from None


def check_connection():
    model = _model()
    result = _request('models/' + urllib.parse.quote(model, safe=''))
    if not isinstance(result, dict) or result.get('id') != model:
        raise CoverError('未能确认所选图片模型，请检查模型配置。')


def generate(prompt):
    if not _slot.acquire(blocking=False):
        raise CoverError('另一张封面正在生成，请稍后重试。')
    try:
        data = {
            'model': _model(),
            'prompt': ('Create one elegant engraved illustration for the lower half of an academic '
                       'clothbound book. Use fine ivory linework on a transparent background. '
                       'Center the composition with clear margins. No mockup, lettering, frame, '
                       'book, text or shadow. Subject and style requested by the editor: ' + prompt),
            'size': '1536x1024', 'background': 'transparent', 'quality': 'low',
            'output_format': 'webp', 'n': 1
        }
        encoded = _request('images/generations', data)['data'][0]['b64_json']
        image = base64.b64decode(encoded, validate=True)
        if image[:4] != b'RIFF' or image[8:12] != b'WEBP' or len(image) > 5 * 1024 * 1024:
            raise CoverError('生成的图片无效或超过 5 MB，请重新生成。')
        return 'data:image/webp;base64,' + encoded
    except (ValueError, KeyError, IndexError, TypeError) as error:
        raise CoverError('生图服务暂时不可用。请稍后重试，或使用本地生成。') from error
    finally:
        _slot.release()


if __name__ == '__main__':
    import argparse
    parser = argparse.ArgumentParser(description='只读检查 OpenAI 图片模型，不发起生图。')
    parser.add_argument('--check', required=True, action='store_true', help='查询模型信息')
    parser.parse_args()
    try:
        check_connection()
    except CoverError as error:
        parser.exit(1, str(error) + '\n')
    print('已连接 OpenAI，所选模型可查询。未生成图片，未检查生图额度。')
