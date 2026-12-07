#!/usr/bin/env python3
"""
tcp_daemon.py - daemon TCP para el proyecto de SO (ICC-331).

Escucha en un puerto configurable, acepta varias conexiones a la vez
(un hilo por cliente) y loguea todo lo que pasa. Maneja SIGTERM/SIGINT
para que systemd pueda pararlo limpio.

Uso suelto (sin systemd), para probar:
    python3 tcp_daemon.py --port 9000 --log /var/log/tcp-daemon/daemon.log

Es básicamente un echo server con ACK, para poder probarlo fácil con nc.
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

# se activa cuando llega SIGTERM/SIGINT, los hilos lo chequean para saber
# que ya deben terminar
shutdown_event = threading.Event()


def setup_logging(log_path: str, verbose: bool) -> logging.Logger:
    """
    Logger con dos salidas: stdout (para que journalctl lo agarre cuando
    corre bajo systemd) y un archivo rotativo (5MB, 3 backups) para no
    llenar el disco.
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
    """Una instancia/hilo de esto por cada cliente que se conecta."""

    def handle(self):
        logger = self.server.logger
        cliente_ip, cliente_puerto = self.client_address
        logger.info("Conexión aceptada desde %s:%s", cliente_ip, cliente_puerto)

        try:
            self.request.settimeout(30)  # para no dejar hilos colgados
            while not shutdown_event.is_set():
                data = self.request.recv(4096)
                if not data:
                    break  # el cliente cerró de su lado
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
            # que falle una conexión no debe tumbar el daemon entero
            logger.exception(
                "Error manejando la conexión de %s:%s", cliente_ip, cliente_puerto
            )
        finally:
            logger.info("Conexión cerrada: %s:%s", cliente_ip, cliente_puerto)


class ServidorTCP(socketserver.ThreadingMixIn, socketserver.TCPServer):
    """Un hilo por cliente para poder atender varios a la vez."""
    allow_reuse_address = True  # para poder reiniciar rápido sin TIME_WAIT
    daemon_threads = False
    block_on_close = True

def manejar_senal(signum, frame, servidor, logger):
    """
    Handler de SIGTERM/SIGINT. Sin esto, Python mata el proceso de una vez
    sin cerrar nada bien. Aquí: logueamos, activamos el evento para que
    los hilos de clientes paren, y llamamos shutdown() desde otro hilo
    (no se puede llamar desde el mismo hilo que corre serve_forever).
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

    servidor.logger = logger

    signal.signal(signal.SIGTERM, lambda s, f: manejar_senal(s, f, servidor, logger))
    signal.signal(signal.SIGINT, lambda s, f: manejar_senal(s, f, servidor, logger))

    logger.info("Escuchando en %s:%d", args.host, args.port)
    try:
        servidor.serve_forever()
    finally:
        servidor.server_close()
        logger.info("Daemon detenido limpiamente (PID %d)", os.getpid())



if __name__ == "__main__":
    main()
