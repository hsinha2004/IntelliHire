# Official images from the AWS public mirror: Docker Hub refuses anonymous pulls at times, which broke CI.
FROM public.ecr.aws/docker/library/python:3.10-slim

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

# Both models go into the image: downloading them at start made every deploy depend on Hugging Face being up,
# and the first scanned CV after a deploy waited for a 100 MB OCR download.
RUN python -c "from sentence_transformers import SentenceTransformer; SentenceTransformer('all-MiniLM-L6-v2'); import easyocr; easyocr.Reader(['en'], gpu=False, verbose=False)"
ENV HF_HUB_OFFLINE=1
# print() reaches docker logs straight away, so log lines show when things really happened
ENV PYTHONUNBUFFERED=1

# Copy backend source code
COPY . .

# Create uploads directory if it doesn't exist
RUN mkdir -p uploads

EXPOSE 8001

CMD ["uvicorn", "main:app", "--host", "0.0.0.0", "--port", "8001"]
