FROM python:3.12-slim
RUN apt-get update && apt-get install -y --no-install-recommends libgl1 libglib2.0-0 libgomp1 \
    && rm -rf /var/lib/apt/lists/*
# The GPU build of PaddlePaddle for CUDA 12.9: the first CUDA version that supports Blackwell cards (RTX 50 series).
# Its CUDA runtime libraries come from PyPI as dependencies, so the image needs no CUDA base; the host driver is
# mounted in by the NVIDIA container runtime (compose: `gpus: all`).
RUN pip install --no-cache-dir paddlepaddle-gpu==3.3.1 \
        --index-url https://www.paddlepaddle.org.cn/packages/stable/cu129/ --extra-index-url https://pypi.org/simple
RUN pip install --no-cache-dir paddleocr fastapi "uvicorn[standard]" python-multipart pymupdf
WORKDIR /app
COPY server.py .
ENV PADDLE_PDX_DISABLE_MODEL_SOURCE_CHECK=True
CMD ["uvicorn", "server:app", "--host", "0.0.0.0", "--port", "8090"]
