#!/bin/sh
# Materialize Streamlit auth secrets from environment variables (Fly secrets),
# then start the app. Keeping secrets in env (not baked into the image) means the
# OAuth client secret never lives in the repo or the Docker layers.
set -e

mkdir -p /app/.streamlit

if [ -n "$AUTH_CLIENT_ID" ]; then
  cat > /app/.streamlit/secrets.toml <<EOF
[auth]
redirect_uri = "${AUTH_REDIRECT_URI}"
cookie_secret = "${AUTH_COOKIE_SECRET}"
client_id = "${AUTH_CLIENT_ID}"
client_secret = "${AUTH_CLIENT_SECRET}"
server_metadata_url = "https://accounts.google.com/.well-known/openid-configuration"
EOF
else
  echo "WARNING: AUTH_CLIENT_ID not set — sign-in will not work."
  echo "         Set AUTH_DISABLED=1 only for local development."
fi

exec streamlit run /app/webui/app.py \
  --server.port="${PORT:-8501}" \
  --server.address=0.0.0.0
