# Official images from the AWS public mirror: Docker Hub refuses anonymous pulls at times, which broke CI.
FROM public.ecr.aws/docker/library/python:3.12-slim

# Install system dependencies for EasyOCR and PyMuPDF
RUN apt-get update && apt-get install -y --no-install-recommends \
    build-essential \
    libgl1 \
    libglib2.0-0 \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

# Copy requirements and install dependencies
COPY requirements.txt .
# requirements.txt pins the CPU-only torch build (+cpu): the default CUDA wheels are several GB and don't fit a small instance
RUN pip install --no-cache-dir -r requirements.txt --extra-index-url https://download.pytorch.org/whl/cpu

# The app parses strangers' PDFs, so it runs as a plain user, not root. uid 1000 owns the uploads volume on the server.
RUN useradd --create-home --uid 1000 app && mkdir -p uploads && chown app:app uploads
USER app

# Both models go into the image (in the app user's home): downloading them at start made every deploy depend on
# Hugging Face being up, and the first scanned CV after a deploy waited for a 100 MB OCR download.
RUN python -c "from sentence_transformers import SentenceTransformer; SentenceTransformer('all-MiniLM-L6-v2'); import easyocr; easyocr.Reader(['en'], gpu=False, verbose=False)"
ENV HF_HUB_OFFLINE=1
# print() reaches docker logs straight away, so log lines show when things really happened
ENV PYTHONUNBUFFERED=1

# Copy backend source code (owned by root, read-only to the app user)
COPY . .

EXPOSE 8001

CMD ["uvicorn", "main:app", "--host", "0.0.0.0", "--port", "8001"]
