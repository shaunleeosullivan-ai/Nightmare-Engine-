FROM python:3.12-slim

WORKDIR /app
COPY requirements-nebraska.txt .
RUN pip install --no-cache-dir -r requirements-nebraska.txt
COPY nebraska/ nebraska/

ENV NEBRASKA_ENV=production \
    NEBRASKA_DB=/data/nebraska.db
VOLUME ["/data"]
EXPOSE 8000

RUN useradd --create-home app && mkdir -p /data && chown app /data
USER app

CMD ["uvicorn", "nebraska.api:app", "--host", "0.0.0.0", "--port", "8000"]
