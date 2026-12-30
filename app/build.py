"""Сборка: python app/build.py            → dist/PDF-plate (папка программы)
           python app/build.py --setup    → ещё и dist/PDF-plate-setup.exe и dist/latest.json (нужен Inno Setup 6)"""
import hashlib
import json
import os
import subprocess
import sys
import tempfile
import PyInstaller.__main__ as pi
from version import VERSION

APP = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(APP)
DIST = os.path.join(ROOT, 'dist')

tmp = tempfile.mkdtemp()
n = ([int(x) for x in VERSION.split('.')] + [0, 0, 0])[:4]
info = os.path.join(tmp, 'version.txt')
with open(info, 'w', encoding='utf-8') as f:
    f.write(f"""VSVersionInfo(ffi=FixedFileInfo(filevers={tuple(n)}, prodvers={tuple(n)}, mask=0x3f, flags=0, OS=0x40004, fileType=1,
subtype=0, date=(0, 0)), kids=[StringFileInfo([StringTable('041904B0', [StringStruct('FileDescription', 'PDF на пластину'),
StringStruct('FileVersion', '{VERSION}'), StringStruct('ProductName', 'PDF на пластину'), StringStruct('ProductVersion', '{VERSION}')])]),
VarFileInfo([VarStruct('Translation', [1049, 1200])])])""")
args = ['--noconfirm', '--onedir', '--windowed', '--name', 'PDF-plate', '--icon', os.path.join(APP, 'assets', 'icon.ico'),
        '--version-file', info, '--add-data', os.path.join(APP, 'assets') + os.pathsep + 'assets',
        '--hidden-import', 'lxml.etree', '--collect-submodules', 'pikepdf',
        '--distpath', DIST, '--workpath', tmp, '--specpath', tmp]
for m in ('tkinter', 'matplotlib', 'scipy', 'pandas', 'IPython', 'PyQt6.QtWebEngineCore', 'PyQt6.QtQml'):
    args += ['--exclude-module', m]
pi.run(args + [os.path.join(APP, 'app.py')])

if '--setup' in sys.argv:
    dirs = [os.path.join(os.environ.get(v, ''), *s) for v, s in (('ProgramFiles(x86)', ('Inno Setup 6',)),
            ('ProgramFiles', ('Inno Setup 6',)), ('LOCALAPPDATA', ('Programs', 'Inno Setup 6')))]
    iscc = next((p for d in dirs if os.path.exists(p := os.path.join(d, 'ISCC.exe'))), None)
    if not iscc:
        sys.exit('Не найден Inno Setup 6 (ISCC.exe)')
    subprocess.run([iscc, '/Qp', f'/DPlateVer={VERSION}', os.path.join(ROOT, 'installer', 'setup.iss')], check=True)
    setup = os.path.join(DIST, 'PDF-plate-setup.exe')
    data = open(setup, 'rb').read()
    notes = open(os.path.join(ROOT, 'CHANGES.md'), encoding='utf-8').read()
    head = f'## {VERSION}'
    if head not in notes:
        sys.exit(f'В CHANGES.md нет раздела «{head}»')
    notes = notes.split(head, 1)[1].split('\n## ', 1)[0].strip()
    with open(os.path.join(DIST, 'latest.json'), 'w', encoding='utf-8') as f:
        json.dump(dict(version=VERSION, file=os.path.basename(setup), sha256=hashlib.sha256(data).hexdigest(), size=len(data),
                       notes=notes), f, ensure_ascii=False, indent=1)
    with open(os.path.join(DIST, 'notes.md'), 'w', encoding='utf-8') as f:
        f.write(notes + '\n')
    print(f'Готово: {setup}, {len(data) / 1e6:.0f} МБ')
