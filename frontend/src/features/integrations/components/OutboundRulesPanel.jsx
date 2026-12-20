import { useCallback, useEffect, useState } from "react";
import { api } from "@/core/api";
import { useT } from "@/core/i18n";
import { useToast } from "@/core/live";
import { Btn, Field, inputStyle } from "@/shared/components/Form";
import Icon from "@/shared/components/Icons";

const EVENTS = [
  ["task.updated", "Cambio de estado de tarea", "Task status updated"],
  ["plan.approved", "Plan aprobado", "Plan approved"],
  ["qa.blocked", "QA bloqueado", "QA blocked"],
  ["qa.reported", "Reporte QA", "QA reported"],
  ["handoff", "Relevo de agente", "Agent handoff"],
];

const PROVIDERS = [
  ["jira", "Jira"],
  ["linear", "Linear"],
  ["gitlab", "GitLab"],
  ["slack", "Slack"],
  ["basecamp", "Basecamp"],
];

/** S2S-101: reglas de salida por proyecto y registro de envíos/errores. */
export default function OutboundRulesPanel({ projects: propProjects } = {}) {
  const { L } = useT();
  const toast = useToast();
  const [fetchedProjects, setFetchedProjects] = useState([]);
  const projects = propProjects ?? fetchedProjects;
  const [projectId, setProjectId] = useState(propProjects?.[0]?.id || "");
  const [rules, setRules] = useState([]);
  const [deliveries, setDeliveries] = useState([]);
  const [event, setEvent] = useState("task.updated");
  const [provider, setProvider] = useState("jira");
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    if (propProjects) return undefined;
    let alive = true;
    api.get("/api/projects").then((res) => {
      if (!alive) return;
      const list = Array.isArray(res) ? res : res?.projects ?? [];
      setFetchedProjects(list);
      if (list[0]?.id) setProjectId((cur) => cur || list[0].id);
    }).catch(() => {});
    return () => {
      alive = false;
    };
  }, [propProjects]);

  const load = useCallback(async (pid) => {
    try {
      const qs = pid ? `?project_id=${encodeURIComponent(pid)}` : "";
      const [rRes, dRes] = await Promise.all([
        api.get(`/api/integrations/outbound/rules${qs}`),
        api.get(`/api/integrations/outbound/deliveries${qs ? `${qs}&limit=20` : "?limit=20"}`),
      ]);
      setRules(rRes?.rules ?? []);
      setDeliveries(dRes?.deliveries ?? []);
    } catch {
      /* ignore */
    }
  }, []);

  useEffect(() => {
    if (!projectId && projects[0]?.id) setProjectId(projects[0].id);
  }, [projects, projectId]);

  useEffect(() => {
    load(projectId);
  }, [load, projectId]);

  const addRule = async (e) => {
    e?.preventDefault();
    if (!projectId) return;
    setBusy(true);
    try {
      await api.post("/api/integrations/outbound/rules", {
        project_id: projectId,
        event,
        provider,
        enabled: true,
      });
      toast(L("Regla de salida añadida", "Outbound rule added"));
      await load(projectId);
    } catch (err) {
      toast(err.message || L("No se pudo guardar la regla", "Could not save rule"), "", true);
    } finally {
      setBusy(false);
    }
  };

  const toggleRule = async (r) => {
    try {
      await api.patch(`/api/integrations/outbound/rules/${r.id}`, { enabled: !r.enabled });
      await load(projectId);
    } catch (err) {
      toast(err.message, "", true);
    }
  };

  const removeRule = async (id) => {
    try {
      await api.del(`/api/integrations/outbound/rules/${id}`);
      await load(projectId);
    } catch (err) {
      toast(err.message, "", true);
    }
  };

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 14, marginTop: 14, padding: 14, borderRadius: 10, border: "1px solid var(--line)", background: "color-mix(in srgb, var(--elev) 50%, transparent)" }}>
      <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", gap: 8, flexWrap: "wrap" }}>
        <div>
          <div style={{ fontSize: 13.5, fontWeight: 600 }}>{L("Reglas de salida automáticas", "Automatic outbound rules")}</div>
          <div style={{ fontSize: 12, color: "var(--muted)" }}>
            {L("Publica cambios de fase en issues vinculadas o envía avisos a Slack sin bloquear el tablero.", "Sync phase changes to linked issues or send Slack alerts without blocking local updates.")}
          </div>
        </div>
        <select value={projectId} onChange={(e) => setProjectId(e.target.value)} style={{ ...inputStyle, width: "auto", minWidth: 160 }}>
          {projects.map((p) => <option key={p.id} value={p.id}>{p.name || p.id}</option>)}
        </select>
      </div>

      <form onSubmit={addRule} style={{ display: "flex", gap: 8, flexWrap: "wrap", alignItems: "flex-end" }}>
        <Field label={L("Evento", "Event")}>
          <select value={event} onChange={(e) => setEvent(e.target.value)} style={{ ...inputStyle, width: "auto" }}>
            {EVENTS.map(([id, es, en]) => <option key={id} value={id}>{L(es, en)}</option>)}
          </select>
        </Field>
        <Field label={L("Proveedor", "Provider")}>
          <select value={provider} onChange={(e) => setProvider(e.target.value)} style={{ ...inputStyle, width: "auto" }}>
            {PROVIDERS.map(([id, name]) => <option key={id} value={id}>{name}</option>)}
          </select>
        </Field>
        <Btn primary type="submit" loading={busy} disabled={!projectId}>{L("Añadir regla", "Add rule")}</Btn>
      </form>

      {rules.length > 0 && (
        <div style={{ display: "flex", flexDirection: "column", gap: 6 }}>
          {rules.map((r) => (
            <div key={r.id} style={{ display: "flex", alignItems: "center", gap: 10, padding: "8px 10px", borderRadius: 8, border: "1px solid var(--line)", background: "var(--bg)" }}>
              <span className="mono" style={{ fontSize: 12, fontWeight: 600 }}>{r.event}</span>
              <span style={{ color: "var(--muted)" }}>→</span>
              <span className="mono" style={{ fontSize: 12 }}>{r.provider}</span>
              <span style={{ marginLeft: "auto" }} />
              <Btn type="button" variant="ghost" onClick={() => toggleRule(r)} style={{ padding: "4px 8px", fontSize: 11.5 }}>
                {r.enabled ? L("Activa", "Active") : L("Pausada", "Paused")}
              </Btn>
              <button type="button" className="hv" onClick={() => removeRule(r.id)} aria-label={L("Eliminar regla", "Delete rule")} style={{ width: 26, height: 26, borderRadius: 6, display: "grid", placeItems: "center" }}>
                <Icon name="trash" size={13} />
              </button>
            </div>
          ))}
        </div>
      )}

      {deliveries.length > 0 && (
        <div style={{ display: "flex", flexDirection: "column", gap: 4 }}>
          <div style={{ fontSize: 11.5, fontWeight: 600, color: "var(--muted)" }}>{L("Últimos envíos y errores", "Recent deliveries & errors")}</div>
          {deliveries.slice(0, 8).map((d) => (
            <div key={d.id} className="mono" style={{ fontSize: 11.5, display: "flex", gap: 8, alignItems: "center", padding: "5px 8px", borderRadius: 6, background: "var(--bg)", border: "1px solid var(--line)" }}>
              <span style={{ color: d.status === "ok" ? "var(--ok)" : "var(--err)", fontWeight: 600 }}>{d.status === "ok" ? "✓" : "✕"}</span>
              <span>{d.provider}</span>
              <span style={{ color: "var(--muted)" }}>{d.event}</span>
              <span style={{ color: "var(--muted)", overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap", flex: 1 }}>{d.detail}</span>
              <span style={{ color: "var(--muted)" }}>×{d.attempts}</span>
            </div>
          ))}
        </div>
      )}
    </div>
  );
}
