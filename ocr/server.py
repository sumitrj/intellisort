"""PaddleOCR as a service: POST /ocr (pdf or image) -> {"pages": ["text", ...]}."""
import cv2
import fitz  # pymupdf
import numpy as np
from fastapi import FastAPI, UploadFile
from paddleocr import PaddleOCR

app = FastAPI()
ocr = PaddleOCR(
    lang="en",
    enable_mkldnn=False,  # paddle 3.x CPU oneDNN bug: ConvertPirAttribute2RuntimeAttribute
    use_doc_orientation_classify=False,
    use_doc_unwarping=False,
    use_textline_orientation=False,
)


def _page_images(data: bytes, filename: str):
    if filename.lower().endswith(".pdf"):
        for page in fitz.open(stream=data, filetype="pdf"):
            yield page.get_pixmap(dpi=200).tobytes("png")
    else:
        yield data


@app.get("/health")
def health():
    return {"ok": True}


@app.post("/ocr")
def run(file: UploadFile):
    pages = []
    for png in _page_images(file.file.read(), file.filename or ""):
        img = cv2.imdecode(np.frombuffer(png, np.uint8), cv2.IMREAD_COLOR)
        lines = [t for res in ocr.predict(img) for t in res["rec_texts"]]
        pages.append("\n".join(lines))
    return {"pages": pages}
