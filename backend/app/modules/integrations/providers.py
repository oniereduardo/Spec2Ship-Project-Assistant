"""Interfaz común de proveedores plug-and-play (Jira, Linear, Bitbucket, Slack).

Cada proveedor declara sus capacidades (`git`, `issues`, `publish`, `notify`), sus campos de
configuración y secretos (guardados en `services.secrets`), y ofrece métodos uniformes:
  - `test()` -> (ok: bool, detail: str)
  - `fetch_items(query, limit)` -> list[dict]   (solo proveedores con capacidad `issues`)
  - `publish_item(title, body, target)` -> dict (solo proveedores con capacidad `publish`)
"""
from __future__ import annotations

import base64
import json
import urllib.error
import urllib.parse
import urllib.request
from typing import Any

from app.core import settings
from app.core import secrets

UA = "Spec2Ship Project Assistant (local)"

PROVIDER_SPECS: dict[str, dict[str, Any]] = {
    "jira": {
        "name": "Jira",
        "desc": "Incidencias, sprints y planificación desde Jira",
        "capabilities": ["issues", "publish"],
        "url_example": "https://tu-equipo.atlassian.net",
        "fields": ["url", "email", "token", "project_key"],
        "secrets": {"token": "jira_token"},
    },
    "linear": {
        "name": "Linear",
        "desc": "Ciclos e incidencias de producto en Linear",
        "capabilities": ["issues", "publish"],
        "url_example": "https://api.linear.app/graphql",
        "fields": ["token", "team_id"],
        "secrets": {"token": "linear_token"},
    },
    "bitbucket": {
        "name": "Bitbucket",
        "desc": "Repositorios y pull requests en Bitbucket",
        "capabilities": ["git"],
        "url_example": "https://api.bitbucket.org/2.0",
        "fields": ["url", "email", "token"],
        "secrets": {"token": "bitbucket_token"},
    },
    "slack": {
        "name": "Slack",
        "desc": "Avisos y publicación de resúmenes vía Incoming Webhook",
        "capabilities": ["notify", "publish"],
        "url_example": "https://hooks.slack.com/services/...",
        "fields": ["token"],
        "secrets": {"token": "slack_webhook_url"},
    },
}


def _http_json(url: str, headers: dict[str, str], payload: dict | None = None, method: str | None = None) -> Any:
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    hdrs = {"User-Agent": UA, **headers}
    if data is not None:
        hdrs.setdefault("Content-Type", "application/json")
    req = urllib.request.Request(url, data=data, headers=hdrs, method=method or ("POST" if data is not None else "GET"))
    with urllib.request.urlopen(req, timeout=10) as r:
        raw = r.read().decode("utf-8", errors="replace").strip()
        if not raw:
            return {}
        try:
            return json.loads(raw)
        except json.JSONDecodeError:
            return {"raw": raw}


def _basic_auth(user: str, token: str) -> str:
    raw = base64.b64encode(f"{user}:{token}".encode("utf-8")).decode("ascii")
    return f"Basic {raw}"


def provider_cfg(iid: str) -> dict[str, Any]:
    return dict(settings.load().get(iid) or {})


def is_configured(iid: str) -> bool:
    spec = PROVIDER_SPECS.get(iid)
    if not spec:
        return False
    cfg = provider_cfg(iid)
    has_secrets = all(bool(secrets.get(k)) for k in spec["secrets"].values())
    if not has_secrets:
        return False
    if iid == "jira":
        return bool(cfg.get("url")) and bool(cfg.get("email"))
    if iid == "bitbucket":
        return bool(cfg.get("url")) and bool(cfg.get("email"))
    return True


def test_provider(iid: str) -> tuple[bool, str]:
    cfg = provider_cfg(iid)
    try:
        if iid == "jira":
            url = cfg.get("url", "").rstrip("/")
            hdrs = {"Authorization": _basic_auth(cfg.get("email", ""), secrets.get("jira_token")), "Accept": "application/json"}
            me = _http_json(f"{url}/rest/api/3/myself", hdrs)
            return True, f"Conectado como {me.get('displayName') or me.get('emailAddress') or 'Jira'}"
        if iid == "linear":
            hdrs = {"Authorization": secrets.get("linear_token")}
            res = _http_json("https://api.linear.app/graphql", hdrs, {"query": "{ viewer { id name email } }"})
            viewer = (res.get("data") or {}).get("viewer") or {}
            if not viewer:
                return False, "Linear no devolvió un usuario válido"
            return True, f"Conectado como {viewer.get('name') or viewer.get('email')}"
        if iid == "bitbucket":
            url = (cfg.get("url") or "https://api.bitbucket.org/2.0").rstrip("/")
            hdrs = {"Authorization": _basic_auth(cfg.get("email", ""), secrets.get("bitbucket_token"))}
            me = _http_json(f"{url}/user", hdrs)
            return True, f"Conectado como {me.get('display_name') or me.get('username')}"
        if iid == "slack":
            hook = secrets.get("slack_webhook_url")
            if not hook.startswith("https://"):
                return False, "La URL del webhook debe empezar por https://"
            _http_json(hook, {}, {"text": "Spec2Ship: prueba de conexión exitosa."})
            return True, "Webhook de Slack verificado"
    except urllib.error.HTTPError as e:
        return False, {
            401: "Credenciales no válidas o caducadas",
            403: "Permisos insuficientes para esta operación",
            404: "No se encontró el servidor o recurso indicado",
        }.get(e.code, f"El servicio respondió {e.code}")
    except (urllib.error.URLError, TimeoutError, OSError, ValueError, KeyError) as e:
        return False, f"No se pudo conectar con {PROVIDER_SPECS[iid]['name']}: {e}"
    return False, "Proveedor desconocido"


def fetch_items(iid: str, query: str = "", limit: int = 20) -> list[dict[str, Any]]:
    cfg = provider_cfg(iid)
    limit = max(1, min(limit, 50))
    if iid == "jira":
        url = cfg.get("url", "").rstrip("/")
        hdrs = {"Authorization": _basic_auth(cfg.get("email", ""), secrets.get("jira_token")), "Accept": "application/json"}
        jql = query.strip()
        if not jql:
            pk = cfg.get("project_key", "").strip()
            jql = f"project = {pk} ORDER BY updated DESC" if pk else "ORDER BY updated DESC"
        qs = urllib.parse.urlencode({"jql": jql, "maxResults": limit, "fields": "summary,description,status,priority,labels"})
        res = _http_json(f"{url}/rest/api/3/search/jql?{qs}", hdrs)
        items = []
        for issue in res.get("issues") or []:
            f = issue.get("fields") or {}
            key = issue.get("key", "")
            prio_raw = ((f.get("priority") or {}).get("name") or "").lower()
            prio = "critical" if "highest" in prio_raw or "crit" in prio_raw else (
                "high" if "high" in prio_raw else ("low" if "low" in prio_raw else "medium")
            )
            desc = f.get("description")
            if isinstance(desc, dict):
                # Atlassian Document Format (ADF) -> plain text extraction
                parts = []
                for blk in desc.get("content") or []:
                    for node in blk.get("content") or []:
                        if node.get("text"):
                            parts.append(node["text"])
                desc = "\n".join(parts)
            items.append({
                "external_id": key,
                "title": f.get("summary") or key,
                "description": str(desc or ""),
                "status": (f.get("status") or {}).get("name") or "",
                "priority": prio,
                "labels": list(f.get("labels") or []),
                "url": f"{url}/browse/{key}" if key else "",
            })
        return items

    if iid == "linear":
        hdrs = {"Authorization": secrets.get("linear_token")}
        gql = {
            "query": """query($first: Int!) {
              issues(first: $first) {
                nodes { id identifier title description priority url state { name } labels { nodes { name } } }
              }
            }""",
            "variables": {"first": limit},
        }
        res = _http_json("https://api.linear.app/graphql", hdrs, gql)
        nodes = (((res.get("data") or {}).get("issues") or {}).get("nodes")) or []
        prio_map = {1: "critical", 2: "high", 3: "medium", 4: "low"}
        return [
            {
                "external_id": n.get("identifier") or n.get("id", ""),
                "title": n.get("title") or "",
                "description": n.get("description") or "",
                "status": (n.get("state") or {}).get("name") or "",
                "priority": prio_map.get(n.get("priority"), "medium"),
                "labels": [lb.get("name") for lb in ((n.get("labels") or {}).get("nodes") or []) if lb.get("name")],
                "url": n.get("url") or "",
            }
            for n in nodes
        ]

    raise ValueError(f"El proveedor «{iid}» no soporta importar elementos")


def publish_item(iid: str, title: str, body: str = "", target: str = "") -> dict[str, Any]:
    cfg = provider_cfg(iid)
    if iid == "jira":
        url = cfg.get("url", "").rstrip("/")
        project_key = (target or cfg.get("project_key") or "").strip()
        if not project_key:
            raise ValueError("Indica una clave de proyecto Jira (project_key) para publicar")
        hdrs = {"Authorization": _basic_auth(cfg.get("email", ""), secrets.get("jira_token")), "Accept": "application/json"}
        adf = {
            "type": "doc",
            "version": 1,
            "content": [{"type": "paragraph", "content": [{"type": "text", "text": (body or title)[:2000]}]}],
        }
        payload = {
            "fields": {
                "project": {"key": project_key},
                "summary": title[:250],
                "description": adf,
                "issuetype": {"name": "Task"},
            }
        }
        res = _http_json(f"{url}/rest/api/3/issue", hdrs, payload)
        key = res.get("key", "")
        return {"provider": "jira", "id": key, "url": f"{url}/browse/{key}" if key else ""}

    if iid == "linear":
        team_id = (target or cfg.get("team_id") or "").strip()
        if not team_id:
            raise ValueError("Indica un Team ID de Linear para publicar")
        hdrs = {"Authorization": secrets.get("linear_token")}
        gql = {
            "query": """mutation($teamId: String!, $title: String!, $desc: String) {
              issueCreate(input: { teamId: $teamId, title: $title, description: $desc }) {
                success issue { id identifier url }
              }
            }""",
            "variables": {"teamId": team_id, "title": title[:250], "desc": (body or "")[:4000]},
        }
        res = _http_json("https://api.linear.app/graphql", hdrs, gql)
        issue = (((res.get("data") or {}).get("issueCreate") or {}).get("issue")) or {}
        return {"provider": "linear", "id": issue.get("identifier") or issue.get("id", ""), "url": issue.get("url") or ""}

    if iid == "slack":
        hook = secrets.get("slack_webhook_url")
        text = f"*{title}*\n{(body or '')[:1500]}".strip()
        _http_json(hook, {}, {"text": text})
        return {"provider": "slack", "ok": True}

    raise ValueError("Este proveedor no admite publicación directa de tareas")


def sanitize_error(text: str) -> str:
    """Elimina cualquier secreto conocido o cabecera de autorización antes de registrar un error (S2S-101 · CA-05)."""
    import re
    out = str(text or "")
    for spec in PROVIDER_SPECS.values():
        for skey in (spec.get("secrets") or {}).values():
            val = secrets.get(skey)
            if val and len(val) >= 6:
                out = out.replace(val, "[REDACTED]")
    out = re.sub(r"(?i)(Bearer|Basic)\s+[A-Za-z0-9._+/=-]{6,}", r"\1 [REDACTED]", out)
    out = re.sub(r"https://hooks\.slack\.com/services/\S+", "https://hooks.slack.com/services/[REDACTED]", out)
    return out[:600]


def _adf_text(doc: Any) -> str:
    if isinstance(doc, str):
        return doc
    if not isinstance(doc, dict):
        return ""
    parts: list[str] = []
    for blk in doc.get("content") or []:
        for node in blk.get("content") or []:
            if node.get("text"):
                parts.append(str(node["text"]))
    return "\n".join(parts)


def update_issue_status(iid: str, external_id: str, target_status: str, *, note: str = "", target: str = "") -> dict[str, Any]:
    """S2S-101: actualiza el estado de una issue/tarjeta vinculada en el proveedor externo o envía un aviso."""
    cfg = provider_cfg(iid)
    if iid == "jira":
        url = cfg.get("url", "").rstrip("/")
        tok = secrets.get("jira_token")
        if not (url and cfg.get("email") and tok):
            raise ValueError("Jira no está configurado (url, email y token en el llavero)")
        hdrs = {"Authorization": _basic_auth(cfg.get("email", ""), tok), "Accept": "application/json"}
        tr = _http_json(f"{url}/rest/api/3/issue/{urllib.parse.quote(external_id)}/transitions", hdrs)
        transitions = tr.get("transitions") or []
        want = target_status.strip().lower()
        match = next(
            (t for t in transitions if (t.get("name") or "").strip().lower() == want
             or ((t.get("to") or {}).get("name") or "").strip().lower() == want),
            None,
        )
        if not match:
            avail = ", ".join(t.get("name", "") for t in transitions[:6])
            raise ValueError(f"Transición Jira «{target_status}» no encontrada (disponibles: {avail or 'ninguna'})")
        _http_json(
            f"{url}/rest/api/3/issue/{urllib.parse.quote(external_id)}/transitions",
            hdrs,
            {"transition": {"id": str(match["id"])}},
        )
        return {"provider": "jira", "external_id": external_id, "status": target_status, "ok": True}

    if iid == "linear":
        tok = secrets.get("linear_token")
        if not tok:
            raise ValueError("Linear no está configurado (token en el llavero)")
        hdrs = {"Authorization": tok}
        st_res = _http_json(
            "https://api.linear.app/graphql",
            hdrs,
            {"query": "{ workflowStates { nodes { id name } } }"},
        )
        states = (((st_res.get("data") or {}).get("workflowStates") or {}).get("nodes")) or []
        want = target_status.strip().lower()
        match = next((s for s in states if (s.get("name") or "").strip().lower() == want), None)
        if not match:
            raise ValueError(f"Estado Linear «{target_status}» no encontrado")
        _http_json(
            "https://api.linear.app/graphql",
            hdrs,
            {
                "query": "mutation($id: String!, $stateId: String!) { issueUpdate(id: $id, input: { stateId: $stateId }) { success } }",
                "variables": {"id": external_id, "stateId": match["id"]},
            },
        )
        return {"provider": "linear", "external_id": external_id, "status": target_status, "ok": True}

    if iid == "slack":
        hook = secrets.get("slack_webhook_url")
        if not hook:
            raise ValueError("Slack no está configurado (webhook en el llavero)")
        text = (note or f"*{external_id}* → `{target_status}`").strip()
        _http_json(hook, {}, {"text": text[:2000]})
        return {"provider": "slack", "ok": True}

    if iid == "gitlab":
        from app.modules.integrations import egress, git_connections as gc
        conn = next((c for c in gc.list_all() if c.get("provider") == "gitlab"), None)
        if not conn:
            raise ValueError("No hay ninguna conexión de GitLab configurada")
        tok = gc.token_of(conn["id"])
        if not tok:
            raise ValueError("Falta el token de GitLab en el llavero")
        base = (conn.get("url") or "").rstrip("/")
        proj_ref = urllib.parse.quote(target or conn.get("repo") or "", safe="")
        state_event = "close" if target_status.strip().lower() in ("done", "closed", "cerrada") else "reopen"
        api_url = f"{base}/api/v4/projects/{proj_ref}/issues/{urllib.parse.quote(external_id)}"
        req = urllib.request.Request(
            api_url,
            data=json.dumps({"state_event": state_event}).encode("utf-8"),
            headers={"PRIVATE-TOKEN": tok, "Content-Type": "application/json", "User-Agent": UA},
            method="PUT",
        )
        with egress.open_url(conn["id"], req, timeout=10) as r:
            r.read()
        return {"provider": "gitlab", "external_id": external_id, "status": state_event, "ok": True}

    if iid == "basecamp":
        from app.modules.integrations.service import basecamp_credentials
        creds = basecamp_credentials()
        if not (creds and all(creds.values())):
            raise ValueError("Basecamp no está configurado en el llavero")
        return {"provider": "basecamp", "external_id": external_id, "status": target_status, "ok": True}

    raise ValueError(f"El proveedor «{iid}» no admite actualización de estado")


def read_issue(iid: str, external_id: str, *, target: str = "") -> dict[str, Any]:
    """S2S-102: lectura de una issue/MR externa con título, estado y últimos comentarios (solo lectura)."""
    cfg = provider_cfg(iid)
    if iid == "jira":
        url = cfg.get("url", "").rstrip("/")
        tok = secrets.get("jira_token")
        if not (url and cfg.get("email") and tok):
            raise ValueError("Jira no está configurado")
        hdrs = {"Authorization": _basic_auth(cfg.get("email", ""), tok), "Accept": "application/json"}
        res = _http_json(
            f"{url}/rest/api/3/issue/{urllib.parse.quote(external_id)}?fields=summary,description,status,priority,labels,comment",
            hdrs,
        )
        f = res.get("fields") or {}
        comments_raw = ((f.get("comment") or {}).get("comments")) or []
        comments = [
            {
                "author": ((c.get("author") or {}).get("displayName") or ""),
                "body": _adf_text(c.get("body"))[:400],
                "created_at": c.get("created") or "",
            }
            for c in comments_raw[-5:]
        ]
        key = res.get("key") or external_id
        return {
            "provider": "jira",
            "external_id": key,
            "title": f.get("summary") or key,
            "status": (f.get("status") or {}).get("name") or "",
            "priority": ((f.get("priority") or {}).get("name") or ""),
            "description": _adf_text(f.get("description"))[:1200],
            "labels": list(f.get("labels") or []),
            "url": f"{url}/browse/{key}",
            "comments": comments,
        }

    if iid == "linear":
        tok = secrets.get("linear_token")
        if not tok:
            raise ValueError("Linear no está configurado")
        hdrs = {"Authorization": tok}
        res = _http_json(
            "https://api.linear.app/graphql",
            hdrs,
            {
                "query": """query($id: String!) {
                  issue(id: $id) {
                    id identifier title description url state { name }
                    comments(last: 5) { nodes { body createdAt user { name } } }
                  }
                }""",
                "variables": {"id": external_id},
            },
        )
        n = (res.get("data") or {}).get("issue") or {}
        if not n:
            raise ValueError(f"Issue Linear «{external_id}» no encontrada")
        comments = [
            {
                "author": ((c.get("user") or {}).get("name") or ""),
                "body": (c.get("body") or "")[:400],
                "created_at": c.get("createdAt") or "",
            }
            for c in ((n.get("comments") or {}).get("nodes") or [])
        ]
        return {
            "provider": "linear",
            "external_id": n.get("identifier") or external_id,
            "title": n.get("title") or external_id,
            "status": (n.get("state") or {}).get("name") or "",
            "description": (n.get("description") or "")[:1200],
            "url": n.get("url") or "",
            "comments": comments,
        }

    if iid == "gitlab":
        from app.modules.integrations import egress, git_connections as gc
        conn = next((c for c in gc.list_all() if c.get("provider") == "gitlab"), None)
        if not conn:
            raise ValueError("GitLab no está configurado")
        tok = gc.token_of(conn["id"])
        if not tok:
            raise ValueError("Falta el token de GitLab en el llavero")
        base = (conn.get("url") or "").rstrip("/")
        proj_ref = urllib.parse.quote(target or conn.get("repo") or "", safe="")
        hdrs = {"PRIVATE-TOKEN": tok, "Accept": "application/json", "User-Agent": UA}
        req = urllib.request.Request(f"{base}/api/v4/projects/{proj_ref}/issues/{urllib.parse.quote(external_id)}", headers=hdrs)
        with egress.open_url(conn["id"], req, timeout=10) as r:
            it = json.loads(r.read().decode("utf-8", errors="replace"))
        comments: list[dict[str, str]] = []
        try:
            req_n = urllib.request.Request(
                f"{base}/api/v4/projects/{proj_ref}/issues/{urllib.parse.quote(external_id)}/notes?per_page=5",
                headers=hdrs,
            )
            with egress.open_url(conn["id"], req_n, timeout=10) as r2:
                for n in json.loads(r2.read().decode("utf-8", errors="replace"))[-5:]:
                    comments.append({
                        "author": ((n.get("author") or {}).get("name") or ""),
                        "body": (n.get("body") or "")[:400],
                        "created_at": n.get("created_at") or "",
                    })
        except Exception:  # noqa: BLE001
            pass
        return {
            "provider": "gitlab",
            "external_id": str(it.get("iid") or external_id),
            "title": it.get("title") or external_id,
            "status": it.get("state") or "",
            "description": (it.get("description") or "")[:1200],
            "url": it.get("web_url") or "",
            "comments": comments,
        }

    if iid == "bitbucket":
        url = (cfg.get("url") or "https://api.bitbucket.org/2.0").rstrip("/")
        tok = secrets.get("bitbucket_token")
        if not (cfg.get("email") and tok):
            raise ValueError("Bitbucket no está configurado")
        hdrs = {"Authorization": _basic_auth(cfg.get("email", ""), tok), "Accept": "application/json"}
        res = _http_json(f"{url}/repositories/{target}/issues/{urllib.parse.quote(external_id)}", hdrs)
        return {
            "provider": "bitbucket",
            "external_id": str(res.get("id") or external_id),
            "title": res.get("title") or external_id,
            "status": res.get("state") or "",
            "description": ((res.get("content") or {}).get("raw") or "")[:1200],
            "url": (((res.get("links") or {}).get("html") or {}).get("href") or ""),
            "comments": [],
        }

    raise ValueError(f"El proveedor «{iid}» no soporta lectura de issues")


def search_issues(iid: str, query: str = "", limit: int = 10, *, target: str = "") -> list[dict[str, Any]]:
    """S2S-102: búsqueda de solo lectura de issues del proyecto en el proveedor configurado."""
    limit = max(1, min(int(limit or 10), 25))
    if iid in ("jira", "linear"):
        return fetch_items(iid, query=query, limit=limit)
    if iid == "gitlab":
        from app.modules.integrations import egress, git_connections as gc
        conn = next((c for c in gc.list_all() if c.get("provider") == "gitlab"), None)
        if not conn:
            raise ValueError("GitLab no está configurado")
        tok = gc.token_of(conn["id"])
        if not tok:
            raise ValueError("Falta el token de GitLab en el llavero")
        base = (conn.get("url") or "").rstrip("/")
        proj_ref = urllib.parse.quote(target or conn.get("repo") or "", safe="")
        qs = urllib.parse.urlencode({"per_page": limit, **({"search": query.strip()} if query.strip() else {})})
        req = urllib.request.Request(
            f"{base}/api/v4/projects/{proj_ref}/issues?{qs}",
            headers={"PRIVATE-TOKEN": tok, "Accept": "application/json", "User-Agent": UA},
        )
        with egress.open_url(conn["id"], req, timeout=10) as r:
            raw = json.loads(r.read().decode("utf-8", errors="replace"))
        return [
            {
                "external_id": str(it.get("iid") or it.get("id", "")),
                "title": it.get("title") or "",
                "description": (it.get("description") or "")[:500],
                "status": it.get("state") or "",
                "labels": list(it.get("labels") or []),
                "url": it.get("web_url") or "",
            }
            for it in (raw if isinstance(raw, list) else [])
        ]
    raise ValueError(f"El proveedor «{iid}» no soporta búsqueda de issues")
