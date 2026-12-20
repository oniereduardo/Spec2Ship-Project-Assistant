"""Pruebas integrales S2S-059 sobre PostgreSQL 16 real (CA-01..CA-13)."""
from __future__ import annotations

import json
import sqlite3
from pathlib import Path

import pytest
from sqlalchemy import text

from app.db import Base, active_database_url, get_conn, get_engine, is_postgresql, normalize_canonical_key
from app.db.migration import migrate_sqlite_to_postgres, restore_pg_backup, rollback_to_sqlite
from app.db.schema import SCHEMA
from app.modules.memory_graph.context_builder import (
    ContextEdgeDTO,
    ContextNodeDTO,
    ContextRequest,
    build_context,
)


def _create_sample_sqlite(db_path: Path) -> None:
    conn = sqlite3.connect(db_path)
    conn.executescript(SCHEMA)
    conn.executescript("""
        ALTER TABLE projects ADD COLUMN analyzer TEXT NOT NULL DEFAULT 'auto';
        ALTER TABLE projects ADD COLUMN repo_connection TEXT NOT NULL DEFAULT '';
        ALTER TABLE tasks ADD COLUMN review_state TEXT NOT NULL DEFAULT '';
        ALTER TABLE tasks ADD COLUMN reviewed_at TEXT;
        ALTER TABLE tasks ADD COLUMN deleted_at TEXT;
        ALTER TABLE tasks ADD COLUMN sprint TEXT NOT NULL DEFAULT '';
        ALTER TABLE tasks ADD COLUMN estimated_hours REAL;
        CREATE TABLE IF NOT EXISTS messages (
          id INTEGER PRIMARY KEY AUTOINCREMENT, project_id TEXT, task_id INTEGER,
          sender TEXT NOT NULL, recipient TEXT NOT NULL DEFAULT '*', kind TEXT NOT NULL DEFAULT 'comment',
          body TEXT NOT NULL, reply_to INTEGER, created_at TEXT NOT NULL, read_at TEXT, read_by TEXT
        );
        CREATE TABLE IF NOT EXISTS agents (
          name TEXT PRIMARY KEY, last_seen TEXT, last_project TEXT, requests INTEGER NOT NULL DEFAULT 0
        );
        CREATE TABLE IF NOT EXISTS task_deps (
          task_id INTEGER NOT NULL, depends_on_id INTEGER NOT NULL, created_at TEXT NOT NULL,
          PRIMARY KEY (task_id, depends_on_id)
        );
        CREATE TABLE IF NOT EXISTS notifications (
          id INTEGER PRIMARY KEY AUTOINCREMENT, kind TEXT NOT NULL DEFAULT 'info', title TEXT NOT NULL,
          body TEXT NOT NULL DEFAULT '', agent TEXT NOT NULL DEFAULT '', project_id TEXT NOT NULL DEFAULT '',
          task_id INTEGER, link TEXT NOT NULL DEFAULT '', level TEXT NOT NULL DEFAULT 'info',
          read_at TEXT, created_at TEXT NOT NULL
        );
    """)
    ts = "2026-12-06T12:00:00+00:00"
    conn.execute(
        "INSERT INTO projects(id,name,path,description,stack,color,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?)",
        ("pay-api", "Pay API", "/tmp/pay-api", "Backend pagos", "python", "#4C8DFF", ts, ts),
    )
    conn.execute(
        "INSERT INTO tasks(id,project_id,code,title,status,priority,task_type,tags,files,created_at,updated_at) "
        "VALUES(42,'pay-api','PAY-042','Endpoint pagos','in_progress','high','feature','[\"api\"]','[\"pay.py\"]',?,?)",
        (ts, ts),
    )
    conn.execute(
        "INSERT INTO graph_nodes(id,type,project_id,label,description,status,tags,meta,source,updated_at) "
        "VALUES('project:pay-api','project','pay-api','Pay API','','implemented','[]','{}','sync',?)",
        (ts,),
    )
    conn.commit()
    conn.close()


def test_context_builder_cross_project_depth_role_and_methodology():
    """CA-12: ContextBuilder puro sobre DTOs resuelve 1er y 2do grado cross-project por EXPOSES/CONSUMES y prioriza por rol."""
    nodes = [
        ContextNodeDTO(id="project:mobile", project_id="mobile", type="project", node_kind="project", label="NovaWallet"),
        ContextNodeDTO(
            id="contract:payments:post",
            project_id="backend",
            canonical_key="api:rest:POST:/api/v1/payments",
            node_kind="contract",
            direction="exposes",
            label="POST /api/v1/payments",
            description="Crea una orden de pago",
        ),
        ContextNodeDTO(
            id="event:payment:settled",
            project_id="ledger",
            canonical_key="event:topic:payment.settled",
            node_kind="event",
            direction="exposes",
            label="payment.settled",
            description="Evento de liquidación",
        ),
        ContextNodeDTO(
            id="rule:kyc-limit",
            project_id="mobile",
            canonical_key="rule:kyc-001",
            node_kind="business_rule",
            label="Límite KYC diario",
        ),
    ]
    edges = [
        ContextEdgeDTO(source="project:mobile", target="contract:payments:post", type="CONSUMES"),
        ContextEdgeDTO(source="contract:payments:post", target="event:payment:settled", type="DEPENDS_ON"),
        ContextEdgeDTO(source="project:mobile", target="rule:kyc-limit", type="GOVERNED_BY"),
    ]

    req_arch = ContextRequest(
        project_id="mobile",
        role="architect",
        methodology_key="enterprise_hybrid",
        max_depth=2,
        max_nodes=10,
        max_tokens=1500,
    )
    res = build_context(nodes, edges, req_arch)
    ids = {it.node.id for it in res.items}
    assert "contract:payments:post" in ids  # 1er grado cross-project
    assert "event:payment:settled" in ids   # 2do grado cross-project
    assert "backend" in res.cross_project_links
    assert "ledger" in res.cross_project_links
    assert res.methodology["key"] == "enterprise_hybrid"
    assert res.estimated_tokens <= 1500


def test_canonical_key_methodology_and_project_members_schema(client):
    """CA-01 & CA-13: canonical_key única por workspace, methodology_key en bootstrap y project_members con role/JSONB."""
    # Verificar usuario local 'default' sembrado y membresía con rol
    with get_conn() as conn:
        u = conn.execute("SELECT id, name FROM users WHERE id='default'").fetchone()
        assert u is not None and u["id"] == "default"

        conn.execute(
            "INSERT INTO project_members(workspace_id, project_id, user_id, role, role_preferences, created_at, updated_at) "
            "VALUES('default','alpha','default','architect','{\"focus\":\"contracts\"}','2026-12-06T00:00:00Z','2026-12-06T00:00:00Z') "
            "ON CONFLICT (workspace_id, project_id, user_id) DO NOTHING"
        )
        m = conn.execute(
            "SELECT role, role_preferences FROM project_members WHERE project_id='alpha' AND user_id='default'"
        ).fetchone()
        assert m is not None and m["role"] == "architect"

        # Cambiar methodology_key de alpha a enterprise_hybrid y comprobar bootstrap
        conn.execute("UPDATE projects SET methodology_key='enterprise_hybrid', logical_project_id=NULL WHERE id='alpha'")

    boot = client.post("/api/projects/alpha/bootstrap", json={"install_agents": False})
    assert boot.status_code == 200, boot.text
    assert boot.json()["methodology"]["key"] == "enterprise_hybrid"
    assert boot.json()["methodology"]["cross_project_contracts"] is True

    # Endpoint /api/graph/context
    ctx = client.get("/api/graph/context?project_id=alpha&role=architect&methodology_key=enterprise_hybrid")
    assert ctx.status_code == 200, ctx.text
    assert ctx.json()["project_id"] == "alpha"
    assert ctx.json()["methodology_key"] == "enterprise_hybrid"

    # Normalización de URIs canónicas
    assert normalize_canonical_key("api:rest:POST:/api/v1/orders") == "api:rest:POST:/api/v1/orders"
    assert normalize_canonical_key(node_id="s2s-059", node_kind="use_case") == "uc:s2s-059"


def test_sqlite_to_postgres_migration_idempotent_sequences_secrets_and_rollback(tmp_path):
    """CA-02, CA-03, CA-04, CA-05, CA-09, CA-10: dry-run, migración real PG16, idempotencia, setval, FK rota, secretos y rollback."""
    if not is_postgresql():
        pytest.skip("Requiere PostgreSQL 16 activo (ORCH_DATABASE_URL)")

    src_sqlite = tmp_path / "source.db"
    _create_sample_sqlite(src_sqlite)
    cfg = tmp_path / "config.json"
    cfg.write_text(json.dumps({"port": 8000, "token": "SUPER_SECRET_TOKEN", "language": "es"}), encoding="utf-8")

    # Crear BD PostgreSQL temporal dedicada para probar migración limpia sin afectar la BD de la sesión
    base_url = active_database_url()
    admin_url = base_url.rsplit("/", 1)[0] + "/postgres"
    mig_db = "spec2ship_mig_unit_test"
    mig_url = base_url.rsplit("/", 1)[0] + f"/{mig_db}"

    admin_eng = get_engine(admin_url)
    with admin_eng.connect().execution_options(isolation_level="AUTOCOMMIT") as c:
        c.execute(text(f'DROP DATABASE IF EXISTS "{mig_db}" WITH (FORCE)'))
        c.execute(text(f'CREATE DATABASE "{mig_db}"'))

    try:
        # 1. Dry-run no modifica destino y excluye secretos
        dry = migrate_sqlite_to_postgres(src_sqlite, mig_url, config_path=cfg, dry_run=True)
        assert dry.ok is True
        assert dry.source_counts["tasks"] == 1
        assert "token" not in dry.non_secret_settings_keys
        assert "port" in dry.non_secret_settings_keys

        # 2. Migración real + verificación de IDs, secuencias y defaults
        r1 = migrate_sqlite_to_postgres(src_sqlite, mig_url, config_path=cfg, dry_run=False)
        assert r1.ok is True
        assert r1.target_counts["projects"] == 1
        assert r1.target_counts["tasks"] == 1
        assert r1.sequences["tasks"] >= 42

        # 3. Idempotencia: segunda corrida no duplica filas
        r2 = migrate_sqlite_to_postgres(src_sqlite, mig_url, config_path=cfg, dry_run=False)
        assert r2.ok is True
        assert r2.target_counts["tasks"] == 1

        # 4. Secuencia > MAX(id): nueva inserción obtiene id > 42
        mig_eng = get_engine(mig_url)
        with mig_eng.begin() as c:
            new_id = c.execute(
                text(
                    "INSERT INTO tasks(project_id, title, created_at, updated_at) "
                    "VALUES('pay-api', 'Post-migración', '2026-12-06T12:05:00Z', '2026-12-06T12:05:00Z') RETURNING id"
                )
            ).scalar()
            assert new_id > 42

        # 5. Integridad (CA-05): FK rota rechazada sin publicar corte
        bad_sqlite = tmp_path / "broken.db"
        _create_sample_sqlite(bad_sqlite)
        bc = sqlite3.connect(bad_sqlite)
        bc.execute("PRAGMA foreign_keys = OFF")
        bc.execute(
            "INSERT INTO tasks(id,project_id,title,created_at,updated_at) VALUES(99,'ghost','Rota','2026-12-06','2026-12-06')"
        )
        bc.commit()
        bc.close()
        bad_res = migrate_sqlite_to_postgres(bad_sqlite, mig_url, dry_run=False)
        assert bad_res.ok is False and any("ghost" in e for e in bad_res.errors)

        # 6. Rollback a SQLite/config (CA-09)
        bdir = tmp_path / "backup-rollback"
        bdir.mkdir()
        (bdir / "orchestrator.db").write_bytes(src_sqlite.read_bytes())
        (bdir / "config.json").write_bytes(cfg.read_bytes())
        rb = rollback_to_sqlite(bdir, tmp_path / "restored.db", tmp_path / "restored-config.json")
        assert Path(rb["restored_db"]).is_file() and rb["restored_config"] is True
    finally:
        with admin_eng.connect().execution_options(isolation_level="AUTOCOMMIT") as c:
            c.execute(text(f'DROP DATABASE IF EXISTS "{mig_db}" WITH (FORCE)'))
