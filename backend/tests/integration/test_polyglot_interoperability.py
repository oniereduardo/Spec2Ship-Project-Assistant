"""Pruebas E2E de Interoperabilidad Políglota Cross-Project (Tree-sitter + CanonicalResolver + MCP)."""
from __future__ import annotations

import json
from pathlib import Path


def test_polyglot_java_spring_and_flutter_dart_e2e_via_mcp(client, tmp_path: Path):
    """Backend Java/Spring Boot expone POST /api/v1/transfers y evento tx.settled;
    app Flutter/Dart consume POST /api/v1/transfers. El grafo los conecta automáticamente
    por canonical_key y el agente consumidor inspecciona el contrato vía MCP sin leer el repo Java.
    """
    # 1. Proyecto proveedor: Java / Spring Boot
    java_repo = tmp_path / "payments_java"
    (java_repo / "src" / "main" / "java" / "com" / "acme").mkdir(parents=True)
    (java_repo / "pom.xml").write_text(
        "<project><groupId>com.acme</groupId><artifactId>payments-api</artifactId><version>1.2.0</version></project>",
        encoding="utf-8",
    )
    (java_repo / "src" / "main" / "java" / "com" / "acme" / "TransferRequest.java").write_text(
        """
        package com.acme;
        public class TransferRequest {
            @NotNull private String accountId;
            @NotNull private BigDecimal amount;
            private String currency;
        }
        """,
        encoding="utf-8",
    )
    (java_repo / "src" / "main" / "java" / "com" / "acme" / "TransferController.java").write_text(
        """
        package com.acme;
        @RestController
        @RequestMapping("/api/v1")
        public class TransferController {
            @PostMapping("/transfers")
            public TransferResponse createTransfer(@RequestBody TransferRequest req) {
                kafkaTemplate.send("tx.settled", req);
                return null;
            }
            @GetMapping("/transfers/{transferId}")
            public TransferResponse getTransfer(String transferId) {
                return null;
            }
        }
        """,
        encoding="utf-8",
    )

    # 2. Proyecto consumidor: Flutter / Dart
    dart_repo = tmp_path / "wallet_flutter"
    (dart_repo / "lib" / "data").mkdir(parents=True)
    (dart_repo / "pubspec.yaml").write_text(
        "name: wallet_flutter\nversion: 2.0.0\ndependencies:\n  crypto_core:\n    path: ../crypto_core\n",
        encoding="utf-8",
    )
    (dart_repo / "lib" / "data" / "transfer_api.dart").write_text(
        """
        class TransferApi {
          Future<void> sendTransfer(Map<String, dynamic> body) async {
            await dio.post('/api/v1/transfers', data: body);
          }
          Future<void> fetchOne(String id) async {
            await dio.get('/api/v1/transfers/$id');
          }
        }
        """,
        encoding="utf-8",
    )

    assert client.post("/api/projects", json={"id": "payments-java", "name": "Payments Java", "path": str(java_repo), "stack": "Java · Spring Boot"}).status_code == 201
    assert client.post("/api/projects", json={"id": "wallet-flutter", "name": "Wallet Flutter", "path": str(dart_repo), "stack": "Flutter · Dart"}).status_code == 201

    # Ingestar ambos repositorios
    r_java = client.post("/api/graph/ingest", json={"project_id": "payments-java", "scan_repo": True, "env": "prod", "branch": "main"})
    assert r_java.status_code == 200
    j_sum = r_java.json()
    assert j_sum["contracts_detected"] >= 4  # POST /transfers, GET /transfers/{id}, event tx.settled, maven pkg

    r_dart = client.post("/api/graph/ingest", json={"project_id": "wallet-flutter", "scan_repo": True, "env": "prod", "branch": "main"})
    assert r_dart.status_code == 200
    d_sum = r_dart.json()
    assert d_sum["cross_project_resolved"] >= 2  # POST /transfers + GET /transfers/{id} resueltos al mismo nodo!

    # Verificar que POST /api/v1/transfers existe como UN SOLO nodo canónico en el grafo
    g = client.get("/api/graph").json()
    transfer_nodes = [n for n in g["nodes"] if n.get("canonical_key") == "api:rest:POST:/api/v1/transfers"]
    assert len(transfer_nodes) == 1
    transfer_nid = transfer_nodes[0]["id"]
    transfer_edges = [(e["source"], e["type"], e["target"]) for e in g["edges"] if e["target"] == transfer_nid]
    assert ("project:payments-java", "EXPOSES", transfer_nid) in transfer_edges
    assert ("project:wallet-flutter", "CONSUMES", transfer_nid) in transfer_edges

    # 3. Verificar protocolo MCP JSON-RPC 2.0 sobre POST /api/mcp
    init_resp = client.post("/api/mcp", json={"jsonrpc": "2.0", "id": 1, "method": "initialize"}).json()
    assert init_resp["result"]["serverInfo"]["name"] == "spec2ship-memory-graph"

    list_resp = client.post("/api/mcp", json={"jsonrpc": "2.0", "id": 2, "method": "tools/list"}).json()
    tool_names = {t["name"] for t in list_resp["result"]["tools"]}
    assert {
        "get_ecosystem_neighbors",
        "inspect_contract",
        "check_integration_compatibility",
        "get_project_context", "get_task_context",
        "search_memory_graph",
        "sync_api_contracts",
        "test_api_endpoint",
        "plan_missing_api_endpoints",
        "read_memory_node",
    } <= tool_names

    # 3a. get_ecosystem_neighbors desde Flutter encuentra a Java aguas arriba
    nb_resp = client.post(
        "/api/mcp",
        json={
            "jsonrpc": "2.0",
            "id": 3,
            "method": "tools/call",
            "params": {"name": "get_ecosystem_neighbors", "arguments": {"project_id": "wallet-flutter", "depth": 2}},
        },
    ).json()
    assert nb_resp["result"]["isError"] is False
    nb = nb_resp["result"]["structuredContent"]
    assert any(u["project_id"] == "payments-java" for u in nb["upstream"])
    shared_keys = {c["canonical_key"] for c in nb["shared_contracts"]}
    assert "api:rest:POST:/api/v1/transfers" in shared_keys
    assert "api:rest:GET:/api/v1/transfers/{id}" in shared_keys

    # 3b. inspect_contract devuelve el JSON Schema extraído del DTO Java TransferRequest
    ic_resp = client.post(
        "/api/mcp",
        json={
            "jsonrpc": "2.0",
            "id": 4,
            "method": "tools/call",
            "params": {"name": "inspect_contract", "arguments": {"canonical_key": "api:rest:POST:/api/v1/transfers", "env": "prod"}},
        },
    ).json()
    assert ic_resp["result"]["isError"] is False
    contract = ic_resp["result"]["structuredContent"]
    assert contract["providers"] == ["payments-java"]
    assert contract["consumers"] == ["wallet-flutter"]
    assert set(contract["languages"]) >= {"java", "dart"}
    props = contract["json_schema"]["properties"]
    assert props["accountId"]["type"] == "string"
    assert props["amount"]["type"] == "number"
    assert "accountId" in contract["json_schema"]["required"]
    assert "amount" in contract["json_schema"]["required"]

    # 3c. check_integration_compatibility
    cc_resp = client.post(
        "/api/mcp",
        json={
            "jsonrpc": "2.0",
            "id": 5,
            "method": "tools/call",
            "params": {"name": "check_integration_compatibility", "arguments": {"project_id": "wallet-flutter"}},
        },
    ).json()
    compat = cc_resp["result"]["structuredContent"]
    assert compat["checked_contracts"] >= 2
    assert compat["breaking_changes"] == []


def test_breaking_change_detection_between_provider_and_consumer(client, tmp_path: Path):
    """Detecta breaking changes cuando el esquema consumido diverge del contrato OpenAPI del proveedor."""
    p1 = tmp_path / "billing_py"
    p2 = tmp_path / "web_ts"
    p1.mkdir()
    p2.mkdir()
    assert client.post("/api/projects", json={"id": "billing-py", "name": "Billing Py", "path": str(p1)}).status_code == 201
    assert client.post("/api/projects", json={"id": "web-ts", "name": "Web TS", "path": str(p2)}).status_code == 201

    # Proveedor expone POST /api/v1/invoices con amount: number y currency: string (required)
    provider_openapi = {
        "openapi": "3.0.3",
        "info": {"title": "Billing", "version": "2.0.0"},
        "paths": {
            "/api/v1/invoices": {
                "post": {
                    "summary": "Create invoice",
                    "requestBody": {
                        "content": {
                            "application/json": {
                                "schema": {
                                    "type": "object",
                                    "properties": {
                                        "amount": {"type": "number"},
                                        "currency": {"type": "string"},
                                    },
                                    "required": ["amount", "currency"],
                                }
                            }
                        }
                    },
                    "responses": {"201": {"description": "Created"}, "422": {"description": "Validation error"}},
                }
            }
        },
    }
    assert client.post("/api/graph/ingest", json={"project_id": "billing-py", "openapi_spec": provider_openapi, "direction": "exposes"}).status_code == 200

    # Consumidor envía amount como string (type_mismatch) y legacy_code (missing_field) y omite currency (missing_required_field)
    consumer_openapi = {
        "openapi": "3.0.3",
        "info": {"title": "Web", "version": "1.0.0"},
        "paths": {
            "/api/v1/invoices": {
                "post": {
                    "requestBody": {
                        "content": {
                            "application/json": {
                                "schema": {
                                    "type": "object",
                                    "properties": {
                                        "amount": {"type": "string"},
                                        "legacy_code": {"type": "string"},
                                    },
                                    "required": ["amount"],
                                }
                            }
                        }
                    }
                }
            }
        },
    }
    r_cons = client.post("/api/graph/ingest", json={"project_id": "web-ts", "openapi_spec": consumer_openapi, "direction": "consumes"})
    assert r_cons.status_code == 200
    assert len(r_cons.json()["breaking_changes"]) == 3

    # check_integration_compatibility vía REST y MCP reporta status == "breaking"
    compat = client.get("/api/graph/compatibility/web-ts").json()
    assert compat["status"] == "breaking"
    kinds = {b["kind"] for b in compat["breaking_changes"]}
    assert kinds == {"type_mismatch", "missing_field", "missing_required_field"}


def test_topology_excludes_hidden_projects(client, tmp_path: Path):
    """GET /api/memory-graph/topology omite proyectos deshabilitados en settings.hidden_projects."""
    a = tmp_path / "active_p"
    b = tmp_path / "disabled_p"
    a.mkdir()
    b.mkdir()
    assert client.post("/api/projects", json={"id": "active-p", "name": "Active P", "path": str(a)}).status_code == 201
    assert client.post("/api/projects", json={"id": "disabled-p", "name": "Disabled P", "path": str(b)}).status_code == 201
    assert client.post("/api/graph/sync", json={}).status_code == 200
    assert client.patch("/api/settings", json={"hidden_projects": ["disabled-p"]}).status_code == 200

    topo = client.get("/api/memory-graph/topology").json()
    pids = {n["project_id"] for n in topo["nodes"] if n["node_kind"] == "project"}
    assert "active-p" in pids
    assert "disabled-p" not in pids


def test_delete_project_cleans_private_knowledge_and_preserves_shared_contracts(client, tmp_path: Path):
    """Al eliminar un proyecto proveedor se borra su conocimiento privado, pero los contratos
    compartidos se preservan para que el consumidor reciba aviso orphaned_consumer.
    """
    prov = tmp_path / "prov_api"
    cons = tmp_path / "cons_app"
    (prov / "app").mkdir(parents=True)
    (cons / "lib").mkdir(parents=True)
    (prov / "app" / "r.py").write_text(
        'from fastapi import APIRouter\nrouter = APIRouter(prefix="/api/v1")\n'
        '@router.get("/shared-item")\ndef shared(): return {}\n'
        '@router.get("/private-only")\ndef priv(): return {}\n',
        encoding="utf-8",
    )
    (cons / "lib" / "api.dart").write_text(
        "Future<void> f() async { await dio.get('/api/v1/shared-item'); }\n",
        encoding="utf-8",
    )

    assert client.post("/api/projects", json={"id": "prov-api", "name": "Prov API", "path": str(prov)}).status_code == 201
    assert client.post("/api/projects", json={"id": "cons-app", "name": "Cons App", "path": str(cons)}).status_code == 201
    assert client.post("/api/graph/ingest", json={"project_id": "prov-api", "scan_repo": True}).status_code == 200
    assert client.post("/api/graph/ingest", json={"project_id": "cons-app", "scan_repo": True}).status_code == 200
    assert client.patch("/api/settings", json={"hidden_projects": ["prov-api"]}).status_code == 200

    res = client.delete("/api/projects/prov-api?purge_files=false")
    assert res.status_code == 200
    body = res.json()
    assert body["deleted"] == "prov-api"
    assert body["preserved_shared_nodes"] == 1

    # hidden_projects quedó limpio
    assert "prov-api" not in (client.get("/api/settings").json().get("hidden_projects") or [])

    # El endpoint privado desapareció; el compartido sobrevivió y ahora dispara warning orphaned_consumer
    g = client.get("/api/graph").json()
    keys = {n.get("canonical_key") for n in g["nodes"]}
    assert "api:rest:GET:/api/v1/private-only" not in keys
    assert "api:rest:GET:/api/v1/shared-item" in keys

    compat = client.get("/api/graph/compatibility/cons-app").json()
    assert compat["status"] == "warning"
    assert any(w["kind"] == "orphaned_consumer" and w["canonical_key"] == "api:rest:GET:/api/v1/shared-item" for w in compat["warnings"])


def test_graph_sync_includes_rules_and_skills_without_wiping_contracts(client, root, tmp_path: Path):
    """POST /api/graph/sync incorpora reglas (business_rule) y skills (capability) con GOVERNED_BY
    sin eliminar los contratos previamente ingestados.
    """
    (root / "core-rules").mkdir(parents=True, exist_ok=True)
    (root / "core-rules" / "01-demo-rule.md").write_text("# Regla Demo\nTodo endpoint valida payload.\n", encoding="utf-8")
    (root / "skills" / "demo-skill").mkdir(parents=True, exist_ok=True)
    (root / "skills" / "demo-skill" / "SKILL.md").write_text(
        "---\nname: Demo Skill\ndescription: Habilidad de prueba\n---\n# Demo Skill\n",
        encoding="utf-8",
    )

    repo = tmp_path / "svc_rules"
    (repo / "app").mkdir(parents=True)
    (repo / "app" / "api.py").write_text(
        'from fastapi import APIRouter\nrouter = APIRouter(prefix="/api/v1")\n'
        '@router.get("/ping")\ndef ping(): return {"ok": True}\n',
        encoding="utf-8",
    )
    assert client.post("/api/projects", json={"id": "svc-rules", "name": "Svc Rules", "path": str(repo)}).status_code == 201
    assert client.post("/api/graph/ingest", json={"project_id": "svc-rules", "scan_repo": True}).status_code == 200
    assert client.post("/api/graph/sync", json={"project_id": "svc-rules"}).status_code == 200

    g = client.get("/api/graph").json()
    by_id = {n["id"]: n for n in g["nodes"]}
    assert "rule:global:01-demo-rule" in by_id
    assert by_id["rule:global:01-demo-rule"]["node_kind"] == "business_rule"
    assert "cap:skill:demo-skill" in by_id
    assert by_id["cap:skill:demo-skill"]["node_kind"] == "capability"
    # Contrato previo sigue intacto tras graph/sync
    assert any(n.get("canonical_key") == "api:rest:GET:/api/v1/ping" for n in g["nodes"])
    gov = {(e["source"], e["type"], e["target"]) for e in g["edges"] if e["type"] == "GOVERNED_BY"}
    assert ("project:svc-rules", "GOVERNED_BY", "rule:global:01-demo-rule") in gov
    assert ("project:svc-rules", "GOVERNED_BY", "cap:skill:demo-skill") in gov


def test_extractors_skip_hidden_dirs_passthrough_and_client_openapi(client, tmp_path):
    """Omite .widget_preview, descarta wrappers passthrough, resuelve apiClient/Dart y marca OpenAPI cliente como CONSUMES."""
    from app.modules.memory_graph.canonical_resolver import normalize_api_path

    assert normalize_api_path("/api/integrations${qs}") == "/api/integrations"
    assert normalize_api_path("/api/items{id}") == "/api/items/{id}"

    # 1. Repo cliente puro Flutter con .widget_preview, OpenAPI en docs y cliente Dio con variable local
    fl_repo = tmp_path / "fl_wallet"
    (fl_repo / ".widget_preview").mkdir(parents=True)
    (fl_repo / "docs").mkdir(parents=True)
    (fl_repo / "lib" / "data").mkdir(parents=True)
    (fl_repo / "pubspec.yaml").write_text("name: fl_wallet\nversion: 1.0.0\ndependencies:\n  dio: ^5.0.0\n", encoding="utf-8")
    (fl_repo / ".widget_preview" / "pubspec.yaml").write_text("name: widget_preview_scaffold\nversion: 0.0.1\n", encoding="utf-8")
    (fl_repo / "docs" / "openapi_wallet.json").write_text(
        json.dumps(
            {
                "openapi": "3.0.3",
                "info": {"title": "Wallet API", "version": "1.0.0"},
                "paths": {"/api/v1/wallets": {"get": {"summary": "Listar wallets"}}},
            }
        ),
        encoding="utf-8",
    )
    (fl_repo / "lib" / "data" / "wallet_ds.dart").write_text(
        "class WalletDs {\n"
        "  Future<void> load(dio, String baseUrl) async {\n"
        "    final url = '$baseUrl/api/v1/transfers';\n"
        "    await dio.get(url);\n"
        "    await dio.post('/budgets');\n"
        "  }\n"
        "}\n",
        encoding="utf-8",
    )

    # 2. Repo full-stack Java Spring Boot + React con axios.create(baseURL) y wrapper passthrough
    fs_repo = tmp_path / "barito_fs"
    (fs_repo / "backend" / "src" / "main" / "java").mkdir(parents=True)
    (fs_repo / "frontend" / "src" / "core").mkdir(parents=True)
    (fs_repo / "frontend" / "src" / "api").mkdir(parents=True)
    (fs_repo / "backend" / "pom.xml").write_text(
        "<project><groupId>cu.demo</groupId><artifactId>barito</artifactId><version>1.0</version></project>",
        encoding="utf-8",
    )
    (fs_repo / "backend" / "src" / "main" / "java" / "CuentaController.java").write_text(
        '@RequestMapping("/api/v1/cuentas")\n'
        "public class CuentaController {\n"
        '  @GetMapping("") public void list() {}\n'
        "}\n",
        encoding="utf-8",
    )
    (fs_repo / "frontend" / "src" / "core" / "api.ts").write_text(
        "import axios from 'axios';\n"
        "export const apiClient = axios.create({ baseURL: import.meta.env.VITE_API_URL || 'http://localhost:8080/api/v1' });\n",
        encoding="utf-8",
    )
    (fs_repo / "frontend" / "src" / "api" / "cuentas.ts").write_text(
        "export const getCuentas = () => apiClient.get('/cuentas');\n"
        "export const passthrough = (path = '') => api.patch(`/api/integrations${path}`);\n",
        encoding="utf-8",
    )

    assert client.post("/api/projects", json={"id": "fl-wallet", "name": "FL Wallet", "path": str(fl_repo)}).status_code == 201
    assert client.post("/api/projects", json={"id": "barito-fs", "name": "Barito FS", "path": str(fs_repo)}).status_code == 201
    assert client.post("/api/graph/ingest", json={"project_id": "fl-wallet", "scan_repo": True}).status_code == 200
    assert client.post("/api/graph/ingest", json={"project_id": "barito-fs", "scan_repo": True}).status_code == 200

    g = client.get("/api/graph").json()
    ckeys = {n.get("canonical_key") for n in g["nodes"]}
    assert "pkg:dart:widget_preview_scaffold" not in ckeys
    assert "api:rest:PATCH:/api/integrations{id}" not in ckeys
    assert "api:rest:PATCH:/api/integrations/{id}" not in ckeys
    assert "api:rest:GET:/api/v1/transfers" in ckeys
    assert "api:rest:POST:/budgets" in ckeys
    assert "api:rest:GET:/api/v1/cuentas" in ckeys

    # En fl-wallet (cliente puro), OpenAPI en docs/ debe registrarse como CONSUMES, no EXPOSES
    edges = {(e["source"], e["type"], e["target"]) for e in g["edges"]}
    assert ("project:fl-wallet", "CONSUMES", "canonical:api:rest:GET:/api/v1/wallets") in edges
    assert ("project:fl-wallet", "EXPOSES", "canonical:api:rest:GET:/api/v1/wallets") not in edges
    # En barito-fs, el frontend con apiClient baseURL='/api/v1' coincide con el backend Spring Boot
    assert ("project:barito-fs", "EXPOSES", "canonical:api:rest:GET:/api/v1/cuentas") in edges
    assert ("project:barito-fs", "CONSUMES", "canonical:api:rest:GET:/api/v1/cuentas") in edges


def test_stack_aware_rules_and_skills_linking_and_no_gov_cross_leak(client, tmp_path):
    """Reglas/skills específicas de stack solo gobiernan proyectos compatibles y ContextBuilder no cruza por GOVERNED_BY."""
    from app.core import config as cfg

    (cfg.ORCH_ROOT / "core-rules").mkdir(parents=True, exist_ok=True)
    (cfg.ORCH_ROOT / "core-rules" / "01-universal.md").write_text("# Regla Universal\nAplica a todos.\n", encoding="utf-8")
    (cfg.ORCH_ROOT / "core-rules" / "agent-role.md").write_text(
        "# Reglas de Arquitectura de MobileApp\nDirectrices exclusivas para el proyecto MobileApp.\n",
        encoding="utf-8",
    )
    (cfg.ORCH_ROOT / "skills" / "create-bloc").mkdir(parents=True, exist_ok=True)
    (cfg.ORCH_ROOT / "skills" / "create-bloc" / "SKILL.md").write_text(
        "---\nname: create-bloc\ndescription: Workflow Flutter BLoC\n---\n# Crear BLoC Flutter\n",
        encoding="utf-8",
    )
    (cfg.ORCH_ROOT / "skills" / "postgresql").mkdir(parents=True, exist_ok=True)
    (cfg.ORCH_ROOT / "skills" / "postgresql" / "SKILL.md").write_text(
        "---\nname: postgresql\ndescription: Optimización PostgreSQL\n---\n# PostgreSQL\n",
        encoding="utf-8",
    )
    (cfg.ORCH_ROOT / "skills" / "code-review").mkdir(parents=True, exist_ok=True)
    (cfg.ORCH_ROOT / "skills" / "code-review" / "SKILL.md").write_text(
        "---\nname: code-review\ndescription: Revisión general de código\n---\n# Code Review\n",
        encoding="utf-8",
    )

    py_repo = tmp_path / "py_api"
    py_repo.mkdir()
    (py_repo / "requirements.txt").write_text("fastapi==0.115.0\npsycopg[binary]==3.2.0\n", encoding="utf-8")
    fl_repo = tmp_path / "mobile_app"
    fl_repo.mkdir()
    (fl_repo / "pubspec.yaml").write_text("name: mobile_app\ndependencies:\n  isar: ^3.1.0\n", encoding="utf-8")

    assert client.post("/api/projects", json={"id": "py-api", "name": "PyApi", "stack": "Python · FastAPI", "path": str(py_repo)}).status_code == 201
    assert client.post("/api/projects", json={"id": "mobile-app", "name": "MobileApp", "stack": "Flutter · Isar", "path": str(fl_repo)}).status_code == 201
    assert client.post("/api/graph/sync", json={}).status_code == 200

    g = client.get("/api/graph").json()
    gov = {(e["source"], e["target"]) for e in g["edges"] if e["type"] == "GOVERNED_BY"}
    # Transversales en ambos
    assert ("project:py-api", "rule:global:01-universal") in gov
    assert ("project:mobile-app", "rule:global:01-universal") in gov
    assert ("project:py-api", "cap:skill:code-review") in gov
    assert ("project:mobile-app", "cap:skill:code-review") in gov
    # Específicas por stack/proyecto sin contaminación cruzada
    assert ("project:py-api", "cap:skill:postgresql") in gov
    assert ("project:mobile-app", "cap:skill:postgresql") not in gov
    assert ("project:mobile-app", "cap:skill:create-bloc") in gov
    assert ("project:py-api", "cap:skill:create-bloc") not in gov
    assert ("project:mobile-app", "rule:global:agent-role") in gov
    assert ("project:py-api", "rule:global:agent-role") not in gov

    # ContextBuilder no debe reportar cross_project_links solo por compartir reglas globales
    ctx = client.get("/api/graph/context", params={"project_id": "py-api", "role": "architect"}).json()
    assert ctx["cross_project_links"] == []


def test_mcp_memory_tools_and_install_to_agents(client, tmp_path, monkeypatch):
    """Servidor MCP expone las 5 herramientas y POST/DELETE install-agent configura clientes sin borrar otros MCPs."""
    from app.modules.integrations import mcps_service

    # 1. MCP tools/list + get_project_context + search_memory_graph
    repo = tmp_path / "svc_mcp"
    repo.mkdir()
    (repo / "app.py").write_text(
        "from fastapi import FastAPI\napp = FastAPI()\n@app.get('/api/v1/health')\ndef health(): return {'ok': True}\n",
        encoding="utf-8",
    )
    assert client.post("/api/projects", json={"id": "svc-mcp", "name": "Svc MCP", "path": str(repo)}).status_code == 201
    assert client.post("/api/graph/ingest", json={"project_id": "svc-mcp", "scan_repo": True}).status_code == 200

    tools_resp = client.post("/api/mcp", json={"jsonrpc": "2.0", "id": 10, "method": "tools/list", "params": {}}).json()
    names = {t["name"] for t in tools_resp["result"]["tools"]}
    assert {
        "get_ecosystem_neighbors",
        "inspect_contract",
        "check_integration_compatibility",
        "get_project_context", "get_task_context",
        "search_memory_graph",
        "sync_api_contracts",
        "test_api_endpoint",
        "plan_missing_api_endpoints",
        "read_memory_node",
    } <= names

    ctx_resp = client.post(
        "/api/mcp",
        json={
            "jsonrpc": "2.0",
            "id": 11,
            "method": "tools/call",
            "params": {"name": "get_project_context", "arguments": {"project_id": "svc-mcp", "role": "architect", "query": "health"}},
        },
    ).json()
    assert ctx_resp["result"]["isError"] is False
    assert ctx_resp["result"]["structuredContent"]["project_id"] == "svc-mcp"

    srch_resp = client.post(
        "/api/mcp",
        json={
            "jsonrpc": "2.0",
            "id": 12,
            "method": "tools/call",
            "params": {"name": "search_memory_graph", "arguments": {"query": "health", "project_id": "svc-mcp"}},
        },
    ).json()
    assert srch_resp["result"]["isError"] is False
    assert any(it["canonical_key"] == "api:rest:GET:/api/v1/health" for it in srch_resp["result"]["structuredContent"]["items"])

    # 2. Registrar MCP HTTP (si bootstrap no lo creó ya) y probar instalación/desinstalación idempotente en Antigravity, Claude y OpenCode
    created = client.post(
        "/api/mcps",
        json={"id": "spec2ship-memory-graph", "name": "Spec2Ship Memory Graph", "type": "http", "url": "http://127.0.0.1:8000/api/mcp"},
    )
    assert created.status_code in (201, 409)

    ag_cfg = tmp_path / "antigravity_mcp.json"
    ag_cfg.write_text(json.dumps({"mcpServers": {"existing": {"command": "echo"}}}), encoding="utf-8")
    cl_cfg = tmp_path / "claude.json"
    oc_cfg = tmp_path / "opencode.json"
    monkeypatch.setitem(mcps_service._AGENT_MCP_PATHS, "antigravity", [ag_cfg])
    monkeypatch.setitem(mcps_service._AGENT_MCP_PATHS, "claude", [cl_cfg])
    monkeypatch.setitem(mcps_service._AGENT_MCP_PATHS, "opencode", [oc_cfg])

    r1 = client.post("/api/mcps/spec2ship-memory-graph/install-agent", json={"agent": "Antigravity"})
    assert r1.status_code == 200
    ag_data = json.loads(ag_cfg.read_text(encoding="utf-8"))
    assert "existing" in ag_data["mcpServers"]
    ag_entry = ag_data["mcpServers"]["spec2ship-memory-graph"]
    assert ag_entry["serverUrl"] == "http://127.0.0.1:8000/api/mcp"
    assert ag_entry["headers"]["X-Orchestrator-Client"] == "mcp"
    assert ag_entry["headers"]["X-Orchestrator-Agent"] == "Antigravity"
    assert ag_entry["headers"]["Authorization"].startswith("Bearer ")

    r2 = client.post("/api/mcps/spec2ship-memory-graph/install-agent", json={"agent": "Claude Code"})
    assert r2.status_code == 200
    cl_entry = json.loads(cl_cfg.read_text(encoding="utf-8"))["mcpServers"]["spec2ship-memory-graph"]
    assert cl_entry["type"] == "http"
    assert cl_entry["url"] == "http://127.0.0.1:8000/api/mcp"
    assert cl_entry["headers"]["X-Orchestrator-Agent"] == "Claude Code"

    r3 = client.post("/api/mcps/spec2ship-memory-graph/install-agent", json={"agent": "OpenCode"})
    assert r3.status_code == 200
    oc_entry = json.loads(oc_cfg.read_text(encoding="utf-8"))["mcp"]["spec2ship-memory-graph"]
    assert oc_entry["type"] == "remote"
    assert oc_entry["url"] == "http://127.0.0.1:8000/api/mcp"
    assert oc_entry["enabled"] is True
    assert oc_entry["headers"]["X-Orchestrator-Agent"] == "OpenCode"

    # Desinstalar conserva el MCP previo
    r4 = client.delete("/api/mcps/spec2ship-memory-graph/install-agent/Antigravity")
    assert r4.status_code == 200 and r4.json()["removed"] is True
    ag_after = json.loads(ag_cfg.read_text(encoding="utf-8"))
    assert "existing" in ag_after["mcpServers"]
    assert "spec2ship-memory-graph" not in ag_after["mcpServers"]

    # Archivo JSON corrupto devuelve 400
    cl_cfg.write_text("{broken-json", encoding="utf-8")
    r_bad = client.post("/api/mcps/spec2ship-memory-graph/install-agent", json={"agent": "Claude Code"})
    assert r_bad.status_code == 400


def test_mandatory_rules_content_priority_and_read_memory_node(client, tmp_path):
    """CA-01..CA-04 (S2S-088): reglas obligatorias persisten contenido completo, nunca son desplazadas por contratos y se leen vía MCP."""
    from app.core import config as cfg

    rules_dir = cfg.ORCH_ROOT / "core-rules"
    rules_dir.mkdir(parents=True, exist_ok=True)
    commit_md = (
        "# Estándar Global de Commits\n\n"
        "Formato obligatorio:\n"
        "`<tipo>(<alcance>): [<TASK-CODE>] <resumen imperativo en minúsculas, máx. 72 caracteres>`\n"
    )
    plan_md = "# Estándar Global de Planificación\n\nToda tarea incluye las 5 secciones obligatorias.\n"
    (rules_dir / "01-task-planning-standard.md").write_text(plan_md, encoding="utf-8")
    (rules_dir / "02-commit-standard.md").write_text(commit_md, encoding="utf-8")
    (rules_dir / "other-role.md").write_text(
        "# Reglas para el proyecto ZetaMobile\nDirectrices exclusivas de **ZetaMobile**.\n",
        encoding="utf-8",
    )

    # Proyecto con 35 endpoints REST + otro proyecto llamado ZetaMobile
    busy_repo = tmp_path / "busy_api"
    busy_repo.mkdir()
    routes_code = ["from fastapi import FastAPI", "app = FastAPI()"]
    for i in range(35):
        routes_code.append(f"@app.get('/api/v1/resource-{i}')\ndef r_{i}(): return {{'i': {i}}}")
    (busy_repo / "main.py").write_text("\n".join(routes_code) + "\n", encoding="utf-8")

    zeta_repo = tmp_path / "zeta_mobile"
    zeta_repo.mkdir()
    (zeta_repo / "pubspec.yaml").write_text("name: zeta_mobile\n", encoding="utf-8")

    assert client.post("/api/projects", json={"id": "busy-api", "name": "BusyApi", "stack": "Python · FastAPI", "path": str(busy_repo)}).status_code == 201
    assert client.post("/api/projects", json={"id": "zeta-mobile", "name": "ZetaMobile", "stack": "Flutter", "path": str(zeta_repo)}).status_code == 201

    assert client.post("/api/graph/ingest", json={"project_id": "busy-api", "scan_repo": True}).status_code == 200
    # Sincronizar SOLO busy-api: no debe vincular other-role.md (de ZetaMobile)
    assert client.post("/api/graph/sync", json={"project_id": "busy-api"}).status_code == 200

    # CA-01: contenido completo y mandatory persistidos; aislamiento de other-role.md
    g = client.get("/api/graph").json()
    by_id = {n["id"]: n for n in g["nodes"]}
    cnode = by_id["rule:global:02-commit-standard"]
    assert cnode["meta"]["mandatory"] is True
    assert "máx. 72 caracteres" in cnode["meta"]["content"]
    gov_busy = {e["target"] for e in g["edges"] if e["type"] == "GOVERNED_BY" and e["source"] == "project:busy-api"}
    assert "rule:global:02-commit-standard" in gov_busy
    assert "rule:global:other-role" not in gov_busy

    # CA-02: get_project_context sin query sobre un proyecto con 35 endpoints SIEMPRE incluye las reglas obligatorias
    ctx = client.post(
        "/api/mcp",
        json={
            "jsonrpc": "2.0",
            "id": 20,
            "method": "tools/call",
            "params": {"name": "get_project_context", "arguments": {"project_id": "busy-api", "role": "backend_dev", "max_nodes": 16}},
        },
    ).json()["result"]["structuredContent"]
    mr_ids = {r["id"] for r in ctx["mandatory_rules"]}
    item_ids = {it["node"]["id"] for it in ctx["items"]}
    assert "rule:global:01-task-planning-standard" in mr_ids
    assert "rule:global:02-commit-standard" in mr_ids
    # S2S-088 (reapertura): las reglas obligatorias van solo en mandatory_rules, no duplicadas como nodos
    assert "rule:global:02-commit-standard" not in item_ids
    commit_mr = next(r for r in ctx["mandatory_rules"] if r["id"] == "rule:global:02-commit-standard")
    assert "máx. 72 caracteres" in commit_mr["excerpt"]
    # Con known_rules="*" el agente ya las tiene: llegan como referencia (id, título, ruta) sin extracto
    known = client.post(
        "/api/mcp",
        json={"jsonrpc": "2.0", "id": 22, "method": "tools/call",
              "params": {"name": "get_project_context",
                         "arguments": {"project_id": "busy-api", "role": "backend_dev", "max_nodes": 16, "known_rules": "*"}}},
    ).json()["result"]["structuredContent"]
    kc = next(r for r in known["mandatory_rules"] if r["id"] == "rule:global:02-commit-standard")
    assert "excerpt" not in kc and kc["path"].endswith("02-commit-standard.md")
    assert known["estimated_tokens"] < ctx["estimated_tokens"]

    # CA-03: read_memory_node vía MCP devuelve contenido completo Markdown
    rd = client.post(
        "/api/mcp",
        json={
            "jsonrpc": "2.0",
            "id": 21,
            "method": "tools/call",
            "params": {"name": "read_memory_node", "arguments": {"node_id": "rule:global:02-commit-standard"}},
        },
    ).json()["result"]
    assert rd["isError"] is False
    sc = rd["structuredContent"]
    assert sc["mandatory"] is True
    assert "máx. 72 caracteres" in sc["content"]
    assert "busy-api" in sc["connected_projects"]

    # CA-04: nodo inexistente devuelve isError=True por MCP y 404 traducido por REST
    rd_miss = client.post(
        "/api/mcp",
        json={
            "jsonrpc": "2.0",
            "id": 22,
            "method": "tools/call",
            "params": {"name": "read_memory_node", "arguments": {"node_id": "rule:global:no-existe"}},
        },
    ).json()["result"]
    assert rd_miss["isError"] is True
    rest_miss = client.get("/api/graph/node-content/rule:global:no-existe", headers={"X-Orchestrator-Lang": "en"})
    assert rest_miss.status_code == 404
    assert "not found in memory" in rest_miss.json()["detail"].lower()
