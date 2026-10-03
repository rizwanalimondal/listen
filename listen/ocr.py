"""Windows' built-in OCR (runs on the PC, nothing is uploaded)."""
import asyncio
import statistics
import threading

from PySide6.QtCore import QObject, Qt, Signal
from PySide6.QtGui import QImage


async def _recognize(img):
    from winrt.windows.graphics.imaging import BitmapAlphaMode, BitmapPixelFormat, SoftwareBitmap
    from winrt.windows.media.ocr import OcrEngine
    from winrt.windows.storage.streams import DataWriter
    engine = OcrEngine.try_create_from_user_profile_languages()
    if engine is None:
        return []
    limit = OcrEngine.max_image_dimension
    # small text reads much better when enlarged; very large captures are scaled to fit the engine
    scale = 2.0 if img.width() * img.height() < 2_500_000 else 1.0
    scale = min(scale, limit / max(img.width(), 1), limit / max(img.height(), 1))
    if scale != 1.0:
        img = img.scaled(int(img.width() * scale), int(img.height() * scale), Qt.KeepAspectRatio, Qt.SmoothTransformation)
    img = img.convertToFormat(QImage.Format_ARGB32_Premultiplied)
    w, h = img.width(), img.height()
    if img.bytesPerLine() != w * 4:
        img = img.copy()
    writer = DataWriter()
    writer.write_bytes(bytes(img.constBits())[: w * h * 4])
    bmp = SoftwareBitmap(BitmapPixelFormat.BGRA8, w, h, BitmapAlphaMode.PREMULTIPLIED)
    bmp.copy_from_buffer(writer.detach_buffer())
    result = await engine.recognize_async(bmp)
    lines = []
    for line in result.lines:
        boxes = [wd.bounding_rect for wd in line.words]
        if boxes:
            top = min(b.y for b in boxes)
            lines.append((top, max(b.y + b.height for b in boxes) - top, min(b.x for b in boxes), line.text))
    return lines


def to_text(lines):
    """Join OCR lines into flowing paragraphs: a bigger vertical gap than usual starts a new one."""
    if not lines:
        return ""  # (Windows OCR already returns lines in reading order)
    height = statistics.median(l[1] for l in lines)
    paras, cur, prev_bottom = [], [], None
    for top, h, _x, text in lines:
        if prev_bottom is not None and top - prev_bottom > height * .9 and cur:
            paras.append(cur)
            cur = []
        cur.append(text)
        prev_bottom = top + h
    paras.append(cur)
    out = []
    for p in paras:
        para = ""
        for t in p:
            para = para[:-1] + t if para.endswith("-") else f"{para} {t}".strip()
        out.append(para)
    return "\n\n".join(out)


def recognize(img):
    return to_text(asyncio.run(_recognize(img)))


class Ocr(QObject):
    done = Signal(str)

    def run(self, img):
        def work():
            try:
                text = recognize(img)
            except Exception:
                text = ""
            self.done.emit(text)
        threading.Thread(target=work, daemon=True, name="ocr").start()
