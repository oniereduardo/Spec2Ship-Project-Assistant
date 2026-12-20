"""S2S-127: NTLM (solo NTLMv2) para autenticarse ante el proxy de una conexión GitLab/GitHub.

Lo usa la pasarela de salida (egress_gateway) en el `CONNECT` al proxy. NTLM va ligado a la conexión: el mensaje de
negociación (tipo 1), el desafío del proxy (tipo 2, en el 407) y la respuesta (tipo 3) viajan por el mismo socket.

- Solo NTLMv2 (MS-NLMP §3.3.2): nunca NTLMv1 ni LM, inseguros y desactivados en los dominios actuales.
- MD4 propio (RFC 1320): OpenSSL 3 ya no lo ofrece en `hashlib`, y el hash NT lo necesita.
- Si el desafío trae marca de tiempo (MsvAvTimestamp), la respuesta lleva MIC y la LmChallengeResponse va a ceros,
  como pide MS-NLMP §3.1.5.1.2.
- Usuario como `DOMINIO\\usuario` o `usuario@dominio` (o solo `usuario`, si el proxy no pide dominio).
- La contraseña solo vive en memoria durante el cálculo; nada de esto se registra.
"""
from __future__ import annotations

import hmac
import os
import socket
import struct
import time

SIGNATURE = b"NTLMSSP\x00"

# Flags (MS-NLMP §2.2.2.5)
UNICODE = 0x00000001
OEM = 0x00000002
REQUEST_TARGET = 0x00000004
SIGN = 0x00000010
SEAL = 0x00000020
NTLM = 0x00000200
ALWAYS_SIGN = 0x00008000
EXTENDED_SESSIONSECURITY = 0x00080000
TARGET_INFO = 0x00800000
VERSION = 0x02000000
N128 = 0x20000000
KEY_EXCH = 0x40000000
N56 = 0x80000000

NEGOTIATE_FLAGS = UNICODE | OEM | REQUEST_TARGET | NTLM | ALWAYS_SIGN | EXTENDED_SESSIONSECURITY | N128 | N56

# AV_PAIR (MS-NLMP §2.2.2.1)
AV_EOL = 0
AV_FLAGS = 6
AV_TIMESTAMP = 7

# Versión que se anuncia (solo informativa): Windows 10, NTLM revisión 15
_VERSION = struct.pack("<BBH3xB", 10, 0, 19041, 15)


class NtlmError(ValueError):
    """Mensaje NTLM del proxy no válido."""


# ── MD4 (RFC 1320) ──────────────────────────────────────────────────────────────────────────────────────────────

def _rotl(x: int, n: int) -> int:
    x &= 0xFFFFFFFF
    return ((x << n) | (x >> (32 - n))) & 0xFFFFFFFF


def md4(data: bytes) -> bytes:
    """MD4 de `data` (RFC 1320)."""
    msg = bytearray(data)
    bit_len = (8 * len(data)) & 0xFFFFFFFFFFFFFFFF
    msg.append(0x80)
    while len(msg) % 64 != 56:
        msg.append(0)
    msg += struct.pack("<Q", bit_len)
    a, b, c, d = 0x67452301, 0xEFCDAB89, 0x98BADCFE, 0x10325476
    f = lambda x, y, z: (x & y) | (~x & z)  # noqa: E731
    g = lambda x, y, z: (x & y) | (x & z) | (y & z)  # noqa: E731
    h = lambda x, y, z: x ^ y ^ z  # noqa: E731
    for off in range(0, len(msg), 64):
        x = struct.unpack("<16I", bytes(msg[off:off + 64]))
        aa, bb, cc, dd = a, b, c, d
        for i in range(16):
            k, s = i, (3, 7, 11, 19)[i % 4]
            if i % 4 == 0:
                a = _rotl(a + f(b, c, d) + x[k], s)
            elif i % 4 == 1:
                d = _rotl(d + f(a, b, c) + x[k], s)
            elif i % 4 == 2:
                c = _rotl(c + f(d, a, b) + x[k], s)
            else:
                b = _rotl(b + f(c, d, a) + x[k], s)
        for i in range(16):
            k, s = (i % 4) * 4 + i // 4, (3, 5, 9, 13)[i % 4]
            if i % 4 == 0:
                a = _rotl(a + g(b, c, d) + x[k] + 0x5A827999, s)
            elif i % 4 == 1:
                d = _rotl(d + g(a, b, c) + x[k] + 0x5A827999, s)
            elif i % 4 == 2:
                c = _rotl(c + g(d, a, b) + x[k] + 0x5A827999, s)
            else:
                b = _rotl(b + g(c, d, a) + x[k] + 0x5A827999, s)
        order = (0, 8, 4, 12, 2, 10, 6, 14, 1, 9, 5, 13, 3, 11, 7, 15)
        for i in range(16):
            k, s = order[i], (3, 9, 11, 15)[i % 4]
            if i % 4 == 0:
                a = _rotl(a + h(b, c, d) + x[k] + 0x6ED9EBA1, s)
            elif i % 4 == 1:
                d = _rotl(d + h(a, b, c) + x[k] + 0x6ED9EBA1, s)
            elif i % 4 == 2:
                c = _rotl(c + h(d, a, b) + x[k] + 0x6ED9EBA1, s)
            else:
                b = _rotl(b + h(c, d, a) + x[k] + 0x6ED9EBA1, s)
        a, b, c, d = (a + aa) & 0xFFFFFFFF, (b + bb) & 0xFFFFFFFF, (c + cc) & 0xFFFFFFFF, (d + dd) & 0xFFFFFFFF
    return struct.pack("<4I", a, b, c, d)


# ── NTLMv2 (MS-NLMP §3.3.2) ─────────────────────────────────────────────────────────────────────────────────────

def _hmac_md5(key: bytes, data: bytes) -> bytes:
    return hmac.new(key, data, "md5").digest()


def split_user(user: str, domain: str = "") -> tuple[str, str]:
    """`DOMINIO\\usuario` o `usuario@dominio` → (usuario, dominio). Un dominio explícito manda."""
    if "\\" in user:
        dom, _, name = user.partition("\\")
        return name, domain or dom
    if "@" in user and not domain:
        name, _, dom = user.rpartition("@")
        return name, dom
    return user, domain


def ntowf_v2(password: str, user: str, domain: str) -> bytes:
    nt_hash = md4(password.encode("utf-16-le"))
    return _hmac_md5(nt_hash, (user.upper() + domain).encode("utf-16-le"))


def ntlmv2_response(response_key: bytes, server_challenge: bytes, client_challenge: bytes, timestamp: bytes,
                    av_pairs: bytes) -> tuple[bytes, bytes, bytes]:
    """(NtChallengeResponse, LmChallengeResponse, SessionBaseKey)."""
    temp = b"\x01\x01" + b"\x00" * 6 + timestamp + client_challenge + b"\x00" * 4 + av_pairs + b"\x00" * 4
    nt_proof = _hmac_md5(response_key, server_challenge + temp)
    lm = _hmac_md5(response_key, server_challenge + client_challenge) + client_challenge
    return nt_proof + temp, lm, _hmac_md5(response_key, nt_proof)


# ── mensajes ────────────────────────────────────────────────────────────────────────────────────────────────────

def negotiate_message() -> bytes:
    """Mensaje tipo 1 (sin dominio ni equipo: el proxy los conoce por el tipo 3)."""
    return SIGNATURE + struct.pack("<II", 1, NEGOTIATE_FLAGS) + struct.pack("<HHI", 0, 0, 0) * 2


class Challenge:
    """Mensaje tipo 2 del proxy."""

    def __init__(self, raw: bytes) -> None:
        if len(raw) < 32 or raw[:8] != SIGNATURE or struct.unpack("<I", raw[8:12])[0] != 2:
            raise NtlmError("el proxy no envió un desafío NTLM válido")
        self.raw = raw
        self.flags = struct.unpack("<I", raw[20:24])[0]
        self.server_challenge = raw[24:32]
        self.target_info = b""
        if len(raw) >= 48:
            length, _, offset = struct.unpack("<HHI", raw[40:48])
            if length and offset + length <= len(raw):
                self.target_info = raw[offset:offset + length]
        self.av = self._parse_av(self.target_info)

    @staticmethod
    def _parse_av(data: bytes) -> list[tuple[int, bytes]]:
        out: list[tuple[int, bytes]] = []
        i = 0
        while i + 4 <= len(data):
            av_id, length = struct.unpack("<HH", data[i:i + 4])
            if av_id == AV_EOL:
                break
            out.append((av_id, data[i + 4:i + 4 + length]))
            i += 4 + length
        return out

    def get(self, av_id: int) -> bytes | None:
        return next((v for k, v in self.av if k == av_id), None)


def _filetime_now() -> bytes:
    return struct.pack("<Q", int((time.time() + 11644473600) * 10_000_000))


def authenticate_message(negotiate: bytes, challenge: Challenge, user: str, password: str, domain: str = "",
                         workstation: str | None = None, *, client_challenge: bytes | None = None,
                         timestamp: bytes | None = None) -> bytes:
    """Mensaje tipo 3 con NTLMv2. `client_challenge`/`timestamp` fijos solo en pruebas."""
    name, dom = split_user(user, domain)
    ws = (workstation if workstation is not None else socket.gethostname().split(".")[0][:15]).upper()
    cc = client_challenge or os.urandom(8)
    server_ts = challenge.get(AV_TIMESTAMP)
    ts = timestamp or server_ts or _filetime_now()
    use_mic = server_ts is not None
    av = [(k, v) for k, v in challenge.av if k != AV_FLAGS]
    flags_value = struct.unpack("<I", challenge.get(AV_FLAGS) or b"\x00\x00\x00\x00")[0]
    if use_mic:
        flags_value |= 0x2  # el mensaje lleva MIC
    if use_mic or challenge.get(AV_FLAGS) is not None:
        av.append((AV_FLAGS, struct.pack("<I", flags_value)))
    av_bytes = b"".join(struct.pack("<HH", k, len(v)) + v for k, v in av) + struct.pack("<HH", AV_EOL, 0)
    key = ntowf_v2(password, name, dom)
    nt, lm, session_key = ntlmv2_response(key, challenge.server_challenge, cc, ts, av_bytes)
    if use_mic:
        lm = b"\x00" * 24
    # Sin firma ni cifrado (tras autenticarse, el túnel es TLS de extremo a extremo): sin intercambio de clave
    flags = (challenge.flags | UNICODE | VERSION) & ~(OEM | KEY_EXCH | SIGN | SEAL)
    fields = [lm, nt, dom.encode("utf-16-le"), name.encode("utf-16-le"), ws.encode("utf-16-le"), b""]
    header_len = 88  # firma, tipo, 6 campos, flags, versión y MIC
    payload, offset, descriptors = b"", header_len, b""
    for f in fields:
        descriptors += struct.pack("<HHI", len(f), len(f), offset)
        payload += f
        offset += len(f)
    head = SIGNATURE + struct.pack("<I", 3) + descriptors + struct.pack("<I", flags) + _VERSION
    msg = head + b"\x00" * 16 + payload
    if use_mic:
        mic = _hmac_md5(session_key, negotiate + challenge.raw + msg)
        msg = head + mic + payload
    return msg


__all__ = ["md4", "ntowf_v2", "ntlmv2_response", "split_user", "negotiate_message", "Challenge",
           "authenticate_message", "NtlmError", "NEGOTIATE_FLAGS"]
