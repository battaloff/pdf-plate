"""Краски по отдельности: MuPDF считает страницу сразу в формах, с учётом оверпринта."""
from functools import lru_cache
import fitz
import numpy as np
from fitz import mupdf as m
from PIL import Image, ImageCms

PROCESS = ['Cyan', 'Magenta', 'Yellow', 'Black']


def pixmap(box, seps):
    return m.fz_new_pixmap_with_bbox(m.fz_device_cmyk(), box, seps, 0)


def spots(page):
    """Пантоны страницы: (формы MuPDF, имена, запасной цвет каждого в CMYK 0…1)."""
    seps = m.fz_page_separations(page.this)
    if not seps.m_internal: seps = m.fz_new_separations(0)
    n = m.fz_count_separations(seps)
    for i in range(n): m.fz_set_separation_behavior(seps, i, m.FZ_SEPARATION_SPOT)
    names, colours = [m.fz_separation_name(seps, i) for i in range(n)], {}
    if n:                                             # по точке на пантон: 100 % краски, переведённые самим MuPDF в CMYK
        box = m.fz_make_irect(0, 0, n, 1)
        pix = pixmap(box, seps)
        m.fz_clear_pixmap(pix)
        k = pix.n()
        for i in range(n): m.fz_samples_set(pix, i * k + 4 + i, 255)
        q = fitz.Pixmap('raw', m.fz_clone_pixmap_area_with_different_seps(pix, box, m.fz_device_cmyk(), m.FzSeparations(), m.FzColorParams(),
                                                                         m.FzDefaultColorspaces()))
        colours = {a: tuple(v / 255 for v in q.samples[i * q.n:i * q.n + 4]) for i, a in enumerate(names)}
    return seps, names, colours


def planes(page, seps, box, zx, zy):
    """Краски в процентах 0…255: (высота, ширина, краска)."""
    pix = pixmap(m.fz_make_irect(*box), seps)
    m.fz_clear_pixmap_with_value(pix, 255)
    dev = m.fz_new_draw_device(m.fz_make_matrix(zx, 0, 0, zy, 0, 0), pix)
    m.fz_run_page(page.this, dev, m.FzMatrix(), m.FzCookie())
    m.fz_close_device(dev)
    p = fitz.Pixmap('raw', pix)
    return np.frombuffer(p.samples, np.uint8).reshape(p.height, p.stride)[:, :p.width * p.n].reshape(p.height, p.width, p.n)


@lru_cache(4)
def to_screen(profile):
    return ImageCms.buildTransform(profile, ImageCms.createProfile('sRGB'), 'CMYK', 'RGB', renderingIntent=1,
                                   flags=ImageCms.Flags.BLACKPOINTCOMPENSATION) if profile else None


def screen(a, profile):
    im, tr = Image.fromarray(np.ascontiguousarray(a.astype(np.uint8)), 'CMYK'), to_screen(profile)
    return np.asarray(ImageCms.applyTransform(im, tr) if tr else im.convert('RGB'))


def shades(colours, profile):
    """Цвет каждого пантона на экране."""
    return {k: screen(np.array([[c]]) * 255, profile)[0, 0] for k, c in colours.items()}


def picture(a, names, rgb, off, profile):
    """Картинка RGB без выключенных красок. Одна краска показывается чёрным, как плёнка."""
    on = [n for n in names if n not in off]
    if len(on) == 1:
        g = 255 - a[..., names.index(on[0])]
        return np.repeat(g[..., None], 3, axis=2)
    c = a[..., :4].copy()
    for i, n in enumerate(PROCESS):
        if n in off: c[..., i] = 0
    out = screen(c, profile)
    for n in on:
        if n in rgb:
            t = a[..., names.index(n)]
            if t.any(): out = (out * (1 - t[..., None] / 255 * (1 - rgb[n] / 255))).astype(np.uint8)
    return out


class Plates:
    """Страница по краскам в самом окне: для крупного вида. Файл открывается, только когда понадобится."""
    def __init__(self, path, page=0, profile=None, names=None, colours=None):
        self.path, self.page, self.profile, self.doc = path, page, profile, None
        if names is None:
            self.open()
            names, colours = PROCESS + self.found[1], self.found[2]
        self.names, self.rgb = names, shades(colours, profile)

    def open(self):
        if self.doc is None:
            self.doc = fitz.open(self.path)
            self.sheet = self.doc[self.page]
            self.found = spots(self.sheet)

    def close(self):
        if self.doc is not None:
            self.sheet = self.found = None            # иначе файл остаётся занят
            self.doc.close()
            self.doc = None

    def planes(self, z, clip=None):
        """Краски и левый верхний угол в пикселях."""
        self.open()
        r = (fitz.Rect(self.sheet.rect if clip is None else clip) * fitz.Matrix(z, z)).irect
        return planes(self.sheet, self.found[0], r, z, z), (r.x0, r.y0)

    def picture(self, a, off=()):
        return picture(a, self.names, self.rgb, off, self.profile)
