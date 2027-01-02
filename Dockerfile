# UdyamLoop prototype image. Untested locally (no Docker on the build machine); build and run once before relying on it.
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 UV_NO_CACHE=1
RUN pip install --no-cache-dir uv==0.13.17 && useradd --create-home --uid 10001 app

WORKDIR /srv/udyamloop
COPY pyproject.toml uv.lock .python-version README.md ./
COPY app ./app
COPY data ./data
RUN uv sync --frozen --no-dev && mkdir -p /data && chown app /data

USER app
ENV DATABASE_URL=sqlite:////data/udyamloop.db UDYAMLOOP_SECURE_COOKIES=1
EXPOSE 8000
CMD ["uv", "run", "--no-dev", "uvicorn", "app.main:create_app", "--factory", "--host", "0.0.0.0", "--port", "8000", "--proxy-headers"]
