"""Одноразово: достаёт клин CTP и линейку из списка действий PitStop (.eal) в assets/.
Клин переносится как есть (1-битные маски, Separation All), без пересчёта."""
import sys, os
import pikepdf
from pikepdf import Name, Array, Dictionary, Operator
here = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, here)

src = pikepdf.open(sys.argv[1])
page = src.pages[1]
ins = list(pikepdf.parse_content_stream(page))
ids = []
cur = None
groups = {}
for op in ins:
    o = str(op.operator)
    if o == 'BDC' and str(op.operands[0]) == '/FICL:Repository':
        cur = str(op.operands[1]['/ID'])
        groups.setdefault(cur, [])
# клин: всё от первой обрезки до последней картинки
wid = [k for k in groups if k.startswith('2013')][0]
rid = [k for k in groups if k.startswith('2013')][1]
start = end = None
for i, op in enumerate(ins):
    o = str(op.operator)
    if o == 're' and start is None and abs(float(op.operands[2]) - 68.0369) < .01:
        start = i
    if o == 'BDC' and str(op.operands[1]['/ID']) == rid:
        end = i
drop = {'BDC', 'BMC', 'EMC'}
body = [op for op in ins[start:end] if str(op.operator) not in drop]
depth = 0
for op in body:
    depth += {'q': 1, 'Q': -1}.get(str(op.operator), 0)
body = [pikepdf.ContentStreamInstruction([], Operator('q'))] + body
depth += 1
assert depth >= 0, depth
body += [pikepdf.ContentStreamInstruction([], Operator('Q'))] * depth
xs, ys, xe, ye, names = [], [], [], [], []
for op in body:
    if str(op.operator) == 'cm':
        a, b, c, d, e, f = map(float, op.operands)
        if a > 1:
            xs.append(e); ys.append(f); xe.append(e + a); ye.append(f + d)
    if str(op.operator) == 'Do':
        names.append(str(op.operands[0]))
bbox = [min(xs), min(ys), max(xe), max(ye)]
print('клин, мм:', [round(v / 72 * 25.4, 2) for v in (bbox[2] - bbox[0], bbox[3] - bbox[1])], 'картинок', len(names))
out = pikepdf.new()
out.add_blank_page(page_size=(100, 100))
p = out.pages[0]
xo = Dictionary()
seen = {}
for n in names:
    im = page.Resources.XObject[n]
    key = (im.read_raw_bytes(), int(im.Width), int(im.Height))
    if key not in seen:                       # одинаковые поля хранятся один раз
        seen[key] = out.copy_foreign(im)
    xo[n] = seen[key]
p.obj.Resources = Dictionary(XObject=xo, ColorSpace=Dictionary(CS1=out.copy_foreign(page.Resources.ColorSpace['/CS1'])))
p.obj.Contents = out.make_stream(pikepdf.unparse_content_stream(body))
p.obj.MediaBox = Array([round(v, 4) for v in bbox])
print('уникальных полей', len(seen))
out.save(os.path.join(here, 'assets', 'wedge.pdf'), compress_streams=True)

# линейка: штрихи из файла, цифры — в кривых
from marks import text_path_ops, ALL_CS
ops = ['/CS1 CS 1 SCN /CS1 cs 1 scn']
for x, w in [(28.1197, .5669), (25.285, .2835), (22.4504, .2835), (19.6157, .2835), (16.7811, .2835), (13.9465, .5669),
             (11.1118, .2835), (8.2772, .2835), (5.4425, .2835), (2.6079, .2835), (-.2268, .5669)]:
    lo, hi = (2.0979, 10.6019) if w > .3 else (3.5152, 9.1845)
    ops.append(f'{w} w {x} {lo} m {x} {hi} l S')
for ch, x in zip('123456789', (25.706, 22.8697, 20.0336, 17.1973, 14.3612, 11.5249, 8.6886, 5.8525, 3.0162)):
    ops.append(f'q -1 0 0 -1 {x} 11.831 cm {text_path_ops(ch, "Arial", 1.487, bold=False)[0]} f Q')
r = pikepdf.new(); r.add_blank_page(page_size=(10, 10)); p = r.pages[0]
p.obj.Resources = Dictionary(ColorSpace=Dictionary(CS1=ALL_CS(r)))
p.obj.Contents = r.make_stream('\n'.join(ops).encode())
p.obj.MediaBox = Array([-.5103, 2.0979, 28.4032, 11.86])
r.save(os.path.join(here, 'assets', 'ruler.pdf'))
