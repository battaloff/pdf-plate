"""Обновление через GitHub Releases.

Рядом с установщиком в релизе лежит latest.json: {version, file, sha256, size, notes}.
Установщик запускается, только если его SHA-256 совпал с указанным.
Прошлые версии берутся из списка выпусков, их SHA-256 считает сам GitHub.
"""
import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
import urllib.request
from version import VERSION, REPO

BASE = os.environ.get('PLATEMARKS_UPDATE_URL') or f'https://github.com/{REPO}/releases/latest/download/'
LIST = f'https://api.github.com/repos/{REPO}/releases?per_page=100'
FILES = f'https://github.com/{REPO}/releases/download/'
SETUP = 'PDF-plate-setup.exe'


def parse(v):
    if not re.fullmatch(r'\d+(\.\d+){1,3}', v or ''):
        raise ValueError(f'непонятный номер версии: {v!r}')
    n = [int(x) for x in v.split('.')]
    return tuple(n + [0] * (4 - len(n)))


def get(url, timeout):
    return urllib.request.urlopen(urllib.request.Request(url, headers={'User-Agent': 'PDF-plate'}), timeout=timeout)


def check():
    """Описание новой версии или None, если стоит последняя."""
    with get(BASE + 'latest.json', 15) as r:
        m = json.loads(r.read(200_000).decode('utf-8'))
    if parse(m['version']) <= parse(VERSION):
        return None
    if not re.fullmatch(r'[\w.-]+\.exe', m['file']) or not re.fullmatch(r'[0-9a-f]{64}', m['sha256']):
        raise ValueError('описание обновления повреждено')
    return m


def versions():
    """Все выпуски, новые сверху: то же описание, что в latest.json, ещё дата и адрес папки с файлом."""
    with get(LIST, 15) as r:
        found = json.loads(r.read(5_000_000).decode('utf-8'))
    out = []
    for x in found:
        v = x.get('tag_name', '').removeprefix('v')
        f = next((a for a in x.get('assets', []) if a.get('name') == SETUP), None)
        h = re.fullmatch(r'sha256:([0-9a-f]{64})', (f or {}).get('digest') or '')
        if x.get('draft') or x.get('prerelease') or not h: continue
        try: n = parse(v)
        except ValueError: continue
        out.append((n, dict(version=v, file=SETUP, sha256=h[1], size=f['size'], notes=x.get('body') or '',
                            date=(x.get('published_at') or '')[:10], base=f'{FILES}v{v}/')))
    return [m for _, m in sorted(out, key=lambda p: p[0], reverse=True)]


def download(m, step=lambda a, b: None, cancelled=lambda: False):
    """Скачать и проверить установщик; вернуть путь."""
    path = os.path.join(tempfile.mkdtemp(prefix='PDF-plate-'), m['file'])
    h, done = hashlib.sha256(), 0
    with get(m.get('base', BASE) + m['file'], 30) as r, open(path, 'wb') as f:
        while chunk := r.read(1 << 18):
            if cancelled():
                break
            f.write(chunk)
            h.update(chunk)
            done += len(chunk)
            step(done, int(m['size']))
    if cancelled() or h.hexdigest() != m['sha256']:
        os.remove(path)
        if cancelled():
            return None
        raise ValueError('файл скачался с ошибкой, контрольная сумма не совпала')
    return path


def install(path):
    """Запустить установщик без вопросов; он сам откроет программу снова."""
    env = {k: v for k, v in os.environ.items() if not k.startswith(('_PYI', '_MEI'))}
    env['PYINSTALLER_RESET_ENVIRONMENT'] = '1'
    cmd = [path, '/SILENT', '/SP-', '/SUPPRESSMSGBOXES', '/NORESTART', '/RELAUNCH']
    here = os.path.dirname(sys.executable)
    if getattr(sys, 'frozen', False) and os.path.exists(os.path.join(here, 'unins000.exe')):
        cmd.append('/DIR=' + here)            # обновлять ту копию, из которой нажали кнопку
    subprocess.Popen(cmd, env=env, close_fds=True, creationflags=0x00000200)


def explain(e):
    if getattr(e, 'code', None) == 404:
        return 'на GitHub пока нет ни одного выпуска'
    if getattr(e, 'code', None) in (403, 429):
        return 'GitHub просит подождать, попробуйте через час'
    if isinstance(e, OSError):
        return 'нет связи с GitHub'
    return str(e)
