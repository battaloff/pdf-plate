"""Краски по отдельности: MuPDF считает страницу сразу в формах, с учётом оверпринта."""
import fitz
import numpy as np
from fitz import mupdf as m
from PIL import Image, ImageCms

PROCESS = ['Cyan', 'Magenta', 'Yellow', 'Black']


class Plates:
    def __init__(self, path, profile, colours):
        """colours: пантон → его запасной цвет CMYK (0…1)."""
        self.doc = fitz.open(path)
        page = self.page = self.doc[0].this
        self.seps = m.fz_page_separations(page)
        if not self.seps.m_internal: self.seps = m.fz_new_separations(0)
        n = m.fz_count_separations(self.seps)
        self.names = PROCESS + [m.fz_separation_name(self.seps, i) for i in range(n)]
        for i in range(n): m.fz_set_separation_behavior(self.seps, i, m.FZ_SEPARATION_SPOT)
        srgb = ImageCms.createProfile('sRGB')
        self.tr = ImageCms.buildTransform(profile, srgb, 'CMYK', 'RGB', renderingIntent=1, flags=ImageCms.Flags.BLACKPOINTCOMPENSATION) if profile else None
        self.rgb = {k: self.screen(np.array([[colours.get(k) or (0, 0, 0, .6)]]) * 255)[0, 0] for k in self.names[4:]}

    def close(self):
        self.page = self.seps = None                # иначе файл остаётся занят
        self.doc.close()

    def screen(self, a):
        im = Image.fromarray(np.ascontiguousarray(a.astype(np.uint8)), 'CMYK')
        return np.asarray(ImageCms.applyTransform(im, self.tr) if self.tr else im.convert('RGB'))

    def planes(self, z, clip=None):
        """Краски в процентах 0…255: (высота, ширина, краска) и левый верхний угол в пикселях."""
        r = clip if clip is not None else self.doc[0].rect
        box = m.fz_make_irect(*(fitz.Rect(r) * fitz.Matrix(z, z)).irect)
        pix = m.fz_new_pixmap_with_bbox(m.fz_device_cmyk(), box, self.seps, 0)
        m.fz_clear_pixmap_with_value(pix, 255)
        dev = m.fz_new_draw_device(m.fz_make_matrix(z, 0, 0, z, 0, 0), pix)
        m.fz_run_page(self.page, dev, m.FzMatrix(), m.FzCookie())
        m.fz_close_device(dev)
        p = fitz.Pixmap('raw', pix)
        a = np.frombuffer(p.samples, np.uint8).reshape(p.height, p.stride)[:, :p.width * p.n].reshape(p.height, p.width, p.n)
        return a, (box.x0, box.y0)

    def picture(self, a, on):
        """Картинка RGB для выбранных красок. Одна краска показывается чёрным, как плёнка."""
        on = [n for n in self.names if n in on]
        if len(on) == 1:
            g = 255 - a[..., self.names.index(on[0])]
            return np.repeat(g[..., None], 3, axis=2)
        c = a[..., :4].copy()
        for i, n in enumerate(PROCESS):
            if n not in on: c[..., i] = 0
        out = self.screen(c)
        for n in on:
            if n in self.rgb:
                t = a[..., self.names.index(n)]
                if t.any():
                    out = (out * (1 - t[..., None] / 255 * (1 - self.rgb[n] / 255))).astype(np.uint8)
        return out
