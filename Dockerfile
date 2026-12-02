FROM ghcr.io/astral-sh/uv:python3.13-bookworm-slim

WORKDIR /app
RUN apt-get update && apt-get install --no-install-recommends -y ca-certificates \
    && rm -rf /var/lib/apt/lists/* \
    && useradd --uid 10001 --create-home guc-mail \
    && install -d -o guc-mail -g guc-mail -m 0700 /data
COPY pyproject.toml uv.lock ./
RUN uv sync --locked --no-dev
COPY guc_mail.py guc_threads.py guc_cms.py pdf_text.py hosted_mail.py connect.html guc-logo.png guc-icon.png favicon.ico study-files.html ./
ENV GUC_OAUTH_DB=/data/oauth.sqlite
USER guc-mail
EXPOSE 8080
CMD ["/app/.venv/bin/uvicorn", "hosted_mail:create_app", "--factory", "--host", "0.0.0.0", "--port", "8080", "--no-access-log"]
