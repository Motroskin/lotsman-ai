#!/bin/sh
# Редакция «А ты знал?» — первичная настройка отдельного сервера (cloud-init).
# Тот же код, что у Лоцмана, в режиме редакции: открытый сайт для читателей, рабочая часть — /redaction.
# Перед вставкой в Timeweb поменяйте домен в строке DOMAIN ниже; DNS-запись A домена должна указывать на IP сервера.
REDACTION_DOMAIN="znali.lotsmanai.com"
set -e
export DEBIAN_FRONTEND=noninteractive
# Подкачка 2 ГБ: сервер редакции — 2 ГБ памяти; сборка образов и расчёты моделей иногда дают пик выше
if [ ! -f /swapfile ]; then
  fallocate -l 2G /swapfile && chmod 600 /swapfile && mkswap /swapfile && swapon /swapfile
  echo '/swapfile none swap sw 0 0' >> /etc/fstab
  sysctl -w vm.swappiness=10 && echo 'vm.swappiness=10' > /etc/sysctl.d/99-swap.conf
fi
# Зеркало Timeweb бывает недоступно из Амстердама в первые минуты: тогда берём официальный архив Ubuntu
if ! curl -s --max-time 10 -o /dev/null http://mirror.timeweb.ru/ubuntu/dists/; then
  sed -i 's#http://mirror.timeweb.ru/ubuntu#http://archive.ubuntu.com/ubuntu#g' /etc/apt/sources.list /etc/apt/sources.list.d/*.sources 2>/dev/null || true
fi
for i in 1 2 3; do apt-get update -y && apt-get install -y docker.io docker-compose-v2 git ufw && break; sleep 20; done
command -v docker >/dev/null
systemctl enable --now docker

ufw allow 22/tcp; ufw allow 80/tcp; ufw allow 443/tcp; ufw allow 443/udp; ufw --force enable

mkdir -p /opt/lotsman-data
if [ ! -f /opt/lotsman-data/.env ]; then
  cat > /opt/lotsman-data/.env <<EOF
DOMAIN=$REDACTION_DOMAIN
APP_MODE=journal
JOURNAL_TITLE=А ты знал?
RUNNER_CPUS=0.9
RUNNER_MEM=1000m
SECRET_KEY=$(openssl rand -hex 32)
SETUP_TOKEN=$(openssl rand -base64 9)
EOF
  chmod 600 /opt/lotsman-data/.env
fi

cat > /usr/local/bin/lotsman-deploy <<'EOF'
#!/bin/bash
# Забирает обновления из GitHub и перезапускает платформу, если код изменился
REPO=https://github.com/Motroskin/lotsman-ai.git
DIR=/opt/lotsman
cd /opt
if [ ! -d "$DIR/.git" ]; then
  git clone -q "$REPO" "$DIR" 2>/dev/null || exit 0
  CHANGED=1
else
  cd "$DIR"; OLD=$(git rev-parse HEAD)
  git fetch -q origin && git reset -q --hard origin/main
  [ "$OLD" != "$(git rev-parse HEAD)" ] && CHANGED=1
fi
cd "$DIR"
cp /opt/lotsman-data/.env "$DIR/.env"
if [ -n "$CHANGED" ] || [ -z "$(docker compose ps -q app 2>/dev/null)" ]; then
  docker compose up -d --build --remove-orphans >> /var/log/lotsman-deploy.log 2>&1
  docker image prune -f >/dev/null 2>&1
fi
EOF
chmod +x /usr/local/bin/lotsman-deploy

cat > /etc/systemd/system/lotsman-deploy.service <<'EOF'
[Unit]
Description=Lotsman auto-deploy
After=network-online.target docker.service
[Service]
Type=oneshot
ExecStart=/usr/local/bin/lotsman-deploy
EOF
cat > /etc/systemd/system/lotsman-deploy.timer <<'EOF'
[Unit]
Description=Lotsman auto-deploy every 2 minutes
[Timer]
OnBootSec=30
OnUnitActiveSec=120
[Install]
WantedBy=timers.target
EOF
systemctl daemon-reload
systemctl enable --now lotsman-deploy.timer
