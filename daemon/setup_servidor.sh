#!/usr/bin/env bash
# setup_servidor.sh — Prepara el servidor para correr tcp-daemon.service.
# Correr como root (o con sudo) UNA sola vez en la VM, antes de instalar
# el unit de systemd.
#
# Qué hace (punto 3 del enunciado: defensa en profundidad):
#   1. Crea un usuario y grupo de sistema dedicados (3a) — sin shell de
#      login y sin home real, solo para correr este servicio.
#   2. Crea el directorio de la app y el de logs, con los permisos
#      mínimos necesarios (3b): el usuario dedicado puede leer el código
#      y escribir en su propio log, nada más. Nadie más del sistema
#      puede escribir en esos directorios.
#   3. Copia tcp_daemon.py al lugar donde lo espera el .service.

set -euo pipefail

APP_USER="tcpdaemon"
APP_GROUP="tcpdaemon"
APP_DIR="/opt/tcp-daemon"
LOG_DIR="/var/log/tcp-daemon"

echo "==> Creando usuario/grupo de sistema dedicados (sin login, sin home)..."
if ! getent group "$APP_GROUP" >/dev/null; then
    groupadd --system "$APP_GROUP"
fi
if ! id "$APP_USER" >/dev/null 2>&1; then
    useradd --system --no-create-home --shell /usr/sbin/nologin \
        --gid "$APP_GROUP" "$APP_USER"
fi

echo "==> Creando directorios de la aplicación y de logs..."
mkdir -p "$APP_DIR" "$LOG_DIR"

echo "==> Copiando el código de la aplicación..."
cp tcp_daemon.py "$APP_DIR/tcp_daemon.py"

echo "==> Aplicando permisos mínimos..."
# El dueño del código es root (nadie puede modificarlo salvo un admin real);
# tcpdaemon solo necesita poder LEERLO y ejecutarlo, no escribirlo:
chown root:"$APP_GROUP" "$APP_DIR/tcp_daemon.py"
chmod 750 "$APP_DIR/tcp_daemon.py"
chown root:"$APP_GROUP" "$APP_DIR"
chmod 750 "$APP_DIR"

# El directorio de logs sí lo necesita escribible por tcpdaemon, pero por
# nadie más (ni siquiera otros usuarios "other" pueden leerlo):
chown "$APP_USER":"$APP_GROUP" "$LOG_DIR"
chmod 750 "$LOG_DIR"

echo "==> Listo. Usuario '$APP_USER' creado, $APP_DIR y $LOG_DIR configurados."
echo "==> Siguiente paso: sudo cp tcp-daemon.service /etc/systemd/system/"
echo "                    sudo systemctl daemon-reload"
echo "                    sudo systemctl enable --now tcp-daemon"
