import { useCallback, useEffect, useState } from "react";
import { api, eventsUrl } from "@/core/api";
import { useT } from "@/core/i18n";
import { useToast } from "@/core/live";
import { Btn, inputStyle } from "@/shared/components/Form";
import { Switch } from "@/shared/components/Shared";

/** S2S-105: ejecutor de agentes sin interfaz (permisos por proyecto/agente, salida en vivo y botón de parar). */
export default function AgentRunnerPanel() {
  const { L } = useT();
  const toast = useToast();
  const [projects, setProjects] = useState([]);
  const [agents, setAgents] = useState([]);

  const [projectId, setProjectId] = useState("");
  const [selectedAgent, setSelectedAgent] = useState("");
  const [prompt, setPrompt] = useState("");
  const [perms, setPerms] = useState({});
  const [defaults, setDefaults] = useState({});
  const [runs, setRuns] = useState([]);
  const [activeRun, setActiveRun] = useState(null);
  const [busy, setBusy] = useState(false);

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
      if (aList[0]) setSelectedAgent((cur) => cur || aList[0]);
    });
    return () => {
      alive = false;
    };
  }, []);

  const load = useCallback(async (pid) => {
    try {
      const qs = pid ? `?project_id=${encodeURIComponent(pid)}` : "";
      const [cRes, rRes] = await Promise.all([
        api.get(`/api/agents/runner/config${qs}`),
        api.get(`/api/agents/runner/runs${qs}`),
      ]);
      setPerms(cRes?.permissions || {});
      setDefaults(cRes?.defaults || {});
      setRuns(rRes?.runs || []);
    } catch {
      /* ignore */
    }
  }, []);

  useEffect(() => {
    if (!projectId && projects[0]?.id) setProjectId(projects[0].id);
  }, [projects, projectId]);

  useEffect(() => {
    if (!selectedAgent && agents[0]) setSelectedAgent(agents[0]);
  }, [agents, selectedAgent]);

  useEffect(() => {
    if (projectId) load(projectId);
  }, [load, projectId]);

  useEffect(() => {
    if (typeof EventSource === "undefined") return undefined;
    const es = new EventSource(eventsUrl());
    es.onmessage = (e) => {
      try {
        const msg = JSON.parse(e.data);
        if (msg.event === "agent_run.output") {
          setActiveRun((cur) =>
            cur && cur.id === msg.payload?.run_id
              ? { ...cur, output: [...(cur.output || []), msg.payload.line].slice(-400) }
              : cur,
          );
        } else if (msg.event === "agent_run.updated" && msg.payload) {
          setRuns((prev) => [msg.payload, ...prev.filter((r) => r.id !== msg.payload.id)].slice(0, 20));
          setActiveRun((cur) => (cur && cur.id === msg.payload.id ? { ...cur, ...msg.payload } : cur));
        }
      } catch {
        /* ignore */
      }
    };
    return () => es.close();
  }, []);

  const togglePerm = async (agentName) => {
    if (!projectId) return;
    const cur = Boolean(perms[agentName]?.enabled);
    try {
      await api.put("/api/agents/runner/config", {
        project_id: projectId,
        agent: agentName,
        enabled: !cur,
      });
      await load(projectId);
    } catch (err) {
      toast(err.message || L("No se pudo guardar", "Could not save"), "", true);
    }
  };

  const launch = async (e) => {
    e?.preventDefault();
    if (!projectId || !selectedAgent) return;
    setBusy(true);
    try {
      const res = await api.post("/api/agents/runner/runs", {
        project_id: projectId,
        agent: selectedAgent,
        prompt: prompt.trim(),
      });
      setActiveRun(res);
      setPrompt("");
      toast(L("Agente lanzado en segundo plano", "Agent launched in background"), selectedAgent);
      await load(projectId);
    } catch (err) {
      toast(err.message || L("No se pudo lanzar el agente", "Could not launch agent"), "", true);
    } finally {
      setBusy(false);
    }
  };

  const stop = async (runId) => {
    try {
      const res = await api.post(`/api/agents/runner/runs/${runId}/stop`, {});
      setActiveRun(res);
      toast(L("Ejecución detenida", "Run stopped"));
      await load(projectId);
    } catch (err) {
      toast(err.message || L("No se pudo detener", "Could not stop"), "", true);
    }
  };

  const inspectRun = async (runId) => {
    try {
      const res = await api.get(`/api/agents/runner/runs/${runId}`);
      setActiveRun(res);
    } catch {
      /* ignore */
    }
  };

  return (
    <div style={{ marginTop: 18, padding: 14, borderRadius: 12, border: "1px solid var(--line)", background: "var(--card)", display: "flex", flexDirection: "column", gap: 14 }}>
      <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", gap: 8, flexWrap: "wrap" }}>
        <div>
          <div style={{ fontSize: 14, fontWeight: 600 }}>{L("Ejecutor de agentes sin interfaz", "Headless agent runner")}</div>
          <div style={{ fontSize: 12, color: "var(--muted)" }}>
            {L("Desactivado por defecto. Actívalo por proyecto y agente para lanzar CLIs en segundo plano con límite de tiempo y salida en vivo.", "Disabled by default. Enable per project and agent to run headless CLIs with timeout and live output.")}
          </div>
        </div>
        <select value={projectId} onChange={(e) => setProjectId(e.target.value)} style={{ ...inputStyle, width: "auto", minWidth: 160 }}>
          {projects.map((p) => <option key={p.id} value={p.id}>{p.name || p.id}</option>)}
        </select>
      </div>

      <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(210px, 1fr))", gap: 8 }}>
        {agents.map((ag) => {
          const enabled = Boolean(perms[ag]?.enabled);
          const def = defaults[ag];
          return (
            <div key={ag} style={{ display: "flex", alignItems: "center", justifyContent: "space-between", gap: 8, padding: "8px 10px", borderRadius: 8, border: "1px solid var(--line)", background: "var(--bg)" }}>
              <div style={{ minWidth: 0 }}>
                <div style={{ fontSize: 12.5, fontWeight: 600 }}>{ag}</div>
                <div className="mono" style={{ fontSize: 10.5, color: "var(--muted)" }}>
                  {def ? `${def.binary} · ${def.available ? L("instalado", "installed") : L("no detectado", "not found")}` : L("comando personalizado", "custom command")}
                </div>
              </div>
              <Switch on={enabled} onToggle={() => togglePerm(ag)} label={ag} />
            </div>
          );
        })}
      </div>

      <form onSubmit={launch} style={{ display: "flex", gap: 8, flexWrap: "wrap", alignItems: "center" }}>
        <select value={selectedAgent} onChange={(e) => setSelectedAgent(e.target.value)} style={{ ...inputStyle, width: "auto", minWidth: 140 }}>
          {agents.map((ag) => <option key={ag} value={ag}>{ag}</option>)}
        </select>
        <input
          value={prompt}
          onChange={(e) => setPrompt(e.target.value)}
          placeholder={L("Instrucción para el agente (opcional)…", "Instruction for the agent (optional)…")}
          style={{ ...inputStyle, flex: 1, minWidth: 200 }}
        />
        <Btn primary type="submit" loading={busy} disabled={!projectId || !selectedAgent || !perms[selectedAgent]?.enabled}>
          {L("Lanzar agente", "Launch agent")}
        </Btn>
      </form>

      {activeRun && (
        <div style={{ borderRadius: 8, border: "1px solid var(--line)", background: "var(--bg)", overflow: "hidden" }}>
          <div style={{ display: "flex", alignItems: "center", gap: 8, padding: "8px 10px", borderBottom: "1px solid var(--line)", fontSize: 12 }}>
            <span className="mono" style={{ fontWeight: 600 }}>{activeRun.agent}</span>
            <span className="mono" style={{ color: "var(--muted)" }}>{activeRun.status}</span>
            <span style={{ marginLeft: "auto" }} />
            {activeRun.status === "running" && (
              <Btn danger type="button" onClick={() => stop(activeRun.id)} style={{ padding: "4px 10px", fontSize: 11.5 }}>
                {L("Parar", "Stop")}
              </Btn>
            )}
          </div>
          <pre className="mono" style={{ margin: 0, padding: 10, maxHeight: 220, overflowY: "auto", fontSize: 11.5, whiteSpace: "pre-wrap" }}>
            {(activeRun.output || []).join("\n") || L("Esperando salida…", "Waiting for output…")}
          </pre>
        </div>
      )}

      {runs.length > 0 && (
        <div style={{ display: "flex", flexDirection: "column", gap: 4 }}>
          <div style={{ fontSize: 11.5, fontWeight: 600, color: "var(--muted)" }}>{L("Ejecuciones recientes", "Recent runs")}</div>
          {runs.slice(0, 6).map((r) => (
            <button
              key={r.id}
              type="button"
              className="hv"
              onClick={() => inspectRun(r.id)}
              style={{ display: "flex", alignItems: "center", gap: 8, padding: "6px 8px", borderRadius: 6, border: "1px solid var(--line)", background: "var(--bg)", textAlign: "left", fontSize: 11.5 }}
            >
              <span className="mono" style={{ fontWeight: 600 }}>{r.agent}</span>
              <span className="mono" style={{ color: r.status === "completed" ? "var(--ok)" : r.status === "running" ? "var(--acc)" : "var(--muted)" }}>{r.status}</span>
              <span className="mono" style={{ color: "var(--muted)", marginLeft: "auto" }}>{r.command}</span>
            </button>
          ))}
        </div>
      )}
    </div>
  );
}
