"""S2S-128: confianza TLS de las conexiones GitLab/GitHub.

- Por defecto se confía en los certificados del sistema (`truststore`: llavero de macOS, almacén de Windows, OpenSSL del
  sistema en Linux). Así funciona un proxy que inspecciona HTTPS si su certificado raíz está instalado en el equipo.
- Si no lo está, el usuario puede confiar en el certificado concreto que presenta el servidor de UNA conexión. Se guarda
  (PEM y huella SHA-256, no son secretos) en `config.json` › `git_tls` y solo vale para esa conexión.
- La verificación del certificado y del nombre del servidor nunca se desactiva: el token viaja en cada petición.
- Si el servidor presenta luego otro certificado, vuelve a fallar y se muestra el nuevo. Nunca se acepta solo.
"""
from __future__ import annotations

import base64
import binascii
import hashlib
import os
import re
import socket
import ssl
import subprocess
import sys
import tempfile
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from app.core import settings
from app.core.config import ORCH_ROOT
from app.modules.integrations import egress_store as es

try:  # dependencia de requirements.txt; sin ella, los certificados raíz de Python (como antes)
    import truststore
except ImportError:  # pragma: no cover
    truststore = None  # type: ignore[assignment]

TLS_TIMEOUT = 8
_PEM = re.compile(rb"-----BEGIN CERTIFICATE-----(.+?)-----END CERTIFICATE-----", re.S)
_lock = threading.Lock()


class TrustInvalid(ValueError):
    """El archivo o la huella no sirven. Mensaje legible."""


# ── certificados ─────────────────────────────────────────────────────────────────────────────────────────────────

def fingerprint(der: bytes) -> str:
    """SHA-256 en el formato que muestran navegadores y sistemas: AB:CD:…"""
    h = hashlib.sha256(der).hexdigest().upper()
    return ":".join(h[i:i + 2] for i in range(0, len(h), 2))


def same_fingerprint(a: str, b: str) -> bool:
    norm = lambda s: re.sub(r"[^0-9a-f]", "", (s or "").lower())  # noqa: E731
    return bool(norm(a)) and norm(a) == norm(b)


def parse_certificates(data: bytes | str) -> list[bytes]:
    """DER de los certificados de un archivo .pem/.crt/.cer (PEM, uno o varios, o DER). Vacío si no hay ninguno."""
    raw = data.encode() if isinstance(data, str) else bytes(data)
    found = [m.group(1) for m in _PEM.finditer(raw)]
    if found:
        out = []
        for body in found:
            try:
                out.append(base64.b64decode(b"".join(body.split()), validate=True))
            except (binascii.Error, ValueError):
                continue
        return [d for d in out if _decode(d)]
    return [raw] if raw[:1] == b"\x30" and _decode(raw) else []


def _decode(der: bytes) -> dict[str, Any] | None:
    """Campos de un certificado con el decodificador de la biblioteca estándar (sin dependencias). None si no es X.509."""
    try:
        pem = ssl.DER_cert_to_PEM_cert(der)
    except (ValueError, TypeError):
        return None
    fd, path = tempfile.mkstemp(suffix=".pem")
    try:
        with os.fdopen(fd, "w", encoding="ascii") as f:
            f.write(pem)
        return ssl._ssl._test_decode_cert(path)  # type: ignore[attr-defined]  # noqa: SLF001 — estable desde Python 2
    except (ssl.SSLError, ValueError, OSError, AttributeError):
        return None
    finally:
        try:
            os.unlink(path)
        except OSError:
            pass


def _name(rdns: Any) -> str:
    """«CN=…, O=…» a partir del sujeto o el emisor decodificados."""
    short = {"commonName": "CN", "organizationName": "O", "organizationalUnitName": "OU", "countryName": "C"}
    parts = []
    for rdn in rdns or ():
        for key, value in rdn:
            if key in short:
                parts.append(f"{short[key]}={value}")
    return ", ".join(parts)


def _iso(when: str | None) -> str:
    if not when:
        return ""
    try:
        return datetime.fromtimestamp(ssl.cert_time_to_seconds(when), timezone.utc).isoformat(timespec="seconds")
    except (ValueError, OverflowError):
        return ""


def cert_info(der: bytes) -> dict[str, Any]:
    """Lo que ve el usuario antes de confiar: sujeto, emisor, validez, huella y si es autofirmado (un raíz)."""
    d = _decode(der)
    if d is None:
        raise TrustInvalid("No es un certificado X.509 válido")
    subject, issuer = _name(d.get("subject")), _name(d.get("issuer"))
    return {"subject": subject, "issuer": issuer, "not_before": _iso(d.get("notBefore")),
            "not_after": _iso(d.get("notAfter")), "sha256": fingerprint(der),
            "self_signed": d.get("subject") == d.get("issuer")}


# ── confianza guardada ───────────────────────────────────────────────────────────────────────────────────────────

def trusted(conn_id: str | None) -> dict[str, Any] | None:
    """Certificado de confianza de la conexión: {pem, sha256, subject, issuer, not_before, not_after, self_signed,
    trusted_at} o None."""
    if not conn_id:
        return None
    raw = (settings.load().get("git_tls") or {}).get(conn_id)
    if not isinstance(raw, dict) or not raw.get("pem"):
        return None
    ders = parse_certificates(str(raw["pem"]))
    if not ders:
        return None
    return {**cert_info(ders[0]), "pem": ssl.DER_cert_to_PEM_cert(ders[0]), "trusted_at": raw.get("trusted_at", "")}


def trusted_public(conn_id: str | None) -> dict[str, Any] | None:
    t = trusted(conn_id)
    return {k: v for k, v in t.items() if k != "pem"} if t else None


def save(conn_id: str, der: bytes) -> dict[str, Any]:
    if not es.exists(conn_id):
        raise KeyError(conn_id)
    info = cert_info(der)
    with _lock:
        all_ = dict(settings.load().get("git_tls") or {})
        all_[conn_id] = {"pem": ssl.DER_cert_to_PEM_cert(der), "sha256": info["sha256"],
                         "trusted_at": datetime.now(timezone.utc).isoformat(timespec="seconds")}
        settings.update({"git_tls": all_})
    _clear_bundles(conn_id)
    return trusted_public(conn_id) or info


def forget(conn_id: str) -> None:
    with _lock:
        all_ = dict(settings.load().get("git_tls") or {})
        if all_.pop(conn_id, None) is not None:
            settings.update({"git_tls": all_})
    _clear_bundles(conn_id)


# ── contextos TLS ────────────────────────────────────────────────────────────────────────────────────────────────

def system_context() -> ssl.SSLContext:
    """Verificación con los certificados del sistema (y del nombre del servidor)."""
    if truststore is not None:
        return truststore.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    return ssl.create_default_context()


def context_for(conn_id: str | None) -> ssl.SSLContext:
    """Contexto de una conexión: los certificados del sistema más su certificado de confianza, si lo tiene.

    Un raíz (autofirmado) se añade a los del sistema. Un certificado que no es raíz (el del servidor o un intermedio,
    cuando el servidor no envía su raíz) se usa como ancla con cadena parcial: se confía en él y en lo que firme, y el
    nombre del servidor se sigue verificando."""
    t = trusted(conn_id)
    if t and not t["self_signed"]:
        ctx = ssl.create_default_context()
        ctx.load_verify_locations(cadata=t["pem"])
        ctx.verify_flags |= getattr(ssl, "VERIFY_X509_PARTIAL_CHAIN", 0x80000)
        return ctx
    ctx = system_context()
    if t:
        ctx.load_verify_locations(cadata=t["pem"])
    return ctx


def _unverified_chain(tls: ssl.SSLSocket) -> list[bytes]:
    """Cadena que presenta el servidor (DER, del servidor al raíz). Python ≥ 3.13 la da; 3.10–3.12, en privado."""
    for owner in (tls, getattr(tls, "_sslobj", None)):
        fn = getattr(owner, "get_unverified_chain", None)
        if fn is None:
            continue
        try:
            chain = fn() or []
        except (ssl.SSLError, ValueError, AttributeError):
            continue
        out: list[bytes] = []
        for c in chain:
            if isinstance(c, (bytes, bytearray)):
                out.append(bytes(c))
            elif hasattr(c, "public_bytes"):  # _ssl.Certificate (3.10–3.12): PEM por defecto
                pem = c.public_bytes()
                out.append(ssl.PEM_cert_to_DER_cert(pem) if isinstance(pem, str) else bytes(pem))
        if out:
            return out
    leaf = tls.getpeercert(binary_form=True)
    return [leaf] if leaf else []


def peer_chain(conn_id: str, host: str, port: int) -> list[bytes]:
    """Abre TLS con el servidor por la ruta de la conexión SIN verificar, solo para enseñar su cadena al usuario."""
    from app.modules.integrations import egress_gateway as gw

    sock, _info = gw.dial_info(conn_id, host, port)
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    ctx.check_hostname = False
    ctx.verify_mode = ssl.CERT_NONE  # nada se envía por esta conexión: solo se lee el certificado
    sock.settimeout(TLS_TIMEOUT)
    with ctx.wrap_socket(sock, server_hostname=host) as tls:
        return _unverified_chain(tls)


def proposed(chain: list[bytes]) -> bytes | None:
    """El certificado que se propone confiar: el más alto de la cadena (normalmente el raíz del proxy, que vale para
    todos los servidores que inspecciona y no caduca cada pocos días como el de cada servidor)."""
    return chain[-1] if chain else None


def check(conn_id: str, host: str, port: int, sock: socket.socket | None = None) -> tuple[str, str]:
    """Saludo TLS verificado por la ruta de la conexión con su contexto: ("ok", ""), ("untrusted", motivo) si el
    certificado no se acepta, o ("error", motivo) si falla otra cosa (red, saludo incompleto…). Con `sock`, sobre esa
    conexión ya abierta por la ruta (y la cierra)."""
    from app.modules.integrations import egress_gateway as gw
    from app.modules.integrations import net_interfaces as ni

    if sock is None:
        try:
            sock, _info = gw.dial_info(conn_id, host, port)
        except (ni.EgressError, OSError) as e:
            return "error", str(getattr(e, "detail", "") or e)
    sock.settimeout(TLS_TIMEOUT)
    try:
        with context_for(conn_id).wrap_socket(sock, server_hostname=host):
            return "ok", ""
    except ssl.SSLCertVerificationError as e:
        return "untrusted", str(e.verify_message or e.reason or e)
    except (ssl.SSLError, OSError) as e:
        return "error", str(e)
    finally:
        sock.close()


# ── git ──────────────────────────────────────────────────────────────────────────────────────────────────────────

_roots_cache: dict[str, str] = {}


def system_roots_pem() -> str:
    """Certificados raíz del sistema en PEM, para git: con `http.sslCAInfo` git deja de usar los suyos."""
    if "pem" in _roots_cache:
        return _roots_cache["pem"]
    pems: list[str] = []
    if sys.platform == "win32":
        for store in ("ROOT", "CA"):
            try:
                for der, enc, _trust in ssl.enum_certificates(store):  # type: ignore[attr-defined]
                    if enc == "x509_asn":
                        pems.append(ssl.DER_cert_to_PEM_cert(der))
            except (OSError, AttributeError):
                pass
    elif sys.platform == "darwin":
        for kc in ("/System/Library/Keychains/SystemRootCertificates.keychain", "/Library/Keychains/System.keychain"):
            try:
                r = subprocess.run(["security", "find-certificate", "-a", "-p", kc], capture_output=True, text=True,
                                   timeout=10)
                if r.returncode == 0:
                    pems.append(r.stdout)
            except (OSError, subprocess.SubprocessError):
                pass
    if not pems:
        paths = ssl.get_default_verify_paths()
        for f in (paths.cafile, paths.openssl_cafile, "/etc/ssl/certs/ca-certificates.crt", "/etc/pki/tls/certs/ca-bundle.crt"):
            if f and Path(f).is_file():
                try:
                    pems.append(Path(f).read_text(encoding="utf-8", errors="ignore"))
                    break
                except OSError:
                    pass
    _roots_cache["pem"] = "\n".join(p.strip() for p in pems if p.strip()) + "\n"
    return _roots_cache["pem"]


def _bundle_dir() -> Path:
    return ORCH_ROOT / "tls"


def _clear_bundles(conn_id: str) -> None:
    for f in _bundle_dir().glob(f"git-{conn_id}-*.pem"):
        try:
            f.unlink()
        except OSError:
            pass


def git_ca_bundle(conn_id: str | None) -> Path | None:
    """PEM para `http.sslCAInfo` de git: raíces del sistema más el certificado de confianza de la conexión. None si la
    conexión no tiene ninguno (git sigue con sus certificados de siempre)."""
    t = trusted(conn_id)
    if not t or not conn_id:
        return None
    path = _bundle_dir() / f"git-{conn_id}-{t['sha256'].replace(':', '')[:16].lower()}.pem"
    if not path.is_file():
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        tmp.write_text(system_roots_pem() + t["pem"], encoding="utf-8")
        tmp.replace(path)
    return path
