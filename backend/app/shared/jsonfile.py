"""S2S-133: leer JSON propio en UTF-8, reparando los que Windows guardó con la codificación del sistema.

Antes de S2S-133 el asistente de bienvenida escribía `project.json` sin `encoding`: en Windows salía en cp1252 y el
siguiente arranque fallaba con UnicodeDecodeError (p. ej. un «·» en el nombre). Estos archivos se leen igual y se
reescriben en UTF-8.
"""
from __future__ import annotations

import json
import locale
import logging
from pathlib import Path
from typing import Any

log = logging.getLogger(__name__)


def _legacy_encodings() -> list[str]:
    encs = [locale.getpreferredencoding(False) or "", "cp1252"]
    return [e for i, e in enumerate(encs) if e and e.lower().replace("-", "") not in ("utf8", "utf8sig")
            and e not in encs[:i]]


def read_text_repairing(path: Path) -> str:
    """Texto en UTF-8. Si no lo es, se decodifica con la codificación del sistema y el archivo se reescribe en UTF-8."""
    raw = path.read_bytes()
    try:
        return raw.decode("utf-8-sig")
    except UnicodeDecodeError as first:
        for enc in _legacy_encodings():
            try:
                text = raw.decode(enc)
            except (UnicodeDecodeError, LookupError):
                continue
            try:
                path.write_text(text, encoding="utf-8")
                log.warning("%s no estaba en UTF-8 (%s): reescrito en UTF-8", path, enc)
            except OSError as e:
                log.warning("%s no estaba en UTF-8 (%s) y no se pudo reescribir: %s", path, enc, e)
            return text
        raise first


def read_json(path: Path) -> Any:
    return json.loads(read_text_repairing(path))
