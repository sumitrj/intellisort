FROM python:3.12-slim
RUN apt-get update && apt-get install -y --no-install-recommends libgl1 libglib2.0-0 libgomp1 \
    && rm -rf /var/lib/apt/lists/*
RUN pip install --no-cache-dir paddlepaddle paddleocr fastapi "uvicorn[standard]" python-multipart pymupdf
WORKDIR /app
COPY server.py .
ENV PADDLE_PDX_DISABLE_MODEL_SOURCE_CHECK=True
CMD ["uvicorn", "server:app", "--host", "0.0.0.0", "--port", "8090"]
