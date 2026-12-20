import { useCallback, useEffect, useState } from "react";
import { api } from "@/core/api";
import { useT } from "@/core/i18n";
import { useToast } from "@/core/live";
import { Btn, inputStyle } from "@/shared/components/Form";

/** S2S-102: permisos de conectores por proyecto/agente y confirmación de escrituras externas desde agentes. */
export default function ConnectorAccessPanel() {
  const { L } = useT();
  const toast = useToast();
  const [projects, setProjects] = useState([]);
  const [agents, setAgents] = useState([]);

  const [projectId, setProjectId] = useState("");
  const [providers, setProviders] = useState(["jira", "linear", "gitlab", "bitbucket", "basecamp", "slack"]);
  const [perms, setPerms] = useState({});
  const [writes, setWrites] = useState([]);
  const [busyId, setBusyId] = useState("");

  useEffect(() => {
    let alive = true;
    Promise.all([
      api.get("/api/projects").catch(() => []),
      api.get("/api/agents/config").catch(() => ({ agents: [] })),
    ]).then(([projRes, agRes]) => {
      if (!alive) return;
      const pList = Array.isArray(projRes) ? projRes : projRes?.projects ?? [];
      const aList = (Array.isArray(agRes) ? agRes : agRes?.agents ?? [])
        .map((a) => (typeof a === "string" ? a : a?.name))
        .filter(Boolean);
      setProjects(pList);
      setAgents(aList);
      if (pList[0]?.id) setProjectId((cur) => cur || pList[0].id);
    });
    return () => {
      alive = false;
    };
  }, []);

  const load = useCallback(async (pid) => {
    try {
      const qs = pid ? `?project_id=${encodeURIComponent(pid)}` : "";
      const [pRes, wRes] = await Promise.all([
        api.get(`/api/mcps/connector-permissions${qs}`),
        api.get("/api/mcps/external-writes?status=pending"),
      ]);
      if (Array.isArray(pRes?.providers) && pRes.providers.length) setProviders(pRes.providers);
      setPerms((pRes?.permissions || {})[pid] || {});
      setWrites(wRes?.writes ?? []);
    } catch {
      /* ignore */
    }
  }, []);

  useEffect(() => {
    if (!projectId && projects[0]?.id) setProjectId(projects[0].id);
  }, [projects, projectId]);

  useEffect(() => {
    if (projectId) load(projectId);
  }, [load, projectId]);

  const toggleAgent = async (provider, agentName) => {
    if (!projectId) return;
    const current = perms[provider];
    const base = Array.isArray(current) ? current : agents;
    const next = base.includes(agentName) ? base.filter((a) => a !== agentName) : [...base, agentName];
    try {
      await api.put("/api/mcps/connector-permissions", {
        project_id: projectId,
        provider,
        agents: next,
      });
      await load(projectId);
    } catch (err) {
      toast(err.message || L("No se pudo actualizar el permiso", "Could not update permission"), "", true);
    }
  };

  const resolveWrite = async (id, approved) => {
    setBusyId(id);
    try {
      await api.post(`/api/mcps/external-writes/${id}/resolve`, { approved });
      toast(approved ? L("Escritura externa aprobada", "External write approved") : L("Escritura externa rechazada", "External write rejected"));
      await load(projectId);
    } catch (err) {
      toast(err.message || L("No se pudo resolver la solicitud", "Could not resolve request"), "", true);
    } finally {
      setBusyId("");
    }
  };

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 14, marginTop: 18 }}>
      {writes.length > 0 && (
        <div style={{ padding: 14, borderRadius: 10, border: "1px solid var(--warn, #D29922)", background: "color-mix(in srgb, var(--elev) 60%, transparent)", display: "flex", flexDirection: "column", gap: 10 }}>
          <div style={{ fontSize: 13.5, fontWeight: 600 }}>
            {L("Escrituras externas pendientes de confirmación", "Pending external write confirmations")} ({writes.length})
          </div>
          {writes.map((w) => (
            <div key={w.id} style={{ display: "flex", alignItems: "center", gap: 10, flexWrap: "wrap", padding: "8px 10px", borderRadius: 8, border: "1px solid var(--line)", background: "var(--bg)" }}>
              <span className="mono" style={{ fontSize: 12, fontWeight: 600 }}>{w.agent}</span>
              <span style={{ color: "var(--muted)" }}>→</span>
              <span className="mono" style={{ fontSize: 12 }}>{w.provider} · {w.action}</span>
              <span style={{ fontSize: 12, color: "var(--muted)", flex: 1, minWidth: 160 }}>
                {w.payload?.title || w.payload?.external_id || w.project_id}
              </span>
              <Btn primary type="button" loading={busyId === w.id} onClick={() => resolveWrite(w.id, true)} style={{ padding: "4px 10px", fontSize: 12 }}>
                {L("Aprobar", "Approve")}
              </Btn>
              <Btn type="button" variant="ghost" disabled={busyId === w.id} onClick={() => resolveWrite(w.id, false)} style={{ padding: "4px 10px", fontSize: 12 }}>
                {L("Rechazar", "Reject")}
              </Btn>
            </div>
          ))}
        </div>
      )}

      <div style={{ padding: 14, borderRadius: 10, border: "1px solid var(--line)", background: "color-mix(in srgb, var(--elev) 50%, transparent)", display: "flex", flexDirection: "column", gap: 12 }}>
        <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", gap: 8, flexWrap: "wrap" }}>
          <div>
            <div style={{ fontSize: 13.5, fontWeight: 600 }}>{L("Permisos de conectores por proyecto y agente", "Connector permissions by project and agent")}</div>
            <div style={{ fontSize: 12, color: "var(--muted)" }}>
              {L("Define qué agentes pueden consultar Jira, Linear, GitLab, Bitbucket, Basecamp o Slack vía MCP.", "Choose which agents can query Jira, Linear, GitLab, Bitbucket, Basecamp, or Slack via MCP.")}
            </div>
          </div>
          <select value={projectId} onChange={(e) => setProjectId(e.target.value)} style={{ ...inputStyle, width: "auto", minWidth: 160 }}>
            {projects.map((p) => <option key={p.id} value={p.id}>{p.name || p.id}</option>)}
          </select>
        </div>

        <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(220px, 1fr))", gap: 8 }}>
          {providers.map((prov) => {
            const allowed = Array.isArray(perms[prov]) ? perms[prov] : agents;
            return (
              <div key={prov} style={{ padding: "10px 12px", borderRadius: 8, border: "1px solid var(--line)", background: "var(--bg)", display: "flex", flexDirection: "column", gap: 6 }}>
                <div className="mono" style={{ fontSize: 12, fontWeight: 600, textTransform: "uppercase" }}>{prov}</div>
                <div style={{ display: "flex", flexWrap: "wrap", gap: 8 }}>
                  {agents.map((ag) => (
                    <label key={ag} style={{ display: "inline-flex", alignItems: "center", gap: 5, fontSize: 12, cursor: "pointer" }}>
                      <input type="checkbox" checked={allowed.includes(ag)} onChange={() => toggleAgent(prov, ag)} style={{ accentColor: "var(--acc)" }} />
                      {ag}
                    </label>
                  ))}
                </div>
              </div>
            );
          })}
        </div>
      </div>
    </div>
  );
}
