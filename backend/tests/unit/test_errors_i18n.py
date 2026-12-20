"""Los mensajes de error de la API se traducen al inglés cuando el panel está en inglés."""
import ast
from pathlib import Path

from app.shared.errors_i18n import to_en

APP = Path(__file__).resolve().parents[2] / "app"
RAISERS = {"HTTPException", "ValueError", "PermissionError", "LookupError", "_deny", "EgressInvalid"}


def _messages():
    """Mensajes literales y f-strings (con «X» en lugar de cada valor) de todos los errores del backend."""
    for f in APP.rglob("*.py"):
        for node in ast.walk(ast.parse(f.read_text(encoding="utf-8"))):
            if not isinstance(node, ast.Call):
                continue
            name = getattr(node.func, "id", None) or getattr(node.func, "attr", None)
            if name not in RAISERS:
                continue
            args = node.args[1:] if name == "EgressInvalid" else node.args  # EgressInvalid(campo, mensaje)
            for a in list(args) + [k.value for k in node.keywords if k.arg == "detail"]:
                if isinstance(a, ast.Constant) and isinstance(a.value, str) and len(a.value) > 3:
                    yield f.name, a.value
                elif isinstance(a, ast.JoinedStr):
                    yield f.name, "".join(v.value if isinstance(v, ast.Constant) else "X" for v in a.values)


def test_every_error_message_has_an_english_translation():
    missing = sorted({f"{f}: {m}" for f, m in _messages() if to_en(m) == m})
    assert not missing, "Mensajes sin traducir en errors_i18n.py:\n" + "\n".join(missing)


def test_templates_keep_values():
    assert to_en("Tarea 42 no existe") == "Task 42 does not exist"
    assert to_en("La tarea 42 no existe") == "Task 42 does not exist"
    assert to_en("No existe el artefacto alpha/plan.md") == "Artifact alpha/plan.md does not exist"
    assert to_en("Un mensaje que no está en el catálogo") == "Un mensaje que no está en el catálogo"


def test_api_errors_follow_the_language(client):
    assert client.get("/api/tasks/999999").json()["detail"] == "Tarea 999999 no existe"
    en = client.get("/api/tasks/999999", headers={"X-Orchestrator-Lang": "en"}).json()["detail"]
    assert en == "Task 999999 does not exist"
    r = client.post("/api/tasks", json={}, headers={"X-Orchestrator-Lang": "en", "X-Orchestrator-Client": ""})
    assert r.status_code == 403 and r.json()["detail"] == "The X-Orchestrator-Client header is missing"


def test_egress_route_messages_are_translated():
    """S2S-126: cada motivo de fallo de una ruta de salida y el mensaje completo, con su ruta, en inglés."""
    from app.modules.integrations.egress import MESSAGES
    missing = [m for m in MESSAGES.values() if to_en(m) == m]
    assert not missing, missing
    msg = "Conexión «GitLab», salida por el proxy p.corp:8080 (por la red en0): el proxy rechaza el usuario o la contraseña"
    assert to_en(msg) == ("Connection “GitLab”, route proxy p.corp:8080 (through network en0): "
                          "the proxy rejected the username or password")
    assert to_en("Conexión «A», salida por la red utun4: esa red está desactivada · Remoto «b»: git fetch falló") == \
        "Connection “A”, route network utun4: that network is down · Remote “b”: git fetch failed"

    assert to_en("Conectado como ana") == "Connected as ana"
    assert to_en("La clave no tiene permiso suficiente") == "The token does not have enough permissions"
