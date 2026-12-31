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
rep, inks, _ = engine.analyze(src)
print('   ', rep.text(), inks, rep.warnings)
ok('анализ видит RGB', rep.has_rgb and rep.rgb_images >= 5 and rep.rgb_shadings == 1 and rep.icc >= 2 and rep.intent)
ok('пантон найден', 'PANTONE 485 C' in inks[0])
r = engine.process(src, dst, [], True, PROF)
rep2, inks2, _ = engine.analyze(dst)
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

# ---- шаги Quite Imposing: выдуманные кнопки ----
import buttons, fonts, impose, fitz as F
MMx = marks.MM
wh = lambda p, i=0: [round(v, 1) for v in (lambda b: ((b[2] - b[0]) / MMx, (b[3] - b[1]) / MMx))(marks.page_box(p.pages[i]))]
D = lambda q: ''.join('<R N="%s">%s</R>' % (k, v) if not isinstance(v, dict) else '<DICT N="%s"><ITEMS>%s</ITEMS></DICT>' % (k, D(v)) for k, v in q.items())
qd = os.path.join(T, 'quite'); os.makedirs(qd, exist_ok=True)
back = os.path.join(T, 'подложка.pdf'); q = pikepdf.new(); q.add_blank_page(page_size=(500 * MMx, 400 * MMx)); q.pages[0].Contents = q.make_stream(b'0 0 0 1 k 0 0 20 20 re f'); q.save(back); q.close()
steps = {'0': dict(Command='PageSizes', Params=dict(WhatSize='Custom', Scale='None', Action='AllSame', Rotate='None', FixedSize=dict(Width=300 * MMx, Height=200 * MMx))),
         '1': dict(Command='TrimAndShift', Params=dict(Trim='Bigger', TrimBy=10 * MMx, TrimEdge='Bottom', Shift='None', Normalise='No')),
         '2': dict(Command='PageTools', Params=dict(Action='RotatePages', Rotate='R90', Orientation='All')),
         '3': dict(Command='Nup', Params=dict(Page=dict(Type='Background', Path=back), SheetAlign='BL', PageAlign='C'))}
wrap = lambda q: '<?xml version="1.0"?><DICT><ITEMS>' + D(q) + '</ITEMS></DICT>'
open(os.path.join(qd, 'qipanels5.xml'), 'w', encoding='utf-8').write(wrap(dict(Panels=dict(Panels={'0': dict(Lines='CS\tПроба 1\tГРУППА\tшаги')}))))
open(os.path.join(qd, 'qiplusmemory5.xml'), 'w', encoding='utf-8').write(wrap(dict(Memory={'0': dict(Name='ГРУППА', Item={'0': dict(Name='шаги', Item=steps)})})))
buttons.QUITE = qd; st = buttons.Store(os.path.join(T, 'home')); st.from_quite()
ok('кнопка Quite прочитана', [(b['group'], b['name'], len(b['steps'])) for b in st.items] == [('ГРУППА', 'Проба 1', 4)] and not buttons.problem(st.items[0]), str(st.items)[:80])
one = os.path.join(T, 'лист.pdf'); d = F.open(); g = d.new_page(width=280 * MMx, height=180 * MMx); g.insert_text((50, 50), 'Text', fontname='helv'); g.draw_rect((9, 9, 30, 30), fill=(1, 0, 0)); d.save(one); d.close()
for n, want in ((1, [300, 200]), (2, [300, 210]), (3, [300, 210]), (4, [500, 400])):
    o = os.path.join(T, f'шаг{n}.pdf'); r = engine.run(one, o, [dict(do='quite', name='Проба', steps=st.items[0]['steps'][:n])], 'лист', st.find)
    with pikepdf.open(o) as p: ok(f'шагов {n}: размер листа', wh(p) == want or (n == 3 and marks.page_rotation(p.pages[0]) in (90, 270)), f'{wh(p)}')
os.rename(back, back + '.x'); engine.run(one, o, [dict(do='quite', name='П', steps=st.items[0]['steps'])], 'лист', st.find); ok('подложка берётся из копии', True)
try: engine.run(one, os.path.join(T, 'нет.pdf'), [dict(do='quite', name='П', steps=st.items[0]['steps'])], 'лист', lambda p: None); ok('без подложки отказ', False)
except engine.PdfError as e: ok('без подложки отказ', 'не найдена подложка' in str(e) and not os.path.exists(os.path.join(T, 'нет.pdf')), str(e))
ok('незнакомый шаг не выполняется', impose.problem('PageSizes', dict(WhatSize='Custom', Scale='Fit', FixedSize=dict(Width=1, Height=1))) is not None)
o = os.path.join(T, 'цепочка.pdf')
r = engine.run(one, o, [dict(do='quite', name='700-500', steps=buttons.size_button('x', 700, 500)['steps']), dict(do='cmyk', profile=PROF), dict(do='embed'), dict(do='subset'),
                        dict(do='marks', elements=marks.default_elements(), profile=PROF)], 'Имя заказа', st.find)
with F.open(o) as d, pikepdf.open(o) as p:
    f = fonts.summary(d)
    ok('цепочка: размер, CMYK, шрифты, подписи', wh(p) == [700, 500] and not engine.analyze(o)[0].needs and not f['missing'] and not f['full'] and len(r['done']) == 5, str(r))
# чёрный оверпринт: что берётся и что нет; формы считает seps
import over, seps
q = pikepdf.new(); q.add_blank_page(page_size=(600, 100)); p = q.pages[0]
fm = q.make_stream(b'0 0 30 50 re f', Type=Name.XObject, Subtype=Name.Form, BBox=[0, 0, 30, 50], Resources=Dictionary())
bk = Array([Name.Separation, Name.Black, Name.DeviceGray, Dictionary(FunctionType=2, Domain=[0, 1], C0=[1], C1=[0], N=1)])
p.Resources = Dictionary(XObject=Dictionary(F=fm), ColorSpace=Dictionary(K=bk, G=Array([Name.ICCBased, q.make_stream(b'x', N=1)])))
want = [(b'0 g', 100, 100), (b'0 0 0 1 k', 100, 100), (b'0 0 0 .98 k', 100, 98), (b'0 0 0 .97 k', 0, 97), (b'.5 0 0 1 k', 50, 100), (b'/G cs 0 sc', 100, 100), (b'.5 sc', 0, 50),
        (b'/K cs 1 scn', 100, 100), (b'0 0 0 0 k', 0, 0), (b'0 g', 100, 100), (b'0 1 0 0 k', 0, 0)]
body = b'1 0 0 0 k 0 0 600 100 re f\n'
for i, (c, _, _) in enumerate(want):
    body += c + b' %d 10 30 50 re f\n' % (10 + 50 * i) if i < 9 else b'q ' + c + b' 1 0 0 1 %d 10 cm /F Do Q\n' % (10 + 50 * i)
p.Contents = q.make_stream(body); o1, o2 = os.path.join(T, 'ов1.pdf'), os.path.join(T, 'ов2.pdf'); q.save(o1); q.close()
r = engine.run(o1, o2, [dict(do='over', least=.98)], 'x'); pl = seps.Plates(o2, 0, PROF); a = pl.planes(1)[0]; pl.close()
got = [(round(a[60, 25 + 50 * i][0] / 2.55), round(a[60, 25 + 50 * i][3] / 2.55)) for i in range(len(want))]
ok('чёрный оверпринт', got == [w[1:] for w in want], f'{got} {r["done"]}')
q = pikepdf.new(); q.add_blank_page(page_size=(100, 100))
q.pages[0].Resources = Dictionary(ColorSpace=Dictionary({f'/{k}': Array([Name.Separation, Name(f'/PANTONE {k}'), Name.DeviceCMYK, Dictionary(FunctionType=2, Domain=[0, 1], C0=[0] * 4, C1=[0, 1, 0, 0], N=1)]) for k in ('G', 'RGB', 'CMYK', 'I')}))
q.pages[0].Contents = q.make_stream(b''.join(b'/%s cs 1 scn 0 0 9 9 re f ' % k for k in (b'G', b'RGB', b'CMYK', b'I'))); o = os.path.join(T, 'имена.pdf'); q.save(o); q.close()
r = engine.analyze(o)[0]; ok('пантоны под именами /G, /RGB, /CMYK, /I', len(r.spots) == 4 and not r.needs, str(r.spots))
ok('второй раз менять нечего', engine.run(o2, os.path.join(T, 'ов3.pdf'), [dict(do='over', least=.98)], 'x')['done'] == [])
ok('поиск RGB: доля листа', engine.rgb_mask(o1, 0, os.path.join(T, 'м.png')) == 0 and .0005 < engine.rgb_mask(one, 0, os.path.join(T, 'м.png')) < .02)
ok('рабочие файлы убраны', not [n for n in os.listdir(T) if n.endswith(('.step', '.part'))])
if len(sys.argv) > 2:                          # тот же набор через собранный exe
    import subprocess
    for f in ('слож.pdf', 'xmp_обычное.pdf', 'xmp_испорченное.pdf'):
        o = os.path.join(T, 'exe_' + f)
        rc = subprocess.run([sys.argv[2], '--process', os.path.join(T, f), o], timeout=60).returncode
        ok('exe: ' + f, rc == 0 and os.path.exists(o) and not engine.analyze(o)[0].needs, f'код {rc}')
print('ИТОГ:', 'всё прошло' if not bad else f'ошибок {bad}')
sys.exit(bad)
