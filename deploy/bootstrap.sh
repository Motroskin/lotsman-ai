#!/bin/sh
# Лоцман — установка/починка на сервере (идемпотентно). Запуск от root:
#   curl -fsSL https://raw.githubusercontent.com/Motroskin/lotsman-ai/main/deploy/bootstrap.sh | sh
export DEBIAN_FRONTEND=noninteractive
echo "== пакеты"
apt-get update -y >/dev/null
apt-get install -y git ufw ca-certificates curl >/dev/null
if ! command -v docker >/dev/null; then apt-get install -y docker.io >/dev/null || curl -fsSL https://get.docker.com | sh; fi
if ! docker compose version >/dev/null 2>&1; then
  apt-get install -y docker-compose-v2 >/dev/null 2>&1 || apt-get install -y docker-compose-plugin >/dev/null 2>&1 || apt-get install -y docker-compose >/dev/null 2>&1
fi
systemctl enable --now docker
docker compose version || { echo "!! docker compose не установился"; exit 1; }
echo "== файрвол"
ufw allow 22/tcp >/dev/null; ufw allow 80/tcp >/dev/null; ufw allow 443/tcp >/dev/null; ufw allow 443/udp >/dev/null; ufw --force enable >/dev/null
echo "== секреты"
mkdir -p /opt/lotsman-data
if [ ! -f /opt/lotsman-data/.env ]; then
  printf 'DOMAIN=lotsmanai.com\nSECRET_KEY=%s\nSETUP_TOKEN=%s\n' "$(openssl rand -hex 32)" "$(openssl rand -base64 9 | tr -d '/+=')" > /opt/lotsman-data/.env
  chmod 600 /opt/lotsman-data/.env
fi
echo "== автодеплой"
curl -fsSL https://raw.githubusercontent.com/Motroskin/lotsman-ai/main/deploy/lotsman-deploy -o /usr/local/bin/lotsman-deploy
chmod +x /usr/local/bin/lotsman-deploy
cat > /etc/systemd/system/lotsman-deploy.service <<'U'
[Unit]
Description=Lotsman auto-deploy
After=network-online.target docker.service
[Service]
Type=oneshot
ExecStart=/usr/local/bin/lotsman-deploy
U
cat > /etc/systemd/system/lotsman-deploy.timer <<'U'
[Unit]
Description=Lotsman auto-deploy every 2 minutes
[Timer]
OnBootSec=30
OnUnitActiveSec=120
[Install]
WantedBy=timers.target
U
systemctl daemon-reload
systemctl enable --now lotsman-deploy.timer
echo "== сборка (2-4 минуты)"
FORCE=1 /usr/local/bin/lotsman-deploy
docker compose -f /opt/lotsman/docker-compose.yml ps
curl -s -o /dev/null -w "app health: %{http_code}\n" -H "Host: x" http://127.0.0.1/ || true
echo "== ГОТОВО"
