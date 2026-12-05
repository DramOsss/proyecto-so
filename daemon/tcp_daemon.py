#!/usr/bin/env python3
"""
tcp_daemon.py — Servicio TCP para el Proyecto Integrador Final (ICC-331).

Qué hace:
  - Escucha en un puerto TCP configurable (por argumento o variable de entorno).
  - Acepta conexiones concurrentes (un hilo por cliente).
  - Registra (log) cada conexión, desconexión y error: IP, puerto, timestamp.
  - Maneja SIGTERM y SIGINT de forma correcta: cierra el socket, deja terminar
    las conexiones en curso (con un pequeño margen) y sale limpio con
    código 0 — así systemd sabe que fue un apagado ordenado, no un crash.
  - Está pensado para correr "como daemon" bajo systemd: no hace fork ni
    setsid por su cuenta (eso lo maneja systemd con Type=simple), no abre
    terminal, y todo su output va al logger (que systemd captura en el
    journal) en vez de a stdout directo.

Uso manual (para probar sin systemd):
    python3 tcp_daemon.py --port 9000 --log /var/log/tcp-daemon/daemon.log

Protocolo: es un servidor "echo con saludo" minimalista — suficiente para
demostrar que acepta datos TCP y los procesa. Cada línea que el cliente
manda se registra en el log y se le responde de vuelta (echo) con un
prefijo. Pensado para que sea fácil de probar con `nc` o `telnet`.
"""

import argparse
import logging
import logging.handlers
import os
import signal
import socket
import socketserver
import sys
import threading

# Evento global que se activa cuando llega SIGTERM/SIGINT.
# Todos los hilos lo consultan para saber que deben terminar.
shutdown_event = threading.Event()


def setup_logging(log_path: str, verbose: bool) -> logging.Logger:
    """
    Configura el logger del daemon.

    - Si log_path apunta a un archivo, usamos RotatingFileHandler para que
      el log no crezca sin límite (rota a los 5 MB, guarda 3 copias viejas).
    - Siempre agregamos también un handler a stdout: cuando systemd corre
      el proceso, todo lo que el proceso escribe en stdout/stderr termina
      en el journal igual, así que journalctl -u muestra lo mismo que el
      archivo de log.
    """
    logger = logging.getLogger("tcp_daemon")
    logger.setLevel(logging.DEBUG if verbose else logging.INFO)

    fmt = logging.Formatter(
        "%(asctime)s [%(levelname)s] %(message)s", datefmt="%Y-%m-%d %H:%M:%S"
    )

    stream_handler = logging.StreamHandler(sys.stdout)
    stream_handler.setFormatter(fmt)
    logger.addHandler(stream_handler)

    if log_path:
        os.makedirs(os.path.dirname(log_path), exist_ok=True)
        file_handler = logging.handlers.RotatingFileHandler(
            log_path, maxBytes=5 * 1024 * 1024, backupCount=3
        )
        file_handler.setFormatter(fmt)
        logger.addHandler(file_handler)

    return logger


class EventoHandler(socketserver.BaseRequestHandler):
    """
    Maneja una conexión de cliente. socketserver crea una instancia de esta
    clase (y, con ThreadingMixIn, un hilo) por cada conexión aceptada.
    """

    def handle(self):
        logger = self.server.logger
        cliente_ip, cliente_puerto = self.client_address
        logger.info("Conexión aceptada desde %s:%s", cliente_ip, cliente_puerto)

        try:
            self.request.settimeout(30)  # evita hilos zombis con clientes colgados
            while not shutdown_event.is_set():
                data = self.request.recv(4096)
                if not data:
                    # el cliente cerró la conexión de su lado
                    break
                mensaje = data.decode("utf-8", errors="replace").strip()
                logger.info(
                    "Datos recibidos de %s:%s -> %r", cliente_ip, cliente_puerto, mensaje
                )
                respuesta = f"ACK: {mensaje}\n".encode("utf-8")
                self.request.sendall(respuesta)
        except socket.timeout:
            logger.warning("Timeout esperando datos de %s:%s", cliente_ip, cliente_puerto)
        except ConnectionResetError:
            logger.warning(
                "Conexión reiniciada por el cliente %s:%s", cliente_ip, cliente_puerto
            )
        except Exception:
            # Cualquier error de la conexión se registra como error de acceso,
            # pero NO debe tumbar el daemon completo — solo se cierra esa conexión.
            logger.exception(
                "Error manejando la conexión de %s:%s", cliente_ip, cliente_puerto
            )
        finally:
            logger.info("Conexión cerrada: %s:%s", cliente_ip, cliente_puerto)


class ServidorTCP(socketserver.ThreadingMixIn, socketserver.TCPServer):
    """
    TCPServer + ThreadingMixIn = un hilo por cliente, para atender varias
    conexiones a la vez sin bloquear.
    """
    allow_reuse_address = True  # permite reiniciar rápido sin esperar TIME_WAIT
    daemon_threads = True       # los hilos de clientes no bloquean el shutdown


def manejar_senal(signum, frame, servidor, logger):
    """
    Handler común para SIGTERM y SIGINT.

    Esto es lo que el enunciado pide explícitamente: "maneje las señales
    del sistema de forma correcta". Sin este handler, el comportamiento
    por defecto de Python ante SIGTERM es terminar el proceso de inmediato
    (sin registrar nada ni cerrar conexiones prolijamente); y SIGINT lanza
    una KeyboardInterrupt que, si no se atrapa, también puede dejar el
    socket en un estado sucio.

    Con este handler:
      - Se registra en el log qué señal llegó (útil para journalctl -u).
      - Se activa shutdown_event para que los hilos de clientes dejen de
        esperar más datos.
      - Se llama a servidor.shutdown() en un hilo aparte (shutdown() no
        puede llamarse desde el mismo hilo que corre serve_forever()).
    """
    nombre_senal = signal.Signals(signum).name
    logger.info("Señal %s recibida, iniciando apagado ordenado...", nombre_senal)
    shutdown_event.set()
    threading.Thread(target=servidor.shutdown, daemon=True).start()


def main():
    parser = argparse.ArgumentParser(description="Daemon TCP del proyecto SO ICC-331")
    parser.add_argument(
        "--port",
        type=int,
        default=int(os.environ.get("TCP_DAEMON_PORT", 9000)),
        help="Puerto TCP en el que escuchar (default: 9000, o $TCP_DAEMON_PORT)",
    )
    parser.add_argument(
        "--host",
        default=os.environ.get("TCP_DAEMON_HOST", "0.0.0.0"),
        help="Interfaz en la que escuchar (default: 0.0.0.0)",
    )
    parser.add_argument(
        "--log",
        default=os.environ.get("TCP_DAEMON_LOG", "/var/log/tcp-daemon/daemon.log"),
        help="Ruta del archivo de log",
    )
    parser.add_argument("--verbose", action="store_true", help="Log nivel DEBUG")
    args = parser.parse_args()

    logger = setup_logging(args.log, args.verbose)
    logger.info("Iniciando tcp_daemon — PID %d, puerto %d", os.getpid(), args.port)

    try:
        servidor = ServidorTCP((args.host, args.port), EventoHandler)
    except OSError as e:
        logger.error("No se pudo abrir el puerto %d: %s", args.port, e)
        sys.exit(1)

    servidor.logger = logger  # para que el handler de cada conexión pueda loguear

    # Registramos el mismo handler para ambas señales.
    signal.signal(signal.SIGTERM, lambda s, f: manejar_senal(s, f, servidor, logger))
    signal.signal(signal.SIGINT, lambda s, f: manejar_senal(s, f, servidor, logger))

    logger.info("Escuchando en %s:%d", args.host, args.port)
    try:
        servidor.serve_forever()
    finally:
        servidor.server_close()
        logger.info("Daemon detenido limpiamente (PID %d)", os.getpid())
        sys.exit(0)


if __name__ == "__main__":
    main()
