#!/usr/bin/env bash
set -euo pipefail

# Run this script once via SSH as root (or sudo) after unzipping in Hestia File Manager:
#   sudo bash /home/bidalert/web/docanalyzer.bidalert.in/public_html/hestia-deploy/install.sh

HESTIA_USER="${HESTIA_USER:-bidalert}"
DOMAIN="${DOMAIN:-docanalyzer.bidalert.in}"
APP_PORT="${APP_PORT:-8010}"
SERVICE_NAME="${SERVICE_NAME:-docanalyzer}"

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
APP_DIR="$(dirname "$SCRIPT_DIR")"

echo "==> Installing BidAnalyzer Pro from $APP_DIR for $HESTIA_USER ($DOMAIN) on 127.0.0.1:$APP_PORT"

if [ "$(id -u)" -ne 0 ]; then
    echo "Please run as root (or with sudo): sudo bash $0"
    exit 1
fi

# 1. Install Python venv/pip and Chromium for PDF generation
apt-get update -qq
apt-get install -y python3-venv python3-pip >/dev/null
if ! command -v chromium >/dev/null 2>&1 && ! command -v chromium-browser >/dev/null 2>&1 && ! command -v google-chrome >/dev/null 2>&1; then
    apt-get install -y chromium >/dev/null 2>&1 || apt-get install -y chromium-browser >/dev/null 2>&1 || true
fi

CHROME_PATH="$(command -v chromium || command -v chromium-browser || command -v google-chrome || true)"
echo "==> Detected browser binary: ${CHROME_PATH:-NOT FOUND (will use fallback if available)}"

# 2. Ensure .env exists (without overwriting existing key)
if [ ! -f "$APP_DIR/.env" ]; then
    cp "$APP_DIR/.env.example" "$APP_DIR/.env"
    echo "WARNING: Created $APP_DIR/.env from template. Add your real GEMINI_API_KEY in $APP_DIR/.env!"
fi
if [ -n "$CHROME_PATH" ] && ! grep -q "^CHROME_BIN=" "$APP_DIR/.env"; then
    echo "CHROME_BIN=$CHROME_PATH" >> "$APP_DIR/.env"
fi
if ! grep -q "^PORT=" "$APP_DIR/.env"; then
    echo "PORT=$APP_PORT" >> "$APP_DIR/.env"
fi
chmod 600 "$APP_DIR/.env"

# 3. Create Python virtualenv & install dependencies
if [ ! -d "$APP_DIR/.venv" ]; then
    python3 -m venv "$APP_DIR/.venv"
fi
"$APP_DIR/.venv/bin/pip" install --upgrade pip
"$APP_DIR/.venv/bin/pip" install -r "$APP_DIR/requirements.txt"

# Ensure Hestia user owns the app directory
chown -R "$HESTIA_USER:$HESTIA_USER" "$APP_DIR"

# 4. Install and start systemd service
cat > "/etc/systemd/system/${SERVICE_NAME}.service" <<EOF
[Unit]
Description=BidAnalyzer Pro ($DOMAIN)
After=network.target

[Service]
User=$HESTIA_USER
Group=$HESTIA_USER
WorkingDirectory=$APP_DIR
Environment="PYTHONUNBUFFERED=1"
ExecStart=$APP_DIR/.venv/bin/uvicorn server:app --host 127.0.0.1 --port $APP_PORT
Restart=always
RestartSec=3

[Install]
WantedBy=multi-user.target
EOF

systemctl daemon-reload
systemctl enable --now "$SERVICE_NAME"
systemctl restart "$SERVICE_NAME"

# 5. Install HestiaCP Nginx template (auto-detect Proxy vs Standalone)
export PATH="$PATH:/usr/local/hestia/bin"
if [ -f /etc/apache2/apache2.conf ] || grep -q "PROXY_SYSTEM='nginx'" /usr/local/hestia/conf/hestia.conf 2>/dev/null; then
    TPL_DIR="/usr/local/hestia/data/templates/web/nginx"
    cp "$SCRIPT_DIR/docanalyzer-proxy.tpl" "$TPL_DIR/docanalyzer.tpl"
    cp "$SCRIPT_DIR/docanalyzer-proxy.stpl" "$TPL_DIR/docanalyzer.stpl"
    sed -i "s/127.0.0.1:8010/127.0.0.1:$APP_PORT/g" "$TPL_DIR/docanalyzer.tpl" "$TPL_DIR/docanalyzer.stpl"
    v-change-web-domain-proxy-tpl "$HESTIA_USER" "$DOMAIN" docanalyzer
else
    TPL_DIR="/usr/local/hestia/data/templates/web/nginx/php-fpm"
    mkdir -p "$TPL_DIR"
    cp "$SCRIPT_DIR/docanalyzer-standalone.tpl" "$TPL_DIR/docanalyzer.tpl"
    cp "$SCRIPT_DIR/docanalyzer-standalone.stpl" "$TPL_DIR/docanalyzer.stpl"
    sed -i "s/127.0.0.1:8010/127.0.0.1:$APP_PORT/g" "$TPL_DIR/docanalyzer.tpl" "$TPL_DIR/docanalyzer.stpl"
    v-change-web-domain-tpl "$HESTIA_USER" "$DOMAIN" docanalyzer
fi

v-rebuild-web-domain "$HESTIA_USER" "$DOMAIN"
nginx -t
systemctl reload nginx

echo ""
echo "==> Done! Checking local backend health:"
sleep 2
curl -fsS "http://127.0.0.1:$APP_PORT/health" && echo ""
echo "==> Make sure $APP_DIR/.env has your GEMINI_API_KEY, then run: sudo systemctl restart $SERVICE_NAME"
echo "==> Open: https://$DOMAIN/"

