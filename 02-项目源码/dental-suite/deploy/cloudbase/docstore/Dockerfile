FROM python:3.12-slim-bookworm
WORKDIR /app
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 YUNQI_CLOUD_ENV=cloud1-d6gjt4al6ff038652
COPY requirements.lock.txt cloud-requirements.txt ./
RUN pip install --no-cache-dir -r requirements.lock.txt -r cloud-requirements.txt
COPY suite/ suite/
COPY web/ web/
COPY cloud/ cloud/
RUN useradd --create-home --uid 10001 suite
USER suite
EXPOSE 8080
CMD ["python","-m","uvicorn","cloud.document_service:app","--host","0.0.0.0","--port","8080","--workers","1","--no-access-log","--no-proxy-headers"]
