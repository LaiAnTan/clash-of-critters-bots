"""Text recognition with boxes -> list of (text, x0, y0, x1, y1), pixel coords, origin top-left.
Engine: set OCR_ENGINE=paddle (PP-OCRv6), vision (Apple Vision, default on Mac) or tesseract."""
import os
import numpy as np

ENGINE = os.environ.get('OCR_ENGINE', 'vision').lower()
_paddle = None


def _ocrmac(img, fast=False):
    from ocrmac import ocrmac
    W, H = img.size
    out = []
    for text, conf, (x, y, w, h) in ocrmac.OCR(img, recognition_level='fast' if fast else 'accurate').recognize():
        out.append((text, x * W, (1 - y - h) * H, (x + w) * W, (1 - y) * H))
    return out


def _paddle_ocr(img, fast=False):
    """PP-OCRv6: tiny detector + small recogniser (set PADDLE_REC=medium/tiny to change)"""
    global _paddle
    if _paddle is None:
        os.environ.setdefault('PADDLE_PDX_DISABLE_MODEL_SOURCE_CHECK', 'True')
        from paddleocr import PaddleOCR
        det = os.environ.get('PADDLE_DET', 'tiny'); rec = os.environ.get('PADDLE_REC', 'small')
        _paddle = PaddleOCR(text_detection_model_name=f'PP-OCRv6_{det}_det',
                            text_recognition_model_name=f'PP-OCRv6_{rec}_rec',
                            use_doc_orientation_classify=False, use_doc_unwarping=False,
                            use_textline_orientation=False)
    arr = np.array(img.convert('RGB'))[:, :, ::-1].copy()      # BGR for paddle
    r = _paddle.predict(arr)[0]
    boxes = r.get('rec_boxes')
    if boxes is None or len(boxes) != len(r['rec_texts']):
        boxes = [[min(p[0] for p in q), min(p[1] for p in q), max(p[0] for p in q), max(p[1] for p in q)]
                 for q in r['rec_polys']]
    return [(t, float(b[0]), float(b[1]), float(b[2]), float(b[3]))
            for t, b in zip(r['rec_texts'], boxes) if t.strip()]


def _tess(img, fast=False):
    import pytesseract
    d = pytesseract.image_to_data(img, config='--psm 11', output_type=pytesseract.Output.DICT)
    lines = {}
    for i, t in enumerate(d['text']):
        if not t.strip(): continue
        k = (d['block_num'][i], d['par_num'][i], d['line_num'][i])
        x, y, w, h = d['left'][i], d['top'][i], d['width'][i], d['height'][i]
        if k in lines:
            T, x0, y0, x1, y1 = lines[k]
            lines[k] = (T + ' ' + t, min(x0, x), min(y0, y), max(x1, x + w), max(y1, y + h))
        else:
            lines[k] = (t, x, y, x + w, y + h)
    return list(lines.values())


_ORDER = {'paddle': [_paddle_ocr, _ocrmac, _tess], 'vision': [_ocrmac, _tess], 'tesseract': [_tess]}


def _run(img, fast):
    err = None
    for f in _ORDER.get(ENGINE, _ORDER['vision']):
        try:
            return f(img, fast)
        except Exception as e:
            err = e
            if f is _paddle_ocr:
                print('PP-OCRv6 failed, falling back:', e)
    raise err


def read(img, fast=False):
    """fast=True: quick pass on a half-size copy (good enough to tell screens apart)"""
    if fast:
        small = img.resize((img.width // 2, img.height // 2))
        return [(t, x0 * 2, y0 * 2, x1 * 2, y1 * 2) for t, x0, y0, x1, y1 in _run(small, True)]
    return _run(img, False)
