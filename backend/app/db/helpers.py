"""Helpers de serialización y marcas temporales para persistencia (PostgreSQL JSONB / SQLite)."""
from __future__ import annotations

import json
from datetime import datetime, timezone
from typing import Any

JSON_COLUMNS = {
    "tags",
    "files",
    "data",
    "meta",
    "props",
    "technical_scope",
    "acceptance_criteria",
    "changes_trace",
    "test_matrix",
    "findings_resolved",
    "findings_pending",
    "evidence_links",
    "screenshots",
    "methodology_config",
    "role_preferences",
    "layers",
}
JSON_LIST_COLUMNS = JSON_COLUMNS - {"data", "meta", "props", "methodology_config", "role_preferences"}


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def row(r: Any) -> dict[str, Any] | None:
    if r is None:
        return None
    if hasattr(r, "_mapping"):
        d = dict(r._mapping)
    else:
        d = dict(r)
    for k in JSON_COLUMNS & d.keys():
        val = d[k]
        if isinstance(val, (dict, list)):
            continue
        try:
            d[k] = json.loads(val) if val else ([] if k in JSON_LIST_COLUMNS else {})
        except (TypeError, json.JSONDecodeError):
            pass
    return d


def rows(rs: Any) -> list[dict[str, Any]]:
    return [d for r in rs if (d := row(r)) is not None]
