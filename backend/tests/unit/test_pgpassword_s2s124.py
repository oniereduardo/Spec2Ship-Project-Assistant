"""S2S-124: una PGPASSWORD obsoleta (p. ej. de sistema) no deja fuera la contraseña guardada en pgpass.conf.

libpq antepone PGPASSWORD a pgpass.conf. Se simula el servidor: check_login entra solo sin la variable incorrecta.
"""
from __future__ import annotations

import json
import os
from pathlib import Path

import pytest

from app.db import autoselect, migration, session

APP = Path(__file__).resolve().parents[3]
URL = "postgresql+psycopg://localhost:5433/spec2ship"


@pytest.fixture()
def fake_server(monkeypatch: pytest.MonkeyPatch) -> list[str | None]:
    """PostgreSQL de mentira: entra con pgpass (sin PGPASSWORD) o con PGPASSWORD='buena'. Devuelve las PGPASSWORD vistas."""
    seen: list[str | None] = []

    def check_login(url: str, password: str | None = None) -> str:
        env = os.environ.get("PGPASSWORD")
        seen.append(env)
        return "" if env in (None, "buena") else "auth"

    monkeypatch.delenv("ORCH_USE_SQLITE", raising=False)
    monkeypatch.setenv("PGUSER", "postgres")
    monkeypatch.setattr(autoselect, "check_login", check_login)
    monkeypatch.setattr(autoselect, "ensure_database", lambda url: seen.append(os.environ.get("PGPASSWORD")) or False)
    monkeypatch.setattr(migration, "sqlite_counts", lambda p: {"projects": 0, "tasks": 0})
    monkeypatch.setattr(migration, "postgres_project_count", lambda url: 1)
    return seen


def test_stale_pgpassword_is_ignored_when_pgpass_works(tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
                                                         fake_server: list[str | None]) -> None:
    """CA-01: entra sin la variable, sigue sin ella (crear la base) y lo anota; al terminar la variable vuelve."""
    monkeypatch.setenv("PGPASSWORD", "root")
    res = autoselect.decide(tmp_path / "o.db", orch_root=tmp_path, pg_url=URL)
    assert res["engine"] == "postgresql" and res.get("ignored_pgpassword") is True
    assert fake_server == ["root", None, None]  # 1.º con la variable, reintento y ensure_database sin ella
    assert os.environ["PGPASSWORD"] == "root"
    state = json.loads((tmp_path / autoselect.STATE_NAME).read_text(encoding="utf-8"))
    assert state["ignored_pgpassword"] is True and "root" not in json.dumps(state)


def test_wrong_pgpassword_without_valid_pgpass_stays_on_sqlite(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """CA-02: si tampoco entra sin la variable, sigue en SQLite por «auth» y la variable queda intacta."""
    monkeypatch.delenv("ORCH_USE_SQLITE", raising=False)
    monkeypatch.setenv("PGUSER", "postgres")
    monkeypatch.setenv("PGPASSWORD", "root")
    monkeypatch.setattr(autoselect, "check_login", lambda url, password=None: "auth")
    res = autoselect.decide(tmp_path / "o.db", orch_root=tmp_path, pg_url=URL)
    assert res["engine"] == "sqlite" and res["reason"] == "auth" and res["needs_credentials"] is True
    assert "ignored_pgpassword" not in res and os.environ["PGPASSWORD"] == "root"


def test_valid_pgpassword_is_used_as_before(tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
                                            fake_server: list[str | None]) -> None:
    """CA-03: con la variable correcta no hay reintento ni aviso."""
    monkeypatch.setenv("PGPASSWORD", "buena")
    res = autoselect.decide(tmp_path / "o.db", orch_root=tmp_path, pg_url=URL)
    assert res["engine"] == "postgresql" and "ignored_pgpassword" not in res
    assert fake_server == ["buena", "buena"]


def test_backend_engine_drops_the_ignored_pgpassword(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """CA-04: el motor PostgreSQL del backend (y de `orch`) no hereda la variable marcada como ignorada."""
    monkeypatch.setattr(session._config, "ORCH_ROOT", tmp_path)
    monkeypatch.setenv("PGPASSWORD", "root")
    autoselect.write_state(tmp_path, {"engine": "postgresql", "ignored_pgpassword": True})
    url = "postgresql+psycopg://postgres@localhost:1/s2s124_nunca"  # create_engine no conecta
    try:
        session.get_engine(url)
        assert "PGPASSWORD" not in os.environ
    finally:
        session._ENGINES.pop(url, None)

    # Sin la marca (o en SQLite) no se toca
    monkeypatch.setenv("PGPASSWORD", "root")
    autoselect.write_state(tmp_path, {"engine": "postgresql"})
    assert autoselect.drop_ignored_pgpassword(tmp_path) is False and os.environ["PGPASSWORD"] == "root"
    autoselect.write_state(tmp_path, {"engine": "sqlite", "ignored_pgpassword": True})
    assert autoselect.drop_ignored_pgpassword(tmp_path) is False


def test_panel_and_installer_warn_about_the_variable() -> None:
    """CA-05: aviso en la tarjeta «Base de datos» y en el instalador de Windows (sin tocar la variable de sistema)."""
    jsx = (APP / "frontend/src/features/settings/components/DatabaseCard.jsx").read_text(encoding="utf-8")
    assert "state.ignored_pgpassword" in jsx and 'data-testid="db-ignored-pgpassword"' in jsx
    ps1 = (APP / "scripts/install-windows.ps1").read_text(encoding="utf-8-sig")
    assert "GetEnvironmentVariable('PGPASSWORD', 'Machine')" in ps1
    assert "SetEnvironmentVariable('PGPASSWORD', $Password, 'Machine')" not in ps1
