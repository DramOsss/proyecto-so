#!/usr/bin/env bash
# setup_servidor.sh - prepara el server para correr el daemon.
# Correr una vez con sudo, antes de instalar el .service.
#
# Hace 3 cosas:
#   1. Usuario/grupo de sistema dedicados (sin login, sin home) - punto 3a
#   2. Directorios de la app y de logs con permisos mínimos - punto 3b
#   3. Copia tcp_daemon.py a donde el .service lo espera

set -euo pipefail

APP_USER="tcpdaemon"
APP_GROUP="tcpdaemon"
APP_DIR="/opt/tcp-daemon"
LOG_DIR="/var/log/tcp-daemon"

echo "==> Creando usuario/grupo dedicados..."
if ! getent group "$APP_GROUP" >/dev/null; then
    groupadd --system "$APP_GROUP"
fi
if ! id "$APP_USER" >/dev/null 2>&1; then
    useradd --system --no-create-home --shell /usr/sbin/nologin \
        --gid "$APP_GROUP" "$APP_USER"
fi

echo "==> Creando directorios..."
mkdir -p "$APP_DIR" "$LOG_DIR"

echo "==> Copiando el código..."
cp tcp_daemon.py "$APP_DIR/tcp_daemon.py"

echo "==> Permisos..."
# root es dueño del código, tcpdaemon solo tiene permiso de lectura:
chown root:"$APP_GROUP" "$APP_DIR/tcp_daemon.py"
chmod 640 "$APP_DIR/tcp_daemon.py"
chown root:"$APP_GROUP" "$APP_DIR"
chmod 750 "$APP_DIR"

# logs sí los puede escribir tcpdaemon, nadie más:
chown "$APP_USER":"$APP_GROUP" "$LOG_DIR"
chmod 750 "$LOG_DIR"

echo "==> Listo. Usuario '$APP_USER' creado, $APP_DIR y $LOG_DIR configurados."
echo "==> Falta: sudo cp tcp_daemon.service /etc/systemd/system/"
echo "           sudo systemctl daemon-reload"
echo "           sudo systemctl enable --now tcp_daemon"
