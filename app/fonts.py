"""Шрифты в PDF: что не встроено, встроить из Windows, оставить только нужные буквы (Subset Font).

Встраивается только тот же самый шрифт и только если ширины букв совпали с записанными в файле.
Иначе текст может поехать, поэтому такой шрифт остаётся как был и попадает в предупреждения.
"""
import glob
import io
import os
import re
import fitz
import pikepdf
from pikepdf import Array, Dictionary, Name

STD = {'helvetica': 'arial', 'times': 'timesnewroman', 'courier': 'couriernew'}
WORDS = r'(bold|italic|oblique|roman|regular)'


def base(name):
    return re.sub(r'^[A-Z]{6}\+', '', name)


def used(doc):
    """Шрифты, на которые ссылаются страницы: xref → (имя, встроен, урезан, тип)."""
    out = {}
    for i in range(len(doc)):
        for x, ext, typ, bf, *_ in doc.get_page_fonts(i, full=True):
            if typ != 'Type3' and x:
                out[x] = (base(bf), ext != 'n/a', '+' in bf, typ)
    return out


def summary(doc):
    f = used(doc).values()
    return dict(total=len({a[0] for a in f}), missing=sorted({a[0] for a in f if not a[1]}), full=sorted({a[0] for a in f if a[1] and not a[2]}))


# ---------- шрифты Windows ----------
def norm(s):
    return re.sub(r'[^a-z0-9а-яё]', '', s.lower())


_installed = None


def installed():
    """{имя PostScript: (файл, номер)} и {(семейство, жирный, курсив): …}."""
    global _installed
    if _installed is None:
        from fontTools.ttLib import TTFont, TTCollection
        ps, fam = {}, {}
        dirs = [os.path.join(os.environ.get('SystemRoot', r'C:\Windows'), 'Fonts'),
                os.path.join(os.environ.get('LOCALAPPDATA', ''), 'Microsoft', 'Windows', 'Fonts')]
        for p in (p for d in dirs for p in glob.glob(os.path.join(d, '*')) if p.lower().endswith(('.ttf', '.ttc', '.otf'))):
            try:
                n = len(TTCollection(p, lazy=True).fonts) if p.lower().endswith('.ttc') else 1
                for i in range(n):
                    with TTFont(p, fontNumber=i, lazy=True) as f:
                        if 'fvar' in f or 'glyf' not in f:
                            continue                                   # переменные и CFF-шрифты не встраиваем
                        g = lambda k: f['name'].getDebugName(k) or ''
                        st = g(2).lower()
                        ps.setdefault(norm(g(6)), (p, i))
                        if st in ('regular', 'bold', 'italic', 'bold italic'):
                            fam.setdefault((norm(g(1)), 'bold' in st, 'italic' in st), (p, i))
            except Exception:
                continue
        _installed = ps, fam
    return _installed


def match(name):
    """Файл шрифта и признак замены (Helvetica → Arial)."""
    ps, fam = installed()
    if norm(name) in ps:
        return ps[norm(name)], False
    family, _, style = name.replace('-', ',').partition(',')
    if re.sub(WORDS, '', re.sub(r'(ps)?mt$', '', style.lower())).strip(' ,-'):
        return None, False                                             # Light, Condensed и прочее — только точное имя
    fm = re.sub(r'(ps)?(mt)?$', '', norm(family))
    sub = fm in STD
    return fam.get((STD.get(fm, fm), 'bold' in style.lower(), bool(re.search('italic|oblique', style.lower())))), sub


# ---------- встраивание ----------
def code_map(f):
    """Код символа → Юникод для простого шрифта; None — своя кодировка."""
    from fontTools import agl
    from fontTools.encodings.StandardEncoding import StandardEncoding
    e = f.get('/Encoding')
    b = e if isinstance(e, Name) else e.get('/BaseEncoding') if isinstance(e, Dictionary) else None
    codec = {'/WinAnsiEncoding': 'cp1252', '/MacRomanEncoding': 'mac_roman'}.get(str(b)) if b is not None else None
    if b is not None and not codec:
        return None
    if codec:
        m = {c: bytes([c]).decode(codec, 'ignore') for c in range(32, 256)}
    elif str(f.Subtype) == '/Type1' and norm(re.split('[-,]', base(str(f.BaseFont)[1:]))[0]) in STD:
        m = {c: agl.toUnicode(n) for c, n in enumerate(StandardEncoding) if n != '.notdef'}
    else:
        return None
    if isinstance(e, Dictionary):
        c = 0
        for v in e.get('/Differences', []):
            if isinstance(v, Name):
                m[c] = agl.toUnicode(str(v)[1:]); c += 1
            else:
                c = int(v)
    return {c: u for c, u in m.items() if len(u) == 1}


def cid_widths(d):
    out, w, i = {}, list(d.get('/W', [])), 0
    while i < len(w) - 1:
        if isinstance(w[i + 1], Array):
            for k, v in enumerate(w[i + 1]): out[int(w[i]) + k] = float(v)
            i += 2
        else:
            for c in range(int(w[i]), min(int(w[i + 1]), int(w[i]) + 70000) + 1): out[c] = float(w[i + 2])
            i += 3
    return out


def agree(pairs):
    pairs = list(pairs)
    return bool(pairs) and sum(abs(a - b) <= 3 for a, b in pairs) >= .97 * len(pairs)


def descriptor(pdf, tt, name, stream, old=None):
    k = 1000 / tt['head'].unitsPerEm
    h, o = tt['head'], tt['OS/2']
    it = tt['post'].italicAngle
    d = old if isinstance(old, Dictionary) else pdf.make_indirect(Dictionary(Type=Name.FontDescriptor))
    d.FontName, d.FontFile2 = Name('/' + name), stream
    d.FontBBox = Array([round(v * k) for v in (h.xMin, h.yMin, h.xMax, h.yMax)])
    d.Ascent, d.Descent = round(tt['hhea'].ascent * k), round(tt['hhea'].descent * k)
    d.CapHeight = round((getattr(o, 'sCapHeight', 0) or o.sTypoAscender) * k)
    d.ItalicAngle, d.StemV = round(it, 1), 80 if o.usWeightClass < 600 else 140
    d.Flags = 32 | (1 if tt['post'].isFixedPitch else 0) | (64 if it else 0)
    return d


def embed_one(pdf, f, files):
    from fontTools.ttLib import TTFont
    name = base(str(f.BaseFont)[1:])
    where, sub = match(name)
    if not where:
        return 'нет в Windows'
    if where not in files:
        tt = TTFont(where[0], fontNumber=where[1])
        if tt['OS/2'].fsType & 0xF == 2 or tt['OS/2'].fsType & 0x200:
            files[where] = None
        else:
            b = io.BytesIO(); tt.save(b, reorderTables=False)
            files[where] = tt, pdf.make_indirect(pdf.make_stream(b.getvalue(), Length1=len(b.getvalue())))
    if files[where] is None:
        return 'автор шрифта запретил встраивание'
    tt, stream = files[where]
    k, hm, cmap = 1000 / tt['head'].unitsPerEm, tt['hmtx'].metrics, tt.getBestCmap() or {}
    if str(f.Subtype) == '/Type0':
        d = f.DescendantFonts[0]
        if str(d.Subtype) != '/CIDFontType2' or str(f.get('/Encoding')) not in ('/Identity-H', '/Identity-V') or \
                str(d.get('/CIDSystemInfo', Dictionary()).get('/Ordering', '')) != 'Identity' or isinstance(d.get('/CIDToGIDMap'), pikepdf.Stream):
            return 'составной шрифт с особой кодировкой'
        order = tt.getGlyphOrder()
        if not agree((v, hm[order[c]][0] * k) if c < len(order) else (0, 9e9) for c, v in cid_widths(d).items()):
            return 'в Windows другая версия этого шрифта'
        d.FontDescriptor = descriptor(pdf, tt, name, stream, d.get('/FontDescriptor'))
        d.FontDescriptor.Flags = 4
        d.CIDToGIDMap = Name.Identity
        return None
    codes = code_map(f)
    if codes is None:
        return 'своя кодировка букв'
    if '/Widths' in f:
        a = int(f.get('/FirstChar', 0))
        pairs = [(float(v), hm[cmap[ord(codes[a + i])]][0] * k if ord(codes[a + i]) in cmap else 9e9)
                 for i, v in enumerate(f.Widths) if a + i in codes and float(v) > 0]
        if not agree(pairs):
            return 'в Windows другая версия этого шрифта'
    else:
        f.FirstChar, f.LastChar = 32, 255
        f.Widths = Array([round(hm[cmap[ord(codes[c])]][0] * k) if c in codes and ord(codes[c]) in cmap else 0 for c in range(32, 256)])
    if '/Encoding' not in f:                                           # у Helvetica и других стандартных её могло не быть
        f.Encoding = pdf.make_indirect(Dictionary(Type=Name.Encoding, Differences=Array(
            [v for c, u in sorted(codes.items()) for v in (c, Name('/' + _name(u)))])))
    new = re.sub(r'[^\x21-\x7e]', '', tt['name'].getDebugName(6) or name) if sub else name
    f.Subtype, f.BaseFont = Name.TrueType, Name('/' + new)
    f.FontDescriptor = descriptor(pdf, tt, new, stream, f.get('/FontDescriptor'))
    return ('ok', new) if sub else None


def _name(u):
    from fontTools.agl import UV2AGL
    return UV2AGL.get(ord(u), f'uni{ord(u):04X}')


def embed(pdf, doc):
    """Встроить недостающие. Возвращает (сделано, предупреждения)."""
    done, bad, files = [], [], {}
    for x, (name, have, _, _) in used(doc).items():
        if have:
            continue
        try:
            why = embed_one(pdf, pdf.get_object(x, 0), files)
        except Exception as e:
            why = f'не разобран ({type(e).__name__})'
        if isinstance(why, tuple):
            bad.append(f'шрифт {name} заменён на {why[1]}: в Windows его нет, ширина букв та же')
        if why is None or isinstance(why, tuple):
            done.append(name)
        else:
            bad.append(f'шрифт {name} не встроен: {why}')
    return sorted(set(done)), sorted(set(bad))


# ---------- только нужные буквы ----------
def picture(doc, i):
    p = doc[i]
    k = 1800 / max(p.rect.width, p.rect.height, 1)
    m = p.get_pixmap(matrix=fitz.Matrix(k, k), colorspace=fitz.csGRAY, alpha=False)
    return m.samples


def subset(src, dst, progress=lambda i, n: None):
    """Оставить в шрифтах только использованные буквы. Страницы сравниваются до и после; отличие — отказ.
    Возвращает список урезанных шрифтов; пустой — файл уже в порядке и dst не создан."""
    doc = fitz.open(src)
    try:
        todo = {x: v[0] for x, v in used(doc).items() if v[1] and not v[2]}
        if not todo:
            return []
        pages = [i for i in range(len(doc)) if any(f[0] in todo for f in doc.get_page_fonts(i, full=True))]
        doc.subset_fonts()
        doc.save(dst, garbage=1, deflate=True)
    finally:
        doc.close()
    a, b = fitz.open(src), fitz.open(dst)
    try:
        same = len(a) == len(b)
        for n, i in enumerate(pages if same else []):
            progress(n, len(pages))
            if picture(a, i) != picture(b, i):
                same = False
                break
        left = {v[0] for v in used(b).values() if v[1] and not v[2]} if same else set()
    finally:
        a.close(); b.close()
    if not same:
        os.remove(dst)
        raise ValueError('после сокращения шрифтов страница выглядит иначе')
    return sorted(set(todo.values()) - left)
