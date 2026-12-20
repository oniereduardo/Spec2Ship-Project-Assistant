"""#1180 — Proyectos lógicos (Fase 1): modelo, migraciones, metodologías, rol analyst, endpoints y grafo."""
from __future__ import annotations

import sqlite3
import subprocess
from pathlib import Path

from sqlalchemy import create_engine, text

from app.core.config import MEMBER_ROLES, METHODOLOGY_CATALOG
from app.db.migration import _validate_referential_integrity
from app.db.models import Base
from app.db.upgrade import add_missing_columns, compute_repo_key
from app.modules.memory_graph import mcp_server


def test_ca01_idempotent_sqlite_upgrade_and_analyst_check(tmp_path: Path) -> None:
    """CA-01: BD SQLite previa arranca dos veces con backfill 1:1, repo_key seguro y CHECK actualizado para analyst."""
    db_file = tmp_path / "legacy.db"
    repo_dir = tmp_path / "demo-repo"
    repo_dir.mkdir()
    subprocess.run(["git", "-C", str(repo_dir), "init", "-q"], check=True)
    subprocess.run(
        ["git", "-C", str(repo_dir), "remote", "add", "origin", "https://oauth2:SUPERSECRET@gitlab.example.com/team/Demo-Repo.git"],
        check=True,
    )

    # Creamos una BD en el formato anterior (sin logical_projects ni columnas nuevas, y con CHECK antiguo en project_members)
    raw = sqlite3.connect(db_file)
    raw.executescript(
        f"""
        CREATE TABLE users (id TEXT PRIMARY KEY, name TEXT NOT NULL, email TEXT NOT NULL, created_at TEXT NOT NULL, updated_at TEXT NOT NULL);
        INSERT INTO users VALUES ('default','Local','','2026-01-01','2026-01-01');
        CREATE TABLE projects (
          id TEXT PRIMARY KEY, workspace_id TEXT NOT NULL DEFAULT 'default', visibility TEXT NOT NULL DEFAULT 'workspace',
          name TEXT NOT NULL, path TEXT NOT NULL UNIQUE, description TEXT NOT NULL DEFAULT '', stack TEXT NOT NULL DEFAULT '',
          color TEXT NOT NULL DEFAULT '', analyzer TEXT NOT NULL DEFAULT 'auto', repo_connection TEXT NOT NULL DEFAULT '',
          methodology_key TEXT NOT NULL DEFAULT 'spec_driven', methodology_config TEXT NOT NULL DEFAULT '{{}}',
          created_at TEXT NOT NULL, updated_at TEXT NOT NULL
        );
        INSERT INTO projects(id,name,path,color,methodology_key,created_at,updated_at)
        VALUES ('demo','Demo App','{repo_dir}','#7C7CF0','scrum','2026-01-01','2026-01-01');
        CREATE TABLE project_members (
          id INTEGER PRIMARY KEY AUTOINCREMENT, workspace_id TEXT NOT NULL DEFAULT 'default',
          project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
          user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
          role TEXT NOT NULL DEFAULT 'architect' CHECK (role IN ('architect','pm','backend_dev','frontend_dev','mobile_dev','qa_engineer','devops')),
          role_preferences TEXT NOT NULL DEFAULT '{{}}',
          created_at TEXT NOT NULL, updated_at TEXT NOT NULL
        );
        INSERT INTO project_members(project_id,user_id,role,created_at,updated_at)
        VALUES ('demo','default','architect','2026-01-01','2026-01-01');
        """
    )
    raw.commit()
    raw.close()

    eng = create_engine(f"sqlite:///{db_file}")
    Base.metadata.create_all(bind=eng, checkfirst=True)
    with eng.begin() as conn:
        added1 = add_missing_columns(conn)
    assert "projects.logical_project_id" in added1
    assert "projects.repo_key" in added1

    # Segunda ejecución: idempotente, no añade columnas ni altera datos
    with eng.begin() as conn:
        added2 = add_missing_columns(conn)
        assert added2 == []
        p = conn.execute(text("SELECT logical_project_id, repo_key FROM projects WHERE id='demo'")).mappings().one()
        assert p["logical_project_id"] == "demo"
        assert p["repo_key"] == "gitlab.example.com/team/demo-repo"
        assert "SUPERSECRET" not in p["repo_key"]
        lp = conn.execute(text("SELECT id, name, methodology_key, color FROM logical_projects WHERE id='demo'")).mappings().one()
        assert lp["name"] == "Demo App"
        assert lp["methodology_key"] == "scrum"
        # Verificar que el CHECK de project_members ahora acepta 'analyst'
        conn.execute(text("UPDATE project_members SET role='analyst' WHERE project_id='demo'"))
        role_after = conn.execute(text("SELECT role FROM project_members WHERE project_id='demo'")).scalar()
        assert role_after == "analyst"


def test_ca02_migration_referential_integrity_and_repo_key_security(tmp_path: Path) -> None:
    """CA-02: _validate_referential_integrity valida logical_project_id y project_members; compute_repo_key sin secretos."""
    errs = _validate_referential_integrity({
        "logical_projects": [{"id": "lp1"}],
        "projects": [{"id": "p1", "logical_project_id": "lp_missing"}],
        "project_members": [{"id": 1, "project_id": "p_missing"}],
    })
    assert any("logical_project_id" in e for e in errs)
    assert any("project_members" in e for e in errs)

    # Sin git remote -> hash local estable
    plain = tmp_path / "no-git"
    plain.mkdir()
    rk = compute_repo_key(str(plain))
    assert rk.startswith("local/") and len(rk) > 10


def test_ca03_crud_match_link_scan_and_memory_first(client, tmp_path: Path) -> None:
    """CA-03: CRUD /api/logical-projects, /match (match único y empate), /link, /scan y /memory-first."""
    # Crear 2 proyectos lógicos
    r1 = client.post(
        "/api/logical-projects",
        json={
            "name": "NovaWallet",
            "project_type": "mobile_app",
            "layers": [
                {"kind": "mobile", "stack": "Flutter", "analyzer": "flutter"},
                {"kind": "backend", "stack": "FastAPI Python", "analyzer": "python"},
            ],
            "methodology_key": "rup",
            "domain_context": "Billetera móvil y backend de pagos",
            "color": "#7C7CF0",
        },
    )
    assert r1.status_code == 201, r1.text
    lp1 = r1.json()
    assert lp1["id"] == "novawallet"

    r2 = client.post(
        "/api/logical-projects",
        json={
            "name": "PortalWeb",
            "project_type": "web_app",
            "layers": [{"kind": "backend", "stack": "FastAPI Python", "analyzer": "python"}],
            "methodology_key": "waterfall",
        },
    )
    assert r2.status_code == 201, r2.text

    # /match: Flutter coincide solo con NovaWallet; Python empata entre ambos -> null; vacío -> null
    m = client.post(
        "/api/logical-projects/match",
        json={
            "repos": [
                {"path": "/tmp/app-flutter", "detected_analyzer": "flutter", "stack": "Flutter"},
                {"path": "/tmp/api-py", "detected_analyzer": "python", "stack": "FastAPI Python"},
                {"path": "/tmp/unknown", "detected_analyzer": "auto", "stack": ""},
            ]
        },
    )
    assert m.status_code == 200, m.text
    by_path = {x["repo_path"]: x for x in m.json()["matches"]}
    assert by_path["/tmp/app-flutter"]["logical_project_id"] == "novawallet"
    assert by_path["/tmp/app-flutter"]["layer_kind"] == "mobile"
    assert by_path["/tmp/api-py"]["logical_project_id"] is None  # empate
    assert by_path["/tmp/unknown"]["logical_project_id"] is None

    # /onboarding/scan incluye repo_key y layer_kind
    ws_dir = tmp_path / "ws"
    (ws_dir / "mi-flutter").mkdir(parents=True)
    (ws_dir / "mi-flutter" / "pubspec.yaml").write_text("name: mi_flutter\n", encoding="utf-8")
    sc = client.post("/api/onboarding/scan", json={"path": str(ws_dir)})
    assert sc.status_code == 200, sc.text
    item = next(x for x in sc.json()["found"] if x["name"] == "mi-flutter")
    assert item["layer_kind"] == "mobile"
    assert item["repo_key"].startswith("local/")

    # Vincular proyecto existente 'alpha' (aunque no tenga stack) manualmente a 'novawallet'
    lk = client.put("/api/projects/alpha/link", json={"logical_project_id": "novawallet", "layer_kind": "backend"})
    assert lk.status_code == 200, lk.text
    assert lk.json()["logical_project_id"] == "novawallet"
    assert lk.json()["layer_kind"] == "backend"

    # Borrar proyecto lógico deja logical_project_id = NULL sin borrar 'alpha'
    dl = client.delete("/api/logical-projects/novawallet")
    assert dl.status_code == 200, dl.text
    p_after = client.get("/api/projects").json()
    alpha = next(p for p in p_after if p["id"] == "alpha")
    assert alpha["logical_project_id"] is None

    # /api/agents/memory-first/status responde con estado por agente
    mf = client.get("/api/agents/memory-first/status")
    assert mf.status_code == 200, mf.text
    assert isinstance(mf.json().get("agents"), list)


def test_ca04_ca05_methodologies_analyst_graph_and_sibling_context(client, tmp_path: Path) -> None:
    """CA-04 & CA-05: rup/waterfall + analyst + nodo logical_project + aristas PART_OF + sibling_repos en contexto."""
    assert "rup" in METHODOLOGY_CATALOG and "waterfall" in METHODOLOGY_CATALOG
    for key in ("spec_driven", "scrum", "kanban", "enterprise_hybrid", "rup", "waterfall"):
        assert "artifacts_by_stage" in METHODOLOGY_CATALOG[key]
        assert "recommended_skills" in METHODOLOGY_CATALOG[key]
        assert "planning_guide" in METHODOLOGY_CATALOG[key]
    assert "analyst" in MEMBER_ROLES

    # Registrar un segundo proyecto 'gamma' y vincular 'alpha' y 'gamma' al mismo proyecto lógico
    gamma_dir = tmp_path / "gamma"
    gamma_dir.mkdir()
    rb = client.post("/api/projects", json={"id": "gamma", "name": "Gamma Service", "path": str(gamma_dir), "stack": "Python"})
    assert rb.status_code == 201, rb.text

    lp = client.post(
        "/api/logical-projects",
        json={"id": "suite-prod", "name": "Suite Producto", "project_type": "distributed_system", "methodology_key": "rup"},
    )
    assert lp.status_code == 201, lp.text

    assert client.put("/api/projects/alpha/link", json={"logical_project_id": "suite-prod", "layer_kind": "frontend"}).status_code == 200
    assert client.put("/api/projects/gamma/link", json={"logical_project_id": "suite-prod", "layer_kind": "backend"}).status_code == 200

    # Topología tiene nodo logical_project y aristas PART_OF
    topo = client.get("/api/graph/topology").json()
    nodes_by_id = {n["id"]: n for n in topo["nodes"]}
    assert "logical:suite-prod" in nodes_by_id
    assert nodes_by_id["logical:suite-prod"]["node_kind"] == "logical_project"
    part_of = [l for l in topo["links"] if l["type"] == "PART_OF" and l["target"] == "logical:suite-prod"]
    sources = {l["source"] for l in part_of}
    assert {"project:alpha", "project:gamma"}.issubset(sources)

    # get_project_context incluye logical_project y sibling_repos
    ctx = mcp_server.get_project_context("alpha")
    assert ctx["logical_project"]["id"] == "suite-prod"
    assert any(s["id"] == "gamma" for s in ctx["sibling_repos"])
