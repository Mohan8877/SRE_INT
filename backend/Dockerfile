FROM python:3.12-slim@sha256:5b5fe805d367f8f5a359ded6ab2652b7f9a206453ee6ee789c0045ba6ec15016
WORKDIR /app
COPY backend/requirements.txt backend/requirements.txt
RUN pip install --no-cache-dir --default-timeout=120 -r backend/requirements.txt && \
    pip install --no-cache-dir --default-timeout=120 drain3==0.9.11 cachetools==4.2.1 jsonpickle==1.5.1 && \
    pip install --no-cache-dir --default-timeout=120 --index-url https://download.pytorch.org/whl/cpu torch==2.6.0
RUN pip install --no-cache-dir --default-timeout=120 scikit-learn==1.9.1 && \
    pip install --no-cache-dir --default-timeout=120 reportlab==5.1.3
COPY backend backend
COPY frontend/dist frontend/dist
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1
USER 65532
