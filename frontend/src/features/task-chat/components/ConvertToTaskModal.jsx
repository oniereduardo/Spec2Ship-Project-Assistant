import { useEffect, useMemo, useState } from "react";
import { api, qs } from "@/core/api";
import { useData, useToast } from "@/core/live";
import { useT } from "@/core/i18n";
import { STATUS } from "@/shared/utils/util";
import OverlayPortal from "@/shared/components/OverlayPortal";
import Icon from "@/shared/components/Icons";
import { Btn, Field, Select, inputStyle } from "@/shared/components/Form";

const PROPOSAL_RE = /^\[Propuesta de tarea:\s*(.+?)\]\s*$/i;

export function parseTaskProposal(rawBody = "") {
  const lines = String(rawBody || "").split("\n");
  if (!lines.length) return null;
  const m = lines[0].trim().match(PROPOSAL_RE);
  if (!m) return null;
  const parts = m[1].split("|").map((p) => p.trim()).filter(Boolean);
  const title = parts[0] || "";
  let priority = "medium";
  let complexity = "";
  let required_role = "";
  for (const part of parts.slice(1)) {
    const kv = part.match(/^([a-zA-Záéíóúñ_]+)\s*:\s*(.+)$/i);
    if (!kv) continue;
    const k = kv[1].toLowerCase();
    const v = kv[2].trim().toLowerCase();
    if (k === "prioridad" || k === "priority") priority = v;
    else if (k === "complejidad" || k === "complexity") complexity = v;
    else if (k === "rol" || k === "role") required_role = v;
  }
  const rest = lines.slice(1).join("\n").trim();
  return { title, priority, complexity, required_role, body: rest || title };
}

function defaultTitleFromBody(rawBody = "") {
  const clean = String(rawBody || "").trim();
  if (!clean) return "";
  const firstLine = clean.split("\n").map((l) => l.trim()).find(Boolean) || "";
  return firstLine.length > 100 ? `${firstLine.slice(0, 97)}…` : firstLine;
}

export default function ConvertToTaskModal({
  message,
  defaultProjectId = "",
  defaultAgent = "",
  onClose,
  onCreated,
}) {
  const { en, L } = useT();
  const toast = useToast();
  const { data: projectsData } = useData("/api/projects", ["project"]);
  const { data: agentsData } = useData("/api/agents", ["agent"]);

  const projects = useMemo(
    () => (Array.isArray(projectsData) ? projectsData : projectsData?.projects ?? []),
    [projectsData],
  );
  const agents = useMemo(
    () => (agentsData?.agents ?? []).filter((a) => a.configured !== false && a.enabled !== false),
    [agentsData],
  );

  const proposal = useMemo(() => parseTaskProposal(message?.body), [message?.body]);
  const initialProject = message?.project_id || defaultProjectId || projects[0]?.id || "";
  const initialAgent =
    (message?.recipient && message.recipient !== "Usuario" && message.recipient !== "*"
      ? message.recipient
      : "") ||
    (message?.sender && message.sender !== "Usuario" && message.sender !== "*"
      ? message.sender
      : "") ||
    (defaultAgent && defaultAgent !== "*" ? defaultAgent : "");

  const [mode, setMode] = useState("create"); // create | reopen | subtask
  const [targetTask, setTargetTask] = useState(null);
  const [projectId, setProjectId] = useState(initialProject);
  const [title, setTitle] = useState(() => proposal?.title || defaultTitleFromBody(message?.body));
  const [description, setDescription] = useState(() => proposal?.body || String(message?.body || "").trim());
  const [priority, setPriority] = useState(() => proposal?.priority || "medium");
  const [complexity, setComplexity] = useState(() => proposal?.complexity || "");
  const [agent, setAgent] = useState(initialAgent);
  const [similar, setSimilar] = useState([]);
  const [searching, setSearching] = useState(false);
  const [saving, setSaving] = useState(false);

  useEffect(() => {
    if (!projectId && projects.length > 0) setProjectId(projects[0].id);
  }, [projectId, projects]);

  useEffect(() => {
    const onKey = (e) => {
      if (e.key === "Escape") onClose();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onClose]);

  // CA-01: búsqueda en vivo de posibles duplicados (S2S-098)
  useEffect(() => {
    const q = (title || description).trim();
    if (q.length < 3) {
      setSimilar([]);
      return undefined;
    }
    let cancelled = false;
    const t = setTimeout(async () => {
      setSearching(true);
      try {
        const res = await api.get(
          `/api/tasks/similar${qs({ q, project_id: projectId || undefined, limit: 5 })}`,
        );
        if (!cancelled) setSimilar(res?.items ?? []);
      } catch {
        if (!cancelled) setSimilar([]);
      } finally {
        if (!cancelled) setSearching(false);
      }
    }, 240);
    return () => {
      cancelled = true;
      clearTimeout(t);
    };
  }, [title, description, projectId]);

  const submit = async () => {
    if (saving) return;
    if (mode === "create" && !projectId) {
      toast(L("Selecciona un proyecto", "Select a project"), "", true);
      return;
    }
    if ((mode === "create" || mode === "subtask") && !title.trim()) {
      toast(L("Escribe un título para la tarea", "Enter a title for the task"), "", true);
      return;
    }
    if ((mode === "reopen" || mode === "subtask") && !targetTask) {
      toast(L("Selecciona una tarea existente", "Select an existing task"), "", true);
      return;
    }
    setSaving(true);
    try {
      const res = await api.post(`/api/messages/${message.id}/convert-to-task`, {
        mode,
        project_id: projectId || undefined,
        title: title.trim(),
        description: description.trim(),
        priority,
        complexity,
        required_role: proposal?.required_role || "",
        agent,
        target_task_id: targetTask?.id ?? null,
        notify_agent: true,
      });
      const ref = res?.task?.code || `#${res?.task?.id}`;
      toast(
        mode === "reopen"
          ? L(`Tarea ${ref} actualizada`, `Task ${ref} updated`)
          : mode === "subtask"
            ? L(`Subtarea creada (${ref})`, `Subtask created (${ref})`)
            : L(`Tarea ${ref} creada`, `Task ${ref} created`),
        L("El mensaje quedó vinculado y el agente recibió la orientación.", "The message is now linked and the agent received the instruction."),
      );
      onCreated?.(res.task, res);
      onClose();
    } catch (e) {
      toast(L("No se pudo convertir el mensaje", "Could not convert message"), e.message, true);
    } finally {
      setSaving(false);
    }
  };

  const projectOptions = projects.map((p) => ({ value: p.id, label: p.name || p.id }));
  const priorityOptions = [
    { value: "low", label: L("Baja", "Low") },
    { value: "medium", label: L("Media", "Medium") },
    { value: "high", label: L("Alta", "High") },
    { value: "critical", label: L("Crítica", "Critical") },
  ];
  const complexityOptions = [
    { value: "", label: L("Sin clasificar", "Unclassified") },
    { value: "trivial", label: L("Trivial", "Trivial") },
    { value: "low", label: L("Baja", "Low") },
    { value: "medium", label: L("Media", "Medium") },
    { value: "high", label: L("Alta", "High") },
    { value: "critical", label: L("Crítica", "Critical") },
  ];
  const agentOptions = [
    { value: "", label: L("Asignación automática", "Auto-assign") },
    ...agents.map((a) => ({ value: a.name, label: a.name })),
  ];

  const ctaLabel =
    mode === "reopen"
      ? targetTask?.status === "done" || targetTask?.status === "blocked" || targetTask?.status === "testing"
        ? L("Reabrir tarea", "Reopen task")
        : L("Vincular a tarea", "Link to task")
      : mode === "subtask"
        ? L("Añadir subtarea", "Add subtask")
        : L("Crear tarea", "Create task");

  return (
    <OverlayPortal>
      <div
        className="panel-backdrop panel-backdrop--fixed"
        data-state="open"
        onClick={onClose}
        aria-hidden="true"
      />
      <div
        role="dialog"
        aria-modal="true"
        aria-label={L("Convertir mensaje en tarea", "Convert message to task")}
        style={{
          position: "fixed",
          inset: 0,
          zIndex: 120,
          display: "grid",
          placeItems: "center",
          padding: 16,
          pointerEvents: "none",
        }}
      >
        <div
          className="liquid-glass"
          style={{
            pointerEvents: "auto",
            width: "100%",
            maxWidth: 560,
            maxHeight: "calc(100vh - 48px)",
            overflowY: "auto",
            borderRadius: 14,
            border: "1px solid var(--line)",
            background: "var(--card)",
            boxShadow: "0 24px 60px rgba(0,0,0,.45)",
            display: "flex",
            flexDirection: "column",
          }}
        >
          <div
            style={{
              display: "flex",
              alignItems: "center",
              justifyContent: "space-between",
              gap: 12,
              padding: "16px 20px",
              borderBottom: "1px solid var(--line)",
            }}
          >
            <div>
              <h3 style={{ margin: 0, fontSize: 15.5, fontWeight: 600 }}>
                {proposal
                  ? L("Confirmar tarea propuesta", "Confirm proposed task")
                  : L("Convertir orientación en tarea", "Convert message to task")}
              </h3>
              <p style={{ margin: "3px 0 0", fontSize: 12, color: "var(--muted)" }}>
                {L(
                  "El mensaje quedará vinculado a la tarea y llegará al buzón del agente con su contexto.",
                  "The message will be linked to the task and delivered to the agent inbox with its context.",
                )}
              </p>
            </div>
            <button
              type="button"
              className="hv"
              onClick={onClose}
              aria-label={L("Cerrar", "Close")}
              style={{ width: 28, height: 28, borderRadius: 7, display: "grid", placeItems: "center" }}
            >
              <Icon name="close" size={14} stroke={2} />
            </button>
          </div>

          <div style={{ padding: "16px 20px", display: "flex", flexDirection: "column", gap: 14 }}>
            {targetTask && (
              <div
                style={{
                  display: "flex",
                  alignItems: "center",
                  gap: 10,
                  padding: "9px 12px",
                  borderRadius: 9,
                  border: "1px solid rgba(76,141,255,.45)",
                  background: "rgba(76,141,255,.09)",
                  fontSize: 12.5,
                }}
              >
                <div style={{ flex: 1, minWidth: 0 }}>
                  <div style={{ fontWeight: 600 }}>
                    {mode === "reopen"
                      ? L("Reabrir / vincular a tarea existente", "Reopen / link to existing task")
                      : L("Añadir como subtarea de", "Add as subtask of")}{" "}
                    <span className="mono">{targetTask.code || `#${targetTask.id}`}</span>
                  </div>
                  <div className="trunc" style={{ fontSize: 12, color: "var(--muted)" }}>
                    {targetTask.title}
                  </div>
                </div>
                <button
                  type="button"
                  className="hv"
                  onClick={() => {
                    setTargetTask(null);
                    setMode("create");
                  }}
                  style={{
                    padding: "4px 9px",
                    borderRadius: 6,
                    border: "1px solid var(--line)",
                    background: "var(--card)",
                    fontSize: 11.5,
                    flex: "none",
                  }}
                >
                  {L("Crear nueva", "Create new")}
                </button>
              </div>
            )}

            {mode === "create" && (
              <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: 12 }}>
                <Field label={L("Proyecto", "Project")}>
                  <Select
                    value={projectId}
                    onChange={setProjectId}
                    options={projectOptions}
                    placeholder={L("Elegir proyecto", "Choose project")}
                  />
                </Field>
                <Field label={L("Agente asignado", "Assigned agent")}>
                  <Select value={agent} onChange={setAgent} options={agentOptions} />
                </Field>
              </div>
            )}

            {mode !== "reopen" && (
              <Field label={mode === "subtask" ? L("Título de la subtarea", "Subtask title") : L("Título", "Title")}>
                <input
                  value={title}
                  onChange={(e) => setTitle(e.target.value)}
                  placeholder={L("Describe brevemente el objetivo", "Briefly describe the goal")}
                  autoFocus
                  style={inputStyle}
                />
              </Field>
            )}

            <Field label={L("Descripción", "Description")}>
              <textarea
                rows={4}
                value={description}
                onChange={(e) => setDescription(e.target.value)}
                placeholder={L("Detalle de la orientación", "Details of the instruction")}
                style={{ ...inputStyle, resize: "vertical" }}
              />
            </Field>

            {mode === "create" && (
              <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: 12 }}>
                <Field label={L("Prioridad", "Priority")}>
                  <Select value={priority} onChange={setPriority} options={priorityOptions} />
                </Field>
                <Field label={L("Complejidad", "Complexity")}>
                  <Select value={complexity} onChange={setComplexity} options={complexityOptions} />
                </Field>
              </div>
            )}

            {/* CA-01: posibles duplicados encontrados por S2S-098 */}
            {(similar.length > 0 || searching) && (
              <div
                style={{
                  border: "1px solid var(--line)",
                  borderRadius: 10,
                  padding: "10px 12px",
                  background: "var(--elev)",
                  display: "flex",
                  flexDirection: "column",
                  gap: 8,
                }}
              >
                <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", fontSize: 12 }}>
                  <span style={{ fontWeight: 600 }}>
                    {L("Posibles duplicados en el tablero", "Possible duplicates on the board")}
                  </span>
                  {searching && (
                    <span className="mono" style={{ fontSize: 11, color: "var(--muted)" }}>
                      {L("Buscando…", "Searching…")}
                    </span>
                  )}
                </div>
                <div style={{ display: "flex", flexDirection: "column", gap: 6 }}>
                  {similar.map((item) => {
                    const st = STATUS[item.status] || { label: item.status, en: item.status, c: "var(--muted)" };
                    const isClosed = item.status === "done" || item.status === "blocked" || item.status === "testing";
                    const selected = targetTask?.id === item.id;
                    return (
                      <div
                        key={item.id}
                        style={{
                          display: "flex",
                          alignItems: "center",
                          gap: 8,
                          padding: "7px 9px",
                          borderRadius: 8,
                          border: `1px solid ${selected ? "var(--acc)" : "var(--line)"}`,
                          background: "var(--card)",
                          fontSize: 12,
                        }}
                      >
                        <div style={{ flex: 1, minWidth: 0 }}>
                          <div style={{ display: "flex", alignItems: "center", gap: 6 }}>
                            <span className="mono" style={{ fontSize: 11, fontWeight: 600 }}>
                              {item.code || `#${item.id}`}
                            </span>
                            <span
                              style={{
                                fontSize: 10.5,
                                padding: "1px 6px",
                                borderRadius: 99,
                                border: `1px solid ${st.c}`,
                                color: st.c,
                              }}
                            >
                              {en ? st.en : st.label}
                            </span>
                          </div>
                          <div className="trunc" style={{ color: "var(--fg)", marginTop: 2 }} title={item.title}>
                            {item.title}
                          </div>
                        </div>
                        <button
                          type="button"
                          className="hv"
                          onClick={() => {
                            setTargetTask(item);
                            setMode("reopen");
                          }}
                          style={{
                            padding: "4px 8px",
                            borderRadius: 6,
                            border: "1px solid var(--line)",
                            fontSize: 11.5,
                            flex: "none",
                          }}
                        >
                          {isClosed ? L("Reabrir", "Reopen") : L("Vincular", "Link")}
                        </button>
                        <button
                          type="button"
                          className="hv"
                          onClick={() => {
                            setTargetTask(item);
                            setMode("subtask");
                          }}
                          style={{
                            padding: "4px 8px",
                            borderRadius: 6,
                            border: "1px solid var(--line)",
                            fontSize: 11.5,
                            flex: "none",
                          }}
                        >
                          {L("Subtarea", "Subtask")}
                        </button>
                      </div>
                    );
                  })}
                </div>
              </div>
            )}
          </div>

          <div
            style={{
              display: "flex",
              alignItems: "center",
              justifyContent: "flex-end",
              gap: 8,
              padding: "12px 20px",
              borderTop: "1px solid var(--line)",
            }}
          >
            <Btn type="button" onClick={onClose} disabled={saving}>
              {L("Cancelar", "Cancel")}
            </Btn>
            <Btn primary type="button" onClick={submit} loading={saving}>
              {ctaLabel}
            </Btn>
          </div>
        </div>
      </div>
    </OverlayPortal>
  );
}
