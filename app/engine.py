"""Обработка файла целиком: проверка → CMYK → разметка → запись."""
import os
import datetime
import fitz
import pikepdf
import convert
import marks


class PdfError(Exception):
    pass


def open_pair(path):
    try:
        return pikepdf.open(path), fitz.open(path)
    except pikepdf.PasswordError:
        raise PdfError('Файл закрыт паролем. Снимите защиту и откройте снова.')
    except Exception as e:
        raise PdfError(f'Файл не открывается как PDF: {e}')


def analyze(path, progress=None):
    pdf, doc = open_pair(path)
    with pdf:
        w = convert.Worker(pdf, doc, progress=progress)
        w.run()
        inks = w.page_inks
    doc.close()
    return w.rep, inks


def process(src, dst, elements, to_cmyk=True, profile=None, black=.15, progress=None, now=None):
    """Исходный файл не меняется. Возвращает отчёт."""
    if os.path.abspath(src).lower() == os.path.abspath(dst).lower():
        raise PdfError('Нельзя записать результат поверх исходного файла. Выберите другое имя.')
    progress = progress or (lambda *a: None)
    pdf, doc = open_pair(src)
    tmp = dst + '.part'
    try:
        with pdf:
            color = convert.Color(profile) if profile else None
            if to_cmyk and color is None:
                raise PdfError('Не выбран CMYK-профиль.')
            w = convert.Worker(pdf, doc, color, convert=bool(to_cmyk), black=black, progress=progress)
            rep = w.run()
            mk = marks.Maker(pdf, color.image if color else None)
            now = now or datetime.datetime.now()
            name = os.path.splitext(os.path.basename(src))[0]
            count = len(pdf.pages)
            for i, page in enumerate(pdf.pages):
                marks.stamp_page(pdf, page, i + 1, count, elements, mk, name, w.inks(i), w.page_depth[i], now)
            if to_cmyk:
                pdf.remove_unreferenced_resources()
            how = dict(compress_streams=True, object_stream_mode=pikepdf.ObjectStreamMode.preserve)
            try:
                pdf.save(tmp, **how)
            except Exception as e:
                if 'XMP' not in str(e):
                    raise
                pdf.save(tmp, fix_metadata_version=False, **how)    # испорченное описание файла печати не мешает
        os.replace(tmp, dst)
    finally:
        doc.close()
        if os.path.exists(tmp):
            os.remove(tmp)
    return rep
