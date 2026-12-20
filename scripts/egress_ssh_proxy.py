"""S2S-126: ProxyCommand de SSH para que `git fetch` de un remoto SSH salga por la ruta de su conexión.

    ssh -o ProxyCommand="'<python>' '<este script>' %h %p" …

Abre `CONNECT host:puerto` en la pasarela local de Spec2Ship (URL con el token de la conexión en la variable
S2S_EGRESS_PROXY, nunca en argv) y une la entrada y la salida estándar con el túnel. Solo biblioteca estándar.
"""
from __future__ import annotations

import base64
import os
import select
import socket
import sys
import urllib.parse


def main() -> int:
    if len(sys.argv) != 3:
        print("Uso: egress_ssh_proxy.py <host> <puerto>", file=sys.stderr)
        return 2
    host, port = sys.argv[1], sys.argv[2]
    proxy = urllib.parse.urlsplit(os.environ.get("S2S_EGRESS_PROXY", ""))
    if not proxy.hostname or not proxy.port:
        print("Spec2Ship: falta la pasarela de salida (S2S_EGRESS_PROXY)", file=sys.stderr)
        return 1
    auth = base64.b64encode(f"{urllib.parse.unquote(proxy.username or '')}:{urllib.parse.unquote(proxy.password or '')}"
                            .encode()).decode()
    target = f"[{host}]:{port}" if ":" in host else f"{host}:{port}"
    sock = socket.create_connection((proxy.hostname, proxy.port), timeout=30)
    sock.sendall(f"CONNECT {target} HTTP/1.1\r\nHost: {target}\r\nProxy-Authorization: Basic {auth}\r\n\r\n".encode())
    head = b""
    while b"\r\n\r\n" not in head:
        chunk = sock.recv(1)
        if not chunk:
            break
        head += chunk
    status = head.split(b"\r\n", 1)[0].decode("iso-8859-1", "replace")
    if " 200 " not in f"{status} ":
        code = next((ln.split(b":", 1)[1].strip().decode() for ln in head.split(b"\r\n")
                     if ln.lower().startswith(b"x-s2s-egress-error:")), "")
        print(f"Spec2Ship: la ruta de salida no abrió {target} ({status}{', ' + code if code else ''})", file=sys.stderr)
        return 1
    sock.settimeout(None)
    stdin, stdout = sys.stdin.buffer.raw, sys.stdout.buffer.raw
    if os.name == "nt":  # select no admite tuberías en Windows: un hilo para cada sentido
        import threading

        def up() -> None:
            while True:
                data = stdin.read(65536)
                if not data:
                    try:
                        sock.shutdown(socket.SHUT_WR)
                    except OSError:
                        pass
                    return
                sock.sendall(data)
        threading.Thread(target=up, daemon=True).start()
        while True:
            data = sock.recv(65536)
            if not data:
                return 0
            stdout.write(data)
            stdout.flush()
    fds = [stdin, sock]
    while sock in fds:
        readable, _, _ = select.select(fds, [], [])
        if stdin in readable:
            data = os.read(stdin.fileno(), 65536)
            if data:
                sock.sendall(data)
            else:
                fds.remove(stdin)
                try:
                    sock.shutdown(socket.SHUT_WR)
                except OSError:
                    pass
        if sock in readable:
            data = sock.recv(65536)
            if not data:
                break
            os.write(stdout.fileno(), data)
    return 0


if __name__ == "__main__":
    sys.exit(main())
