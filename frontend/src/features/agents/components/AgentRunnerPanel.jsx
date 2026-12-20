import { useCallback, useEffect, useState } from "react";
import { api, eventsUrl } from "@/core/api";
import { useT } from "@/core/i18n";
import { useToast } from "@/core/live";
import { Btn, Select, inputStyle } from "@/shared/components/Form";
import { Switch } from "@/shared/components/Shared";

const ANSI_RE = /\x1b\[[0-9;]*[A-Za-z]/g;
const stripAnsi = (s = "") => String(s).replace(ANSI_RE, "");

const REVIEW_TONE = {
  WORKING: "var(--muted)",
  READY_FOR_REVIEW: "#4C8DFF",
  IN_REVIEW: "#7C7CF0",
  CHANGES_REQUESTED: "#D29922",
  APPROVED: "#2FB67C",
  ESCALATED: "#F05252",
};

const BARRIER_TONE = {
  PENDING: "var(--muted)",
  AWAITING_CONFIRMATION: "#D29922",
  RUNNING_TESTS: "#4C8DFF",
  COMMITTED: "#2FB67C",
  ESCALATED: "#F05252",
  STOPPED: "var(--muted)",
};

/** S2S-105 + #1177: ejecutor headless, cola FIFO de reservas, revisión cruzada y barrera de commit. */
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
  const [locks, setLocks] = useState([]);
  const [cycles, setCycles] = useState([]);
  const [barriers, setBarriers] = useState([]);
  const [busy, setBusy] = useState(false);
  const [barrierBusy, setBarrierBusy] = useState("");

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
      const [cRes, rRes, lRes, cyRes, bRes] = await Promise.all([
        api.get(`/api/agents/runner/config${qs}`),
        api.get(`/api/agents/runner/runs${qs}`),
        api.get(`/api/tasks/file-locks/queue${qs}`).catch(() => ({ locks: [] })),
        api.get(`/api/agents/review-cycles${qs}`).catch(() => ({ cycles: [] })),
        api.get(`/api/agents/commit-barriers${qs}`).catch(() => ({ barriers: [] })),
      ]);
      setPerms(cRes?.permissions || {});
      setDefaults(cRes?.defaults || {});
      setRuns(rRes?.runs || []);
      setLocks(lRes?.locks || []);
      setCycles(cyRes?.cycles || []);
      setBarriers(bRes?.barriers || []);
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
        if (msg.event === "runner.log") {
          setActiveRun((cur) =>
            cur && cur.id === msg.payload?.run_id
              ? { ...cur, output: [...(cur.output || []), stripAnsi(msg.payload.line)].slice(-400) }
              : cur,
          );
        } else if (msg.event === "agent_run.updated" && msg.payload) {
          setRuns((prev) => [msg.payload, ...prev.filter((r) => r.id !== msg.payload.id)].slice(0, 20));
          setActiveRun((cur) => (cur && cur.id === msg.payload.id ? { ...cur, ...msg.payload } : cur));
        } else if (
          msg.event === "runner.reservation" ||
          msg.event === "runner.review" ||
          msg.event === "runner.barrier" ||
          msg.event === "runner.done"
        ) {
          if (projectId) load(projectId);
        }
      } catch {
        /* ignore */
      }
    };
    return () => es.close();
  }, [projectId, load]);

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

  const confirmBarrier = async (barrierId) => {
    setBarrierBusy(`confirm:${barrierId}`);
    try {
      const res = await api.post(`/api/agents/commit-barriers/${barrierId}/confirm`, {});
      toast(
        res?.state === "COMMITTED"
          ? L("Commit ejecutado", "Commit completed")
          : L(`Barrera en estado ${res?.state || "actualizado"}`, `Barrier in state ${res?.state || "updated"}`),
        res?.commit_sha || res?.error || "",
        res?.state === "ESCALATED",
      );
      await load(projectId);
    } catch (err) {
      toast(L("No se pudo confirmar la barrera", "Could not confirm barrier"), err.message, true);
    } finally {
      setBarrierBusy("");
    }
  };

  const stopBarrier = async (barrierId) => {
    setBarrierBusy(`stop:${barrierId}`);
    try {
      await api.post(`/api/agents/commit-barriers/${barrierId}/stop`, {});
      toast(L("Lote detenido", "Batch stopped"));
      await load(projectId);
    } catch (err) {
      toast(L("No se pudo detener el lote", "Could not stop batch"), err.message, true);
    } finally {
      setBarrierBusy("");
    }
  };

  const projectOptions = projects.map((p) => ({ value: p.id, label: p.name || p.id }));
  const agentOptions = agents.map((ag) => ({ value: ag, label: ag }));

  return (
    <div style={{ marginTop: 18, padding: 14, borderRadius: 12, border: "1px solid var(--line)", background: "var(--card)", display: "flex", flexDirection: "column", gap: 14 }}>
      <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", gap: 8, flexWrap: "wrap" }}>
        <div>
          <div style={{ fontSize: 14, fontWeight: 600 }}>{L("Ejecutor de agentes sin interfaz", "Headless agent runner")}</div>
          <div style={{ fontSize: 12, color: "var(--muted)" }}>
            {L("Desactivado por defecto. Al activarlo para un agente y proyecto, cuando le escribas en el Chat se despertará automáticamente y responderá en vivo.", "Disabled by default. When enabled for an agent and project, messaging it in Chat automatically wakes it up and streams its reply live.")}
          </div>
        </div>
        <Select
          value={projectId}
          onChange={setProjectId}
          options={projectOptions}
          placeholder={L("Seleccionar proyecto", "Select project")}
          style={{ minWidth: 180 }}
        />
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
        <Select
          value={selectedAgent}
          onChange={setSelectedAgent}
          options={agentOptions}
          placeholder={L("Agente", "Agent")}
          style={{ minWidth: 150 }}
        />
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
                {L("Detener", "Stop")}
              </Btn>
            )}
          </div>
          <pre className="mono" style={{ margin: 0, padding: 10, maxHeight: 220, overflowY: "auto", fontSize: 11.5, whiteSpace: "pre-wrap" }}>
            {(activeRun.output || []).map(stripAnsi).join("\n") || L("Esperando salida…", "Waiting for output…")}
          </pre>
        </div>
      )}

      {/* #1177 CA-05: Reservas activas y cola FIFO */}
      {locks.length > 0 && (
        <div style={{ display: "flex", flexDirection: "column", gap: 6 }}>
          <div style={{ fontSize: 12, fontWeight: 600 }}>
            {L("Reservas de archivos y cola FIFO", "File locks and FIFO queue")} ({locks.length})
          </div>
          {locks.map((lk) => (
            <div
              key={`${lk.project_id}:${lk.path}`}
              style={{ display: "flex", alignItems: "center", gap: 8, flexWrap: "wrap", padding: "7px 10px", borderRadius: 8, border: "1px solid var(--line)", background: "var(--bg)", fontSize: 12 }}
            >
              <span className="mono" style={{ fontWeight: 600 }}>{lk.path}</span>
              <span style={{ color: "var(--muted)" }}>
                {L("en uso por", "held by")} <b style={{ color: "var(--fg)" }}>{lk.agent}</b> ({Math.ceil(lk.remaining_s)} s)
              </span>
              {lk.queue?.length > 0 && (
                <span className="mono" style={{ marginLeft: "auto", fontSize: 11, color: "#D29922" }}>
                  {L("En cola", "Queued")}: {lk.queue.map((q) => `#${q.position} ${q.agent}`).join(", ")}
                </span>
              )}
            </div>
          ))}
        </div>
      )}

      {/* #1177 CA-05: Ciclos de revisión cruzada */}
      {cycles.length > 0 && (
        <div style={{ display: "flex", flexDirection: "column", gap: 6 }}>
          <div style={{ fontSize: 12, fontWeight: 600 }}>
            {L("Revisión cruzada", "Cross-review")} ({cycles.length})
          </div>
          {cycles.slice(0, 6).map((c) => (
            <div
              key={c.id}
              style={{ display: "flex", alignItems: "center", gap: 8, flexWrap: "wrap", padding: "7px 10px", borderRadius: 8, border: "1px solid var(--line)", background: "var(--bg)", fontSize: 12 }}
            >
              <span className="mono" style={{ fontWeight: 600 }}>{c.author} / {c.reviewer}</span>
              <span style={{ padding: "1px 7px", borderRadius: 99, border: `1px solid ${REVIEW_TONE[c.state] || "var(--line)"}`, color: REVIEW_TONE[c.state] || "var(--fg)", fontSize: 11 }}>
                {c.state}
              </span>
              <span className="mono" style={{ fontSize: 11, color: "var(--muted)", marginLeft: "auto" }}>
                {L("Iteración", "Iteration")} {c.iterations}/{c.max_iterations}
              </span>
            </div>
          ))}
        </div>
      )}

      {/* #1177 CA-05: Barrera de commit compartida */}
      {barriers.length > 0 && (
        <div style={{ display: "flex", flexDirection: "column", gap: 6 }}>
          <div style={{ fontSize: 12, fontWeight: 600 }}>
            {L("Barrera de commit", "Commit barrier")} ({barriers.length})
          </div>
          {barriers.slice(0, 5).map((b) => (
            <div
              key={b.id}
              style={{ display: "flex", alignItems: "center", gap: 8, flexWrap: "wrap", padding: "8px 10px", borderRadius: 8, border: "1px solid var(--line)", background: "var(--bg)", fontSize: 12 }}
            >
              <div style={{ flex: 1, minWidth: 180 }}>
                <div style={{ display: "flex", alignItems: "center", gap: 6 }}>
                  <span style={{ padding: "1px 7px", borderRadius: 99, border: `1px solid ${BARRIER_TONE[b.state] || "var(--line)"}`, color: BARRIER_TONE[b.state] || "var(--fg)", fontSize: 11 }}>
                    {b.state}
                  </span>
                  <span className="trunc" style={{ fontWeight: 600 }}>{b.commit_message}</span>
                </div>
                {b.error && <div style={{ fontSize: 11.5, color: "#F05252", marginTop: 3 }}>{b.error}</div>}
                {b.commit_sha && <div className="mono" style={{ fontSize: 11, color: "#2FB67C", marginTop: 2 }}>commit {b.commit_sha}</div>}
              </div>
              {b.state === "AWAITING_CONFIRMATION" && (
                <Btn
                  primary
                  type="button"
                  loading={barrierBusy === `confirm:${b.id}`}
                  onClick={() => confirmBarrier(b.id)}
                  style={{ padding: "4px 10px", fontSize: 11.5 }}
                >
                  {L("Confirmar commit", "Confirm commit")}
                </Btn>
              )}
              {(b.state === "PENDING" || b.state === "AWAITING_CONFIRMATION" || b.state === "RUNNING_TESTS") && (
                <Btn
                  danger
                  type="button"
                  loading={barrierBusy === `stop:${b.id}`}
                  onClick={() => stopBarrier(b.id)}
                  style={{ padding: "4px 10px", fontSize: 11.5 }}
                >
                  {L("Detener lote", "Stop batch")}
                </Btn>
              )}
            </div>
          ))}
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
