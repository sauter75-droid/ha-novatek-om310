ARG BUILD_FROM=ghcr.io/home-assistant/amd64-base-python:3.12-alpine3.20
FROM ${BUILD_FROM}

ENV PYTHONUNBUFFERED=1 \
    TZ=MSK-3
WORKDIR /app

COPY run.py /app/run.py
COPY backend /app/backend
COPY static /app/static

EXPOSE 8096

ENTRYPOINT []
CMD ["python3", "/app/run.py", "--host", "0.0.0.0", "--port", "8096"]
