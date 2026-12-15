"""PaddleOCR as a service: POST /ocr (pdf or image) -> {"pages": ["text", ...]}.

Runs on the GPU when there is one (OCR_DEVICE=gpu, the default) and falls back to the CPU if the GPU cannot start,
so the service always comes up. /health says which device it is really using. The language model already holds most
of the GPU's memory, so the GPU engine uses small batches, and a page that still does not fit is done on the CPU
instead of failing."""
import os
import threading

import cv2
import fitz  # pymupdf
import numpy as np
from fastapi import FastAPI, UploadFile
from paddleocr import PaddleOCR

app = FastAPI()
LOCK = threading.Lock()   # one predictor, one page batch at a time


def _make(device: str) -> PaddleOCR:
    on_gpu = device != "cpu"
    return PaddleOCR(
        lang="en",
        device=device,
        text_recognition_batch_size=2 if on_gpu else 6,      # GPU memory is shared with the language model: small batches
        text_det_limit_side_len=1280, text_det_limit_type="max",
        enable_mkldnn=False,  # paddle 3.x CPU oneDNN bug: ConvertPirAttribute2RuntimeAttribute
        use_doc_orientation_classify=False,
        use_doc_unwarping=False,
        use_textline_orientation=False,
    )


def _text(engine: PaddleOCR, img) -> str:
    return "\n".join(t for res in engine.predict(img) for t in res["rec_texts"])


def _start() -> tuple[PaddleOCR, str, str]:
    """(engine, device in use, note). A short warm-up proves the device works before any real request does."""
    wanted = os.environ.get("OCR_DEVICE", "gpu")
    blank = np.full((64, 256, 3), 255, np.uint8)
    note = ""
    if wanted != "cpu":
        try:
            engine = _make("gpu:0" if wanted == "gpu" else wanted)
            _text(engine, blank)
            return engine, "gpu", ""
        except Exception as e:  # noqa: BLE001  any GPU problem must not take the service down
            note = f"GPU unavailable, using CPU: {type(e).__name__}: {str(e)[:160]}"
    engine = _make("cpu")
    _text(engine, blank)
    return engine, "cpu", note


ocr, DEVICE, NOTE = _start()
_cpu: PaddleOCR | None = None
fallbacks = 0


def _read_page(img) -> str:
    """One page. On the GPU: if it does not fit in the memory the language model left free, free the cache and try
    once more, then do that page on the CPU instead. A scan is never lost to a memory limit."""
    global _cpu, fallbacks
    for attempt in range(2 if DEVICE == "gpu" else 1):
        try:
            return _text(ocr, img)
        except Exception:  # noqa: BLE001
            if attempt == 0 and DEVICE == "gpu":
                try:
                    import paddle
                    paddle.device.cuda.empty_cache()
                except Exception:  # noqa: BLE001
                    pass
    _cpu = _cpu or _make("cpu")
    fallbacks += 1
    return _text(_cpu, img)


def _page_images(data: bytes, filename: str):
    if filename.lower().endswith(".pdf") or data[:5] == b"%PDF-":
        for page in fitz.open(stream=data, filetype="pdf"):
            yield page.get_pixmap(dpi=200).tobytes("png")
    else:
        yield data


@app.get("/health")
def health():
    return {"ok": True, "device": DEVICE, "note": NOTE, "pages_that_fell_back_to_cpu": fallbacks}


@app.post("/ocr")
def run(file: UploadFile):
    images = [cv2.imdecode(np.frombuffer(png, np.uint8), cv2.IMREAD_COLOR)
              for png in _page_images(file.file.read(), file.filename or "")]
    with LOCK:
        pages = [_read_page(img) for img in images]
    return {"pages": pages, "device": DEVICE, "cpu_fallbacks": fallbacks}
