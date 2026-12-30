"""Проверки движка: python test_engine.py"""
import io, os, sys, tempfile
import fitz, numpy as np, pikepdf
from PIL import Image, ImageCms
from pikepdf import Name, Array, Dictionary
import convert, engine, marks
sys.stdout.reconfigure(encoding='utf-8')
T = tempfile.mkdtemp()
P = convert.cmyk_profiles(); PROF = P[convert.default_profile(P)]
D = r'C:\Windows\System32\spool\drivers\color'
# на сборочном сервере AdobeRGB нет, там годится любой RGB-профиль
ADOBE = open(next(p for n in ('AdobeRGB1998.icc', 'sRGB Color Space Profile.icm') if os.path.exists(p := os.path.join(D, n))), 'rb').read()
bad = 0


def ok(name, cond, info=''):
    global bad
    bad += not cond
    print('OK  ' if cond else 'FAIL', name, info)


def cmyk_at(path, x, y, page=0, dpi=72):
    p = fitz.open(path)[page].get_pixmap(dpi=dpi, colorspace=fitz.csCMYK)
    return p.pixel(x, y)


def build(path, rotate=0):
    pdf = pikepdf.new(); pdf.add_blank_page(page_size=(600, 400)); pg = pdf.pages[0]
    grad = Image.merge('RGB', [Image.linear_gradient('L').rotate(90 * i) for i in range(3)])
    jb = io.BytesIO(); grad.save(jb, 'JPEG', quality=95)
    icc = pdf.make_stream(ADOBE, N=3); icc4 = pdf.make_stream(open(PROF, 'rb').read(), N=4)
    img = lambda data, cs, w=256, h=256, **k: pdf.make_stream(data, Type=Name.XObject, Subtype=Name.Image, Width=w, Height=h,
                                                          ColorSpace=cs, BitsPerComponent=8, **k)
    j = img(jb.getvalue(), Name.DeviceRGB); j.Filter = Name.DCTDecode
    j.SMask = img(Image.linear_gradient('L').tobytes(), Name.DeviceGray)
    ic = img(Image.new('RGB', (256, 256), (0, 200, 0)).tobytes(), Array([Name.ICCBased, icc]))
    ix = img(bytes([0, 1] * 32), Array([Name.Indexed, Name.DeviceRGB, 1, pikepdf.String(b'\xff\x00\x00\x00\x00\xff')]), 8, 8)
    ck = img(Image.new('RGB', (8, 8), (255, 255, 255)).tobytes(), Name.DeviceRGB, 8, 8, Mask=Array([255, 255] * 3))
    c4 = img(bytes([0, 0, 0, 128] * 64), Array([Name.ICCBased, icc4]), 8, 8)
    f2 = Dictionary(FunctionType=2, Domain=[0, 1], C0=[1, 0, 0], C1=[0, 0, 1], N=1)
    sh = Dictionary(ShadingType=2, ColorSpace=Name.DeviceRGB, Coords=[20, 0, 220, 0], Function=f2)
    spot = pdf.make_indirect(Array([Name.Separation, Name('/PANTONE 485 C'), Name.DeviceRGB,
                                    Dictionary(FunctionType=2, Domain=[0, 1], C0=[1, 1, 1], C1=[.85, .16, .11], N=1)]))
    mform = pdf.make_stream(b'1 1 1 rg 0 0 300 400 re f 0.5 0.5 0.5 rg 300 0 300 400 re f', Type=Name.XObject, Subtype=Name.Form,
                            BBox=[0, 0, 600, 400], Resources=Dictionary(),
                            Group=Dictionary(S=Name.Transparency, CS=Name.DeviceRGB))
    tile = pdf.make_stream(b'0 1 0 rg 0 0 5 5 re f', PatternType=1, PaintType=1, TilingType=1, BBox=[0, 0, 10, 10], XStep=10,
                           YStep=10, Resources=Dictionary())
    inner = pdf.make_stream(b'1 0 0 rg 500 20 40 40 re f', Type=Name.XObject, Subtype=Name.Form, BBox=[0, 0, 600, 400],
                            Resources=Dictionary())
    pg.obj.Resources = Dictionary(
        XObject=Dictionary(J=j, Ic=ic, Ix=ix, Ck=ck, C4=c4, F=inner), Shading=Dictionary(S=sh),
        ColorSpace=Dictionary(Sp=spot, A=Array([Name.ICCBased, icc]), K4=Array([Name.ICCBased, icc4]),
                              L=Array([Name.Lab, Dictionary(WhitePoint=[.9642, 1, .8249], Range=[-128, 127, -128, 127])])),
        Pattern=Dictionary(P=tile),
        ExtGState=Dictionary(M=Dictionary(SMask=Dictionary(S=Name.Luminosity, G=mform)), N=Dictionary(SMask=Name('/None'))))
    pg.obj.Contents = pdf.make_stream(b'''q 100 0 0 100 20 280 cm /J Do Q q 100 0 0 100 140 280 cm /Ic Do Q
q 60 0 0 60 260 300 cm /Ix Do Q q 0 1 0 0 k 340 300 60 60 re f 60 0 0 60 340 300 cm /Ck Do Q q 60 0 0 60 420 300 cm /C4 Do Q
q 20 200 200 40 re W n /S sh Q /Sp cs 1 scn 240 200 40 40 re f /A cs 0 0 1 scn 300 200 40 40 re f
/K4 cs 0 0 1 0 scn 360 200 40 40 re f /L cs 50 0 0 scn 420 200 40 40 re f /Pattern cs /P scn 480 200 40 40 re f
0 0 0 rg 20 140 40 40 re f 0 0 1 RG 4 w 80 140 40 40 re S q /M gs 0 1 1 0 k 200 120 200 40 re f Q
/F Do q q
BI /W 2 /H 1 /CS /RGB /BPC 8 ID \xff\x00\x00\x00\x00\xff EI
''')
    if rotate: pg.obj.Rotate = rotate
    pdf.Root.OutputIntents = Array([Dictionary(Type=Name.OutputIntent, S=Name.GTS_PDFX, DestOutputProfile=icc,
                                               OutputConditionIdentifier=pikepdf.String('sRGB'))])
    pdf.save(path)


src, dst = os.path.join(T, 'слож.pdf'), os.path.join(T, 'out.pdf')
build(src)
rep, inks = engine.analyze(src)
print('   ', rep.text(), inks, rep.warnings)
ok('анализ видит RGB', rep.has_rgb and rep.rgb_images >= 5 and rep.rgb_shadings == 1 and rep.icc >= 2 and rep.intent)
ok('пантон найден', 'PANTONE 485 C' in inks[0])
r = engine.process(src, dst, [], True, PROF)
rep2, inks2 = engine.analyze(dst)
ok('после перевода RGB нет', not rep2.needs, rep2.text() + ' ' + str(r.warnings))
ok('нет ошибок перевода', not r.warnings, str(r.warnings))
ok('пантон сохранён', 'PANTONE 485 C' in inks2[0])
dd = pikepdf.open(dst); txt = '\n'.join(repr(o) if not isinstance(o, pikepdf.Stream) else repr(dict(o)) for o in dd.objects)
ok('в файле нет DeviceRGB/ICCBased', 'DeviceRGB' not in txt and 'ICCBased' not in txt)
ok('чёрный RGB → только K', cmyk_at(dst, 40, 240) == (0, 0, 0, 255), str(cmyk_at(dst, 40, 240)))
a = np.asarray(Image.frombytes('RGB', (600, 400), fitz.open(src)[0].get_pixmap(alpha=False).samples)).astype(int)
b = np.asarray(Image.frombytes('RGB', (600, 400), fitz.open(dst)[0].get_pixmap(alpha=False).samples)).astype(int)
Image.fromarray(np.vstack([a, b]).astype('uint8')).save(os.path.join(sys.argv[1] if len(sys.argv) > 1 else T, 'compare.png'))
ok('маска прозрачности не изменилась', abs(a[260, 220] - b[260, 220]).max() < 4 and abs(a[260, 380] - b[260, 380]).max() < 4,
   f'{a[260, 380]} {b[260, 380]}')
exp = convert.Color(PROF).rgb((0, 0xC8 / 255, 0), ADOBE)
got = cmyk_at(dst, 190, 60)
ok('ICC-картинка: AdobeRGB учтён', all(abs(e * 255 - g) <= 3 for e, g in zip(exp, got)), f'{exp} {got}')
# JPEG: сравнить с прямым переводом
doc = pikepdf.open(dst); X = doc.pages[0].Resources.XObject.J
px = fitz.Pixmap(fitz.open(dst), X.objgen[0]).pixel(128, 10)
sd = pikepdf.open(src); s0 = fitz.Pixmap(fitz.open(src), sd.pages[0].Resources.XObject.J.objgen[0]).pixel(128, 10)
e = [round(v * 255) for v in convert.Color(PROF).rgb([v / 255 for v in s0])]
ok('JPEG не инвертирован', all(abs(x - y) < 12 for x, y in zip(px, e)), f'{px} {e}')

# разметка
for rot in (0, 90, 180, 270):
    src, dst = os.path.join(T, f'src{rot}.pdf'), os.path.join(T, f'out{rot}.pdf')
    q = pikepdf.new(); q.add_blank_page(page_size=(700, 500)); q.pages[0].obj.Rotate = rot
    q.pages[0].obj.CropBox = Array([50, 40, 650, 440]); q.save(src); q.close()
    engine.process(src, dst, marks.default_elements(), True, PROF)
    pg = fitz.open(dst)[0]
    pm = pg.get_pixmap(dpi=144, colorspace=fitz.csGRAY)
    A = np.frombuffer(pm.samples, np.uint8).reshape(pm.h, pm.w)
    k = 2; w, h = pg.rect.width, pg.rect.height
    band = A[int((h - 48) * k):int((h - 29) * k)]
    xs = np.where((band < 200).any(axis=0))[0] / k
    end = xs[xs < w / 2 - 135].max()
    ok(f'поворот {rot}: конец клина в 50 мм от середины', abs(end - (w / 2 - 50 * marks.MM)) < 1, f'{end:.1f}')
    ok(f'поворот {rot}: линейка у правого края', xs.max() > w - 1.5)
    pm.save(os.path.join(T, f'rot{rot}.png'))

# клин на выходе байт в байт
a = pikepdf.open('assets/wedge.pdf'); b = pikepdf.open(dst)
fa = {k: v.read_bytes() for k, v in a.pages[0].Resources.XObject.items()}
w = b.pages[0].Resources.XObject['/PlateMark0']
ok('клин байт в байт', fa == {k: v.read_bytes() for k, v in w.Resources.XObject.items()} and
   a.pages[0].Contents.read_bytes().strip() == w.read_bytes().strip())
ok('клин: краска All', str(w.Resources.ColorSpace.CS1[1]) == '/All')

# описание файла (XMP): обычное и испорченное
for nm, xmp in (('обычное', b'<?xpacket begin="" id="W5M0MpCehiHzreSzNTczkc9d"?><x:xmpmeta xmlns:x="adobe:ns:meta/"><rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#"><rdf:Description rdf:about="" xmlns:pdf="http://ns.adobe.com/pdf/1.3/"><pdf:PDFVersion>1.4</pdf:PDFVersion></rdf:Description></rdf:RDF></x:xmpmeta><?xpacket end="w"?>'),
                ('испорченное', b'<x:xmpmeta <<< \xff\xfe')):
    sx, dx = os.path.join(T, f'xmp_{nm}.pdf'), os.path.join(T, f'xmp_{nm}_out.pdf')
    q = pikepdf.new(); q.add_blank_page(page_size=(700, 500))
    q.Root.Metadata = q.make_stream(xmp, Type=Name.Metadata, Subtype=Name.XML); q.save(sx, fix_metadata_version=False); q.close()
    engine.process(sx, dx, marks.default_elements(), True, PROF)
    ok(f'XMP {nm}: файл записан', os.path.getsize(dx) > 1000)

# логотип, свой текст, общий Resources у страниц
logo = os.path.join(T, 'logo.png'); Image.new('RGBA', (200, 100), (0, 0, 255, 128)).save(logo)
dst = os.path.join(T, 'logo_out.pdf')
els = [marks.new_image(logo), marks.new_text(), dict(marks.new_image(os.path.join(T, 'слож.pdf')), obj='UL', ref='UL', rotation=30)]
engine.process(src, dst, els, False, PROF)
ok('логотип и текст ставятся', len((z := pikepdf.open(dst)).pages[0].Resources.XObject) == 3)
try:
    engine.process(src, src, els, False, PROF); ok('исходник не перезаписывается', False)
except engine.PdfError: ok('исходник не перезаписывается', True)
if len(sys.argv) > 2:                          # тот же набор через собранный exe
    import subprocess
    for f in ('слож.pdf', 'xmp_обычное.pdf', 'xmp_испорченное.pdf'):
        o = os.path.join(T, 'exe_' + f)
        rc = subprocess.run([sys.argv[2], '--process', os.path.join(T, f), o], timeout=60).returncode
        ok('exe: ' + f, rc == 0 and os.path.exists(o) and not engine.analyze(o)[0].needs, f'код {rc}')
print('ИТОГ:', 'всё прошло' if not bad else f'ошибок {bad}')
sys.exit(bad)
