# Container for the roach-intelligence pipeline web UI.
FROM python:3.12-slim

WORKDIR /app

# Install deps first for layer caching.
COPY webui/requirements.txt /app/webui/requirements.txt
RUN pip install --no-cache-dir -r /app/webui/requirements.txt

# Copy the repo (scripts, templates, config) + the UI.
COPY . /app

# Mutable pipeline data lives on a mounted volume in prod (see fly.toml).
ENV DATA_DIR=/data
RUN mkdir -p /data/research /data/output

EXPOSE 8501

# entrypoint.sh materializes .streamlit/secrets.toml from env (Fly secrets),
# then launches Streamlit.
RUN chmod +x /app/webui/entrypoint.sh
ENTRYPOINT ["/app/webui/entrypoint.sh"]
