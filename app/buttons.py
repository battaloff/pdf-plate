"""Кнопки размеров: забрать из Quite Imposing, хранить у себя, передать коллеге одним файлом."""
import glob
import hashlib
import io
import json
import os
import re
import shutil
import xml.etree.ElementTree as ET
import zipfile
import impose

QUITE = os.environ.get('PLATEMARKS_QUITE') or os.path.join(os.environ.get('APPDATA', ''), 'Quite', 'Preferences')


def local(path):
    """Имя копии подложки: понятное и без совпадений."""
    base = re.sub(r'[^\w .+()-]', '_', re.split(r'[\\/]', path)[-1])
    return hashlib.sha256(path.lower().encode()).hexdigest()[:8] + ' ' + base


def paths(steps):
    return [q for s in steps for q in (s['p'].get('Path'), (s['p'].get('Page') or {}).get('Path') if isinstance(s['p'].get('Page'), dict) else None) if q]


class Store:
    def __init__(self, home):
        self.dir = os.path.join(home, 'buttons')
        self.file = os.path.join(self.dir, 'buttons.json')
        self.items = []
        try:
            with open(self.file, encoding='utf-8') as f:
                self.items = check(json.load(f))
        except (OSError, ValueError):
            pass

    def find(self, path):
        """Подложка: сначала ваш файл (вдруг его поправили), потом сохранённая копия."""
        for p in (path, os.path.join(self.dir, local(path))):
            if os.path.isfile(p):
                return p

    def save(self, items, templates):
        """templates: имя копии → байты или путь."""
        os.makedirs(self.dir, exist_ok=True)
        for name, data in templates.items():
            dst = os.path.join(self.dir, name)
            if isinstance(data, bytes):
                with open(dst, 'wb') as f: f.write(data)
            else:
                shutil.copyfile(data, dst)
        with open(self.file + '.new', 'w', encoding='utf-8') as f:
            json.dump(items, f, ensure_ascii=False, indent=1)
        os.replace(self.file + '.new', self.file)
        self.items = items

    def change(self, items):
        self.save(items, {})

    def missing(self):
        return sorted({re.split(r'[\\/]', q)[-1] for b in self.items for q in paths(b['steps']) if not self.find(q)})

    def from_quite(self):
        """Забрать кнопки заново. Свои кнопки, клавиши и то, что скрыто, остаются."""
        items = read_quite()
        off = {json.dumps(b['steps'], sort_keys=True) for b in self.items if b.get('hidden')}
        keys = {json.dumps(b['steps'], sort_keys=True): b['key'] for b in self.items if b.get('key')}
        for b in items:
            k = json.dumps(b['steps'], sort_keys=True)
            if k in off: b['hidden'] = True
            if k in keys: b['key'] = keys.pop(k)
        items += [b for b in self.items if b.get('own')]
        t = {local(q): q for b in items for q in paths(b['steps']) if os.path.isfile(q)}
        self.save(items, t)

    def export(self, dst):
        with zipfile.ZipFile(dst, 'w', zipfile.ZIP_DEFLATED) as z:
            z.writestr('buttons.json', json.dumps(self.items, ensure_ascii=False, indent=1))
            for q in {q for b in self.items for q in paths(b['steps'])}:
                p = self.find(q)
                if p: z.write(p, 'templates/' + local(q))

    def load(self, src):
        try:
            with zipfile.ZipFile(src) as z:
                items = check(json.loads(z.read('buttons.json')))
                want = {local(q) for b in items for q in paths(b['steps'])}
                t = {n[10:]: z.read(n) for n in z.namelist() if n.startswith('templates/') and n[10:] in want}
        except (KeyError, ValueError, zipfile.BadZipFile):
            raise ValueError('это не файл с кнопками')
        self.save(items, t)


def size_button(name, w, h):
    """Своя кнопка: лист w × h мм, страница по центру."""
    k = 72 / 25.4
    return dict(group='СВОИ', name=name, own=True, steps=[dict(cmd='PageSizes', p=dict(WhatSize='Custom', Scale='None', Action='AllSame',
                Rotate='None', FixedSize=dict(Width=f'{w * k:.4f}', Height=f'{h * k:.4f}')))])


def check(items):
    if not isinstance(items, list) or not items:
        raise ValueError('пусто')
    for b in items:
        if not (isinstance(b.get('group'), str) and isinstance(b.get('name'), str) and b['steps'] and
                all(isinstance(s['cmd'], str) and isinstance(s['p'], dict) for s in b['steps'])):
            raise ValueError('повреждено')
    return items


# ---------- чтение настроек Quite ----------
def tree(path):
    def val(e):
        t = e.tag.split('}')[-1]
        if t == 'DICT':
            it = e.find('{*}ITEMS')
            return {c.get('N'): val(c) for c in (it if it is not None else [])}
        return e.text or ''
    root = ET.parse(path).getroot().find('{*}ITEMS')
    return {c.get('N'): val(c) for c in root}


def newest(stem):
    f = [p for p in glob.glob(os.path.join(QUITE, stem + '*.xml')) if re.fullmatch(stem + r'\d*\.xml', os.path.basename(p))]
    return max(f, key=lambda p: int('0' + re.sub(r'\D', '', os.path.basename(p)))) if f else None


def available():
    return bool(newest('qipanels') and newest('qiplusmemory'))


def read_quite():
    """Кнопки последовательностей (CS) с панели управления Quite, в том же порядке."""
    a, b = newest('qipanels'), newest('qiplusmemory')
    if not a or not b:
        raise ValueError('на этом ПК нет настроек Quite Imposing Plus')
    try:
        panels = tree(a)['Panels']['Panels']
        memory = {}
        for c in tree(b)['Memory'].values():
            if isinstance(c, dict):
                for i in c['Item'].values():
                    if isinstance(i, dict): memory.setdefault((c.get('Name'), i.get('Name') or ''), i)
    except (KeyError, TypeError, AttributeError, ET.ParseError):
        raise ValueError('настройки Quite Imposing не читаются')
    out = []
    for p in panels.values():
        for line in p.get('Lines', '').split('\n') if isinstance(p, dict) else []:
            c = line.split('\t')
            if c[0] != 'CS' or len(c) < 4:
                continue
            it = memory.get((c[2], c[3]))
            seq = [(k, s) for k, s in ((it or {}).get('Item') or {}).items() if isinstance(s, dict) and 'Command' in s]
            steps = [dict(cmd=s['Command'], p=s.get('Params') or {}) for _, s in sorted(seq, key=lambda x: int(x[0]))]
            if steps:
                out.append(dict(group=c[2], name=' '.join(c[1].replace('&&', '&').split()), steps=steps))
    if not out:
        raise ValueError('на панели Quite Imposing нет своих кнопок')
    return out


def problem(b):
    return next((w for w in (impose.problem(s['cmd'], s['p']) for s in b['steps']) if w), None)
