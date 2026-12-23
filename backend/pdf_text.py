"""Reads one PDF: `python pdf_text.py cv.pdf` prints {"text": ..., "scans": [png, ...]} as JSON.
Runs as its own process (see read_pdf in nlp.py) because PDFs come from strangers: a 7 KB file can unpack to gigabytes,
and this way only this process runs out of memory or time, not the whole site."""
import base64
import json
import sys
from collections import Counter

import pymupdf as fitz  # PyMuPDF: pure-Python PDF renderer, no system binary needed

MEMORY_LIMIT_BYTES = 384 * 1024**2  # of address space, on a server with 908 MB; an ordinary CV uses 54 MB of memory
# Resumes are 1-2 pages; reading more lets one long PDF tie up the server.
MAX_PDF_PAGES = 5
MAX_TEXT_CHARS = 50_000  # 5 full pages are about 25,000; the skill search runs over all of it
MIN_TEXT_CHARS = 50  # a page with fewer than this may be a scan, which needs OCR
# OCR is the expensive path: measured on one A4 page, 1684 px took 1.6 GB and 11 s, 1200 px 0.9 GB and 7 s
# with the same words read. The server has 908 MB of RAM, so OCR stays small and short.
MAX_OCR_PAGES = 2
MAX_OCR_SIDE_PX = 1200
TEXT_FLAGS = fitz.TEXTFLAGS_TEXT & ~fitz.TEXT_PRESERVE_LIGATURES  # "Airflow" in a LaTeX PDF has one character for "fl"
MIN_FONT_PT = 5
MIN_CONTRAST = 16  # of 255; pale grey on white (#CCC) is 51


def limit_memory():
    try:
        import resource
    except ImportError:  # Windows, so local runs only
        return
    resource.setrlimit(resource.RLIMIT_AS, (MEMORY_LIMIT_BYTES, MEMORY_LIMIT_BYTES))


def visible_text(page) -> str:
    """The page's text without what a reader cannot see: the colour of its background, tiny, covered or off the page.
    Otherwise a job ad pasted into a CV in white scores like a real match."""
    page.set_rotation(0)  # so text positions and the picture below use the same axes
    short, long = sorted((page.rect.width, page.rect.height))
    scale = 595 / short  # sizes as if on A4, whatever the page measures
    zoom = min(scale, 2000 / long)
    pix = page.get_pixmap(matrix=fitz.Matrix(zoom, zoom), colorspace=fitz.csGRAY, alpha=False)
    pixels, stride = pix.samples, pix.stride

    def seen(span) -> bool:
        if not span["text"].strip():
            return True  # keeps the spaces between words
        x0, y0, x1, y1 = (max(0, int(v * zoom)) for v in span["bbox"])
        area = b"".join(pixels[y * stride + x0:y * stride + min(x1 + 1, pix.width)] for y in range(y0, min(y1 + 1, pix.height)))
        if span["size"] * scale < MIN_FONT_PT or not area or max(area) - min(area) < MIN_CONTRAST:
            return False
        r, g, b = fitz.sRGB_to_rgb(span["color"])
        background = Counter(area).most_common(1)[0][0]
        return abs(0.299 * r + 0.587 * g + 0.114 * b - background) >= MIN_CONTRAST

    lines = (line for block in page.get_text("dict", flags=TEXT_FLAGS)["blocks"] for line in block.get("lines", []))
    return "".join("".join(s["text"] for s in line["spans"] if seen(s)) + "\n" for line in lines)


def is_picture(page) -> bool:
    """True when pictures cover more than half the page (some scanners save one page as many strips)."""
    return sum((fitz.Rect(i["bbox"]) & page.rect).get_area() for i in page.get_image_info()) > page.rect.get_area() / 2


def main(path: str) -> dict:
    with fitz.open(path) as doc:
        texts = [visible_text(page) for page in doc.pages(0, min(MAX_PDF_PAGES, doc.page_count))]
    text = "".join(texts)[:MAX_TEXT_CHARS].encode("utf-8", "ignore").decode()  # a broken font can give characters nothing can store
    scans = []
    # Counted per page: apps stamp "Scanned by CamScanner" on each one, which over 3 pages looked like a CV's own text.
    short = [i for i, t in enumerate(texts) if len(t.strip()) < MIN_TEXT_CHARS]
    if short:
        with fitz.open(path) as doc:
            no_text = len(text.strip()) < MIN_TEXT_CHARS
            for page in [doc[i] for i in short if no_text or is_picture(doc[i])][:MAX_OCR_PAGES]:
                # capped size: the uploader sets the page size, and OCR memory grows with pixels
                zoom = min(2, MAX_OCR_SIDE_PX / max(page.rect.width, page.rect.height, 1))
                scans.append(base64.b64encode(page.get_pixmap(matrix=fitz.Matrix(zoom, zoom)).tobytes("png")).decode())
    return {"text": text, "scans": scans}


if __name__ == "__main__":
    limit_memory()
    print(json.dumps(main(sys.argv[1])))
