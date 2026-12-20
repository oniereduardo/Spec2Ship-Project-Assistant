import { useCallback, useEffect, useState } from "react";
import { api } from "@/core/api";
import { useT } from "@/core/i18n";
import { useToast } from "@/core/live";
import { useSettings } from "@/core/settings";
import { Btn, Field, inputStyle, Modal } from "@/shared/components/Form";
import Icon from "@/shared/components/Icons";
import PathBrowseButton from "@/shared/components/PathBrowseButton";
import { ProjectIcon, StackBadges, Switch } from "@/shared/components/Shared";
import { useConfirm } from "@/shared/components/Confirm";
import AddProjectModal from "./AddProjectModal";
import DeleteProjectModal from "./DeleteProjectModal";
import ProjectInfoModal from "./ProjectInfoModal";

const PROJECT_TYPES = [
  ["mobile_app", "App móvil", "Mobile app"],
  ["web_app", "App web", "Web app"],
  ["rest_api", "API REST", "REST API"],
  ["distributed_system", "Sistema distribuido", "Distributed system"],
  ["library", "Librería / SDK", "Library / SDK"],
  ["other", "Otro", "Other"],
];

const LAYER_KINDS = [
  ["backend", "Backend", "Backend"],
  ["frontend", "Frontend", "Frontend"],
  ["mobile", "Móvil", "Mobile"],
  ["database", "Base de datos", "Database"],
  ["infra", "Infraestructura", "Infrastructure"],
  ["cli_sdk", "CLI / SDK", "CLI / SDK"],
];

const METHODOLOGIES = [
  ["spec_driven", "Spec-Driven (Spec2Ship)"],
  ["scrum", "Scrum"],
  ["kanban", "Kanban"],
  ["enterprise_hybrid", "Enterprise Hybrid"],
  ["rup", "RUP"],
  ["waterfall", "Waterfall"],
];

const STATUS_STYLE = {
  ok: { bg: "rgba(47,182,124,.14)", fg: "#2FB67C", es: "OK", en: "OK" },
  outdated: { bg: "rgba(240,180,41,.16)", fg: "#F0B429", es: "Desactualizado", en: "Outdated" },
  missing: { bg: "rgba(240,82,82,.15)", fg: "#F05252", es: "Falta", en: "Missing" },
  manual: { bg: "rgba(148,163,184,.16)", fg: "var(--muted)", es: "Manual", en: "Manual" },
  error: { bg: "rgba(240,82,82,.18)", fg: "#F05252", es: "Error", en: "Error" },
};

function Card({ children }) {
  return (
    <div style={{ background: "var(--card)", border: "1px solid var(--line)", borderRadius: 12, overflow: "hidden" }}>
      {children}
    </div>
  );
}

function CardHead({ title, sub, right }) {
  return (
    <div style={{ display: "flex", alignItems: "center", gap: 12, padding: "14px 18px", borderBottom: "1px solid var(--line)", flexWrap: "wrap" }}>
      <div style={{ flex: 1, minWidth: 200 }}>
        <div style={{ fontSize: 13.5, fontWeight: 600 }}>{title}</div>
        {sub && <div style={{ fontSize: 12, color: "var(--muted)", marginTop: 2 }}>{sub}</div>}
      </div>
      {right}
    </div>
  );
}

function StatusPill({ status, L }) {
  const st = STATUS_STYLE[status] || STATUS_STYLE.missing;
  return (
    <span className="mono" style={{ fontSize: 10.5, fontWeight: 600, padding: "2px 7px", borderRadius: 999, background: st.bg, color: st.fg }}>
      {L(st.es, st.en)}
    </span>
  );
}

export default function ConfigureProjectsSection({ allProjects = [], reloadProjects }) {
  const { L } = useT();
  const toast = useToast();
  const confirm = useConfirm();
  const { settings: s, update } = useSettings();
  const hidden = new Set(s.hidden_projects ?? []);

  const [logicals, setLogicals] = useState([]);
  const [loadingLp, setLoadingLp] = useState(true);
  const [editingLp, setEditingLp] = useState(null); // null | { mode: 'new'|'edit', data }
  const [methPreview, setMethPreview] = useState(null); // { lp, toKey, files }
  const [savingLp, setSavingLp] = useState(false);

  const [inspectProject, setInspectProject] = useState(null);
  const [addProjectOpen, setAddProjectOpen] = useState(false);
  const [deleteProjectTarget, setDeleteProjectTarget] = useState(null);

  const [rootPath, setRootPath] = useState(s.workspace || "");
  const [scanning, setScanning] = useState(false);
  const [scanResults, setScanResults] = useState(null);

  const [autoStatus, setAutoStatus] = useState([]);
  const [loadingAuto, setLoadingAuto] = useState(true);
  const [applyingKey, setApplyingKey] = useState("");

  const loadLogicals = useCallback(async () => {
    setLoadingLp(true);
    try {
      const r = await api.get("/api/logical-projects");
      setLogicals(r?.items ?? []);
    } catch {
      setLogicals([]);
    } finally {
      setLoadingLp(false);
    }
  }, []);

  const loadAutoStatus = useCallback(async () => {
    setLoadingAuto(true);
    try {
      const r = await api.get("/api/agents/autoconfig/status");
      setAutoStatus(r?.agents ?? []);
    } catch {
      setAutoStatus([]);
    } finally {
      setLoadingAuto(false);
    }
  }, []);

  useEffect(() => {
    loadLogicals();
    loadAutoStatus();
  }, [loadLogicals, loadAutoStatus]);

  useEffect(() => {
    if (s.workspace && !rootPath) setRootPath(s.workspace);
  }, [s.workspace, rootPath]);

  const saveSetting = async (patch, msg) => {
    try {
      await update(patch);
      toast(msg || L("Ajuste guardado", "Setting saved"));
    } catch (e) {
      toast(L("No se pudo guardar", "Could not save"), e.message, true);
    }
  };

  const openNewLp = () => {
    setEditingLp({
      mode: "new",
      data: {
        name: "",
        project_type: "web_app",
        methodology_key: "spec_driven",
        domain_context: "",
        color: "#7C7CF0",
        layers: [{ kind: "backend", stack: "", analyzer: "auto" }],
      },
    });
  };

  const openEditLp = (lp) => {
    setEditingLp({
      mode: "edit",
      id: lp.id,
      originalMethodology: lp.methodology_key,
      data: {
        name: lp.name || "",
        project_type: lp.project_type || "other",
        methodology_key: lp.methodology_key || "spec_driven",
        domain_context: lp.domain_context || "",
        color: lp.color || "#7C7CF0",
        layers: Array.isArray(lp.layers) ? lp.layers.map((x) => ({ ...x })) : [],
      },
    });
  };

  const submitLp = async (e) => {
    e.preventDefault();
    if (!editingLp) return;
    const d = editingLp.data;
    if (!d.name.trim()) return;
    setSavingLp(true);
    try {
      if (editingLp.mode === "new") {
        await api.post("/api/logical-projects", d);
        toast(L("Proyecto lógico creado", "Logical project created"), d.name);
        setEditingLp(null);
        await loadLogicals();
      } else if (d.methodology_key !== editingLp.originalMethodology) {
        // Mostrar antes qué archivos rules/00-methodology.md cambian
        const prev = await api.get(
          `/api/logical-projects/${encodeURIComponent(editingLp.id)}/methodology-preview?methodology_key=${encodeURIComponent(d.methodology_key)}`,
        );
        setMethPreview({ id: editingLp.id, payload: d, preview: prev });
      } else {
        await api.patch(`/api/logical-projects/${encodeURIComponent(editingLp.id)}`, d);
        toast(L("Proyecto lógico actualizado", "Logical project updated"), d.name);
        setEditingLp(null);
        await loadLogicals();
      }
    } catch (err) {
      toast(L("Error al guardar proyecto lógico", "Failed to save logical project"), err.message, true);
    } finally {
      setSavingLp(false);
    }
  };

  const confirmMethodologyRegen = async (regenerateRules) => {
    if (!methPreview) return;
    setSavingLp(true);
    try {
      await api.patch(`/api/logical-projects/${encodeURIComponent(methPreview.id)}`, {
        ...methPreview.payload,
        regenerate_rules: regenerateRules,
      });
      toast(
        L("Metodología actualizada", "Methodology updated"),
        regenerateRules
          ? L("Reglas 00-methodology.md regeneradas", "00-methodology.md rules regenerated")
          : L("Sin sobreescribir reglas locales", "Local rules preserved"),
      );
      setMethPreview(null);
      setEditingLp(null);
      await loadLogicals();
      reloadProjects?.();
    } catch (err) {
      toast(L("No se pudo aplicar", "Could not apply"), err.message, true);
    } finally {
      setSavingLp(false);
    }
  };

  const removeLp = async (lp) => {
    const ok = await confirm({
      title: L(`Eliminar proyecto lógico «${lp.name}»`, `Delete logical project "${lp.name}"`),
      body: L(
        "Sus repositorios vinculados no se borran; simplemente quedarán sin proyecto lógico asignado.",
        "Its linked repositories will not be deleted; they will simply be unlinked.",
      ),
      confirmLabel: L("Eliminar", "Delete"),
      danger: true,
    });
    if (!ok) return;
    try {
      await api.del(`/api/logical-projects/${encodeURIComponent(lp.id)}`);
      toast(L("Proyecto lógico eliminado", "Logical project deleted"), lp.name);
      await loadLogicals();
      reloadProjects?.();
    } catch (err) {
      toast(L("No se pudo eliminar", "Could not delete"), err.message, true);
    }
  };

  const linkRepo = async (projectId, logicalProjectId, layerKind) => {
    try {
      await api.put(`/api/projects/${encodeURIComponent(projectId)}/link`, {
        logical_project_id: logicalProjectId || null,
        layer_kind: layerKind || "",
      });
      toast(L("Vinculación actualizada", "Repository link updated"), projectId);
      await loadLogicals();
      reloadProjects?.();
    } catch (err) {
      toast(L("Error al vincular repositorio", "Failed to link repository"), err.message, true);
    }
  };

  const runRootScan = async () => {
    if (!rootPath.trim()) return;
    setScanning(true);
    try {
      const sc = await api.post("/api/onboarding/scan", { path: rootPath.trim() });
      const found = sc?.found ?? [];
      let matches = {};
      if (found.length) {
        const mr = await api.post("/api/logical-projects/match", {
          repos: found.map((f) => ({
            path: f.path,
            name: f.name,
            detected_analyzer: f.detected_analyzer || "auto",
            stack: f.stack || "",
            layer_kind: f.layer_kind || "",
          })),
        });
        for (const m of mr?.matches ?? []) matches[m.repo_path] = m;
      }
      setScanResults({ root: sc.root, items: found.map((f) => ({ ...f, match: matches[f.path] || null })) });
      await update({ workspace: rootPath.trim() });
    } catch (err) {
      toast(L("No se pudo escanear la carpeta", "Could not scan folder"), err.message, true);
    } finally {
      setScanning(false);
    }
  };

  const reapplyPiece = async (agent, piece) => {
    const key = `${agent}:${piece}`;
    setApplyingKey(key);
    try {
      await api.post("/api/agents/autoconfig/apply", { agent, piece });
      toast(L("Pieza reaplicada", "Piece reapplied"), `${agent} · ${piece}`);
      await loadAutoStatus();
    } catch (err) {
      toast(L("No se pudo reaplicar", "Could not reapply"), err.message, true);
    } finally {
      setApplyingKey("");
    }
  };

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 18 }}>
      {/* 1. Proyectos lógicos */}
      <Card>
        <CardHead
          title={L("Proyectos lógicos", "Logical projects")}
          sub={L(
            "Agrupa repositorios del mismo producto con sus capas, metodología y contexto de dominio.",
            "Group repositories belonging to the same product with layers, methodology, and domain context.",
          )}
          right={
            <Btn primary type="button" onClick={openNewLp} style={{ padding: "6px 12px", fontSize: 12 }}>
              <Icon name="plus" size={12} stroke={2.2} />
              {L("Nuevo proyecto lógico", "New logical project")}
            </Btn>
          }
        />
        {loadingLp ? (
          <div style={{ padding: 18, color: "var(--muted)", fontSize: 12.5 }}>{L("Cargando…", "Loading…")}</div>
        ) : logicals.length === 0 ? (
          <div style={{ padding: 18, color: "var(--muted)", fontSize: 12.5 }}>
            {L("Aún no hay proyectos lógicos definidos.", "No logical projects defined yet.")}
          </div>
        ) : (
          logicals.map((lp, idx) => (
            <div
              key={lp.id}
              style={{
                display: "flex",
                alignItems: "center",
                gap: 12,
                padding: "12px 18px",
                borderBottom: idx === logicals.length - 1 ? 0 : "1px solid var(--line)",
                flexWrap: "wrap",
              }}
            >
              <span style={{ width: 10, height: 10, borderRadius: "50%", background: lp.color || "var(--acc)", flexShrink: 0 }} />
              <div style={{ flex: 1, minWidth: 180 }}>
                <div style={{ fontWeight: 600, fontSize: 13 }}>{lp.name}</div>
                <div style={{ fontSize: 11.5, color: "var(--muted)", display: "flex", gap: 8, flexWrap: "wrap", marginTop: 2 }}>
                  <span className="mono">{lp.project_type}</span>
                  <span>·</span>
                  <span className="mono">{lp.methodology_key}</span>
                  <span>·</span>
                  <span>{L(`${(lp.repos || []).length} repos`, `${(lp.repos || []).length} repos`)}</span>
                </div>
              </div>
              <div style={{ display: "flex", gap: 6, flexWrap: "wrap" }}>
                {(lp.layers || []).map((ly, li) => (
                  <span key={li} className="mono" style={{ fontSize: 10.5, padding: "2px 7px", borderRadius: 999, border: "1px solid var(--line)", color: "var(--muted)" }}>
                    {ly.kind}{ly.stack ? ` · ${ly.stack}` : ""}
                  </span>
                ))}
              </div>
              <Btn type="button" variant="ghost" onClick={() => openEditLp(lp)} style={{ padding: "5px 10px", fontSize: 11.5 }}>
                {L("Editar", "Edit")}
              </Btn>
              <button
                type="button"
                className="hv"
                onClick={() => removeLp(lp)}
                aria-label={L(`Eliminar ${lp.name}`, `Delete ${lp.name}`)}
                style={{ width: 28, height: 28, borderRadius: 6, border: "1px solid rgba(240,82,82,.35)", color: "#F05252", display: "grid", placeItems: "center" }}
              >
                <Icon name="trash" size={13} stroke={2} />
              </button>
            </div>
          ))
        )}
      </Card>

      {/* 2. Repositorios registrados y vinculación */}
      <Card>
        <CardHead
          title={L("Repositorios vinculados", "Linked repositories")}
          sub={L(
            "Asigna cada repositorio a un proyecto lógico y su capa, controla su visibilidad o añade nuevos repos.",
            "Assign each repository to a logical project and layer, toggle visibility, or add new repos.",
          )}
          right={
            <button
              type="button"
              className="hv"
              onClick={() => setAddProjectOpen(true)}
              style={{ display: "inline-flex", alignItems: "center", gap: 6, padding: "6px 11px", borderRadius: 7, border: "1px solid var(--line)", fontSize: 12 }}
            >
              <Icon name="plus" size={12} stroke={2.2} />
              {L("Añadir proyecto", "Add project")}
            </button>
          }
        />
        {allProjects.map((p, i) => {
          const visible = !hidden.has(p.id);
          return (
            <div
              key={p.id}
              style={{
                display: "flex",
                alignItems: "center",
                gap: 10,
                padding: "11px 18px",
                borderBottom: i === allProjects.length - 1 ? 0 : "1px solid var(--line)",
                flexWrap: "wrap",
              }}
            >
              <button
                type="button"
                className="hv"
                onClick={() => setInspectProject(p)}
                style={{ display: "flex", alignItems: "center", gap: 10, flex: "1 1 160px", minWidth: 150, padding: "4px 6px", margin: "-4px -6px", borderRadius: 8, textAlign: "left" }}
              >
                <ProjectIcon project={p} size={24} />
                <span style={{ fontWeight: 500 }} className="trunc">{p.name}</span>
              </button>
              <StackBadges stack={p.stack} size={16} align="right" />
              <select
                aria-label={L(`Proyecto lógico de ${p.name}`, `Logical project for ${p.name}`)}
                value={p.logical_project_id || ""}
                onChange={(e) => linkRepo(p.id, e.target.value, p.layer_kind || "")}
                style={{ ...inputStyle, width: 155, padding: "4px 8px", fontSize: 11.5 }}
              >
                <option value="">{L("Sin proyecto lógico", "No logical project")}</option>
                {logicals.map((lp) => (
                  <option key={lp.id} value={lp.id}>{lp.name}</option>
                ))}
              </select>
              <select
                aria-label={L(`Capa de ${p.name}`, `Layer for ${p.name}`)}
                value={p.layer_kind || ""}
                disabled={!p.logical_project_id}
                onChange={(e) => linkRepo(p.id, p.logical_project_id || "", e.target.value)}
                style={{ ...inputStyle, width: 118, padding: "4px 8px", fontSize: 11.5 }}
              >
                <option value="">{L("Capa…", "Layer…")}</option>
                {LAYER_KINDS.map(([k, es, en]) => (
                  <option key={k} value={k}>{L(es, en)}</option>
                ))}
              </select>
              <button
                type="button"
                className="hv"
                onClick={() => setInspectProject(p)}
                style={{ padding: "5px 9px", borderRadius: 6, border: "1px solid var(--line)", fontSize: 11.5, color: "var(--muted)" }}
              >
                {L("Detalles", "Details")}
              </button>
              <button
                type="button"
                className="hv"
                onClick={() => setDeleteProjectTarget(p)}
                aria-label={L(`Eliminar ${p.name}`, `Delete ${p.name}`)}
                style={{ display: "inline-flex", alignItems: "center", justifyContent: "center", width: 28, height: 28, borderRadius: 6, border: "1px solid rgba(240,82,82,.35)", color: "#F05252" }}
              >
                <Icon name="trash" size={13} stroke={2} />
              </button>
              <Switch
                on={visible}
                label={L(`Mostrar ${p.name} en el panel`, `Show ${p.name} in dashboard`)}
                onToggle={() => {
                  const next = visible ? [...hidden, p.id] : [...hidden].filter((x) => x !== p.id);
                  saveSetting(
                    { hidden_projects: next },
                    visible ? L(`${p.short || p.name} oculto`, `${p.short || p.name} hidden`) : L(`${p.short || p.name} visible`, `${p.short || p.name} visible`),
                  );
                }}
              />
            </div>
          );
        })}
        {!allProjects.length && (
          <div style={{ padding: 18, color: "var(--muted)", fontSize: 12.5 }}>
            {L("Aún no hay repositorios registrados.", "No repositories registered yet.")}
          </div>
        )}
      </Card>

      {/* 3. Carpeta raíz y reescaneo */}
      <Card>
        <CardHead
          title={L("Carpeta raíz del workspace", "Workspace root folder")}
          sub={L(
            "Cambia la carpeta raíz y reescanea para descubrir repositorios y sugerir su proyecto lógico.",
            "Change the root folder and rescan to discover repositories and suggest their logical project.",
          )}
        />
        <div style={{ padding: "14px 18px", display: "flex", flexDirection: "column", gap: 12 }}>
          <div style={{ display: "flex", gap: 8, alignItems: "center", flexWrap: "wrap" }}>
            <input
              value={rootPath}
              onChange={(e) => setRootPath(e.target.value)}
              placeholder="/Users/.../Proyectos"
              style={{ ...inputStyle, flex: "1 1 260px" }}
            />
            <PathBrowseButton mode="directory" initialPath={rootPath} onSelect={setRootPath} />
            <Btn primary type="button" onClick={runRootScan} loading={scanning} style={{ padding: "7px 14px", fontSize: 12 }}>
              {L("Escanear", "Scan")}
            </Btn>
          </div>
          {scanResults && (
            <div style={{ border: "1px solid var(--line)", borderRadius: 8, overflow: "hidden" }}>
              {(scanResults.items || []).length === 0 ? (
                <div style={{ padding: 12, fontSize: 12, color: "var(--muted)" }}>
                  {L("No se detectaron repositorios en esa carpeta.", "No repositories found in that folder.")}
                </div>
              ) : (
                scanResults.items.map((it, idx) => (
                  <div
                    key={it.path}
                    style={{
                      display: "flex",
                      alignItems: "center",
                      gap: 10,
                      padding: "8px 12px",
                      fontSize: 12,
                      borderBottom: idx === scanResults.items.length - 1 ? 0 : "1px solid var(--line)",
                      flexWrap: "wrap",
                    }}
                  >
                    <strong style={{ minWidth: 120 }}>{it.name}</strong>
                    <span className="mono" style={{ fontSize: 11, color: "var(--muted)" }}>{it.stack || it.detected_analyzer || "auto"}</span>
                    {it.layer_kind && <span className="mono" style={{ fontSize: 10.5, padding: "1px 6px", borderRadius: 999, border: "1px solid var(--line)" }}>{it.layer_kind}</span>}
                    <span style={{ marginLeft: "auto", fontSize: 11.5, color: it.registered ? "#2FB67C" : "var(--muted)" }}>
                      {it.registered
                        ? L("Registrado", "Registered")
                        : it.match?.logical_project_id
                          ? L(`Sugerido: ${it.match.logical_project_id}`, `Suggested: ${it.match.logical_project_id}`)
                          : L("Sin asignar", "Unassigned")}
                    </span>
                  </div>
                ))
              )}
            </div>
          )}
        </div>
      </Card>

      {/* 4. Estado de autoconfiguración por agente */}
      <Card>
        <CardHead
          title={L("Autoconfiguración de agentes", "Agent autoconfiguration")}
          sub={L(
            "Estado real de instrucciones Memory-First, hook de git y MCP del orquestador por agente.",
            "Live status of Memory-First instructions, git hook, and orchestrator MCP per agent.",
          )}
          right={
            <Btn type="button" variant="ghost" onClick={loadAutoStatus} loading={loadingAuto} style={{ padding: "5px 10px", fontSize: 11.5 }}>
              {L("Comprobar", "Refresh")}
            </Btn>
          }
        />
        {loadingAuto ? (
          <div style={{ padding: 18, color: "var(--muted)", fontSize: 12.5 }}>{L("Comprobando…", "Checking…")}</div>
        ) : (
          <div style={{ overflowX: "auto" }}>
            <table style={{ width: "100%", borderCollapse: "collapse", fontSize: 12 }}>
              <thead>
                <tr style={{ borderBottom: "1px solid var(--line)", color: "var(--muted)", textAlign: "left" }}>
                  <th style={{ padding: "9px 16px" }}>{L("Agente", "Agent")}</th>
                  <th style={{ padding: "9px 12px" }}>{L("Instrucciones", "Instructions")}</th>
                  <th style={{ padding: "9px 12px" }}>{L("Hook", "Hook")}</th>
                  <th style={{ padding: "9px 12px" }}>MCP</th>
                </tr>
              </thead>
              <tbody>
                {autoStatus.map((row) => (
                  <tr key={row.agent} style={{ borderBottom: "1px solid var(--line)" }}>
                    <td style={{ padding: "10px 16px", fontWeight: 600 }}>{row.agent}</td>
                    {["instructions", "hook", "mcp"].map((piece) => {
                      const info = row[piece] || { status: "missing", path: "", detail: "" };
                      const key = `${row.agent}:${piece}`;
                      return (
                        <td key={piece} style={{ padding: "10px 12px" }} title={info.path || info.detail || ""}>
                          <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
                            <StatusPill status={info.status} L={L} />
                            {info.status !== "manual" && (
                              <Btn
                                type="button"
                                variant="ghost"
                                loading={applyingKey === key}
                                onClick={() => reapplyPiece(row.agent, piece)}
                                style={{ padding: "2px 7px", fontSize: 11 }}
                              >
                                {L("Reaplicar", "Reapply")}
                              </Btn>
                            )}
                          </div>
                        </td>
                      );
                    })}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </Card>

      {/* Modal Crear / Editar proyecto lógico */}
      {editingLp && (
        <Modal
          title={editingLp.mode === "new" ? L("Nuevo proyecto lógico", "New logical project") : L("Editar proyecto lógico", "Edit logical project")}
          onClose={() => setEditingLp(null)}
          width={560}
        >
          <form onSubmit={submitLp} style={{ display: "flex", flexDirection: "column", gap: 12 }}>
            <Field label={L("Nombre", "Name")}>
              <input
                required
                value={editingLp.data.name}
                onChange={(e) => setEditingLp((cur) => ({ ...cur, data: { ...cur.data, name: e.target.value } }))}
                style={inputStyle}
                placeholder="NovaWallet"
              />
            </Field>
            <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: 10 }}>
              <Field label={L("Tipo de proyecto", "Project type")}>
                <select
                  value={editingLp.data.project_type}
                  onChange={(e) => setEditingLp((cur) => ({ ...cur, data: { ...cur.data, project_type: e.target.value } }))}
                  style={inputStyle}
                >
                  {PROJECT_TYPES.map(([k, es, en]) => <option key={k} value={k}>{L(es, en)}</option>)}
                </select>
              </Field>
              <Field label={L("Metodología", "Methodology")}>
                <select
                  value={editingLp.data.methodology_key}
                  onChange={(e) => setEditingLp((cur) => ({ ...cur, data: { ...cur.data, methodology_key: e.target.value } }))}
                  style={inputStyle}
                >
                  {METHODOLOGIES.map(([k, label]) => <option key={k} value={k}>{label}</option>)}
                </select>
              </Field>
            </div>
            <Field label={L("Contexto de dominio", "Domain context")}>
              <textarea
                rows={2}
                value={editingLp.data.domain_context}
                onChange={(e) => setEditingLp((cur) => ({ ...cur, data: { ...cur.data, domain_context: e.target.value } }))}
                style={{ ...inputStyle, resize: "vertical" }}
              />
            </Field>
            <div>
              <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", marginBottom: 6 }}>
                <span style={{ fontSize: 12, fontWeight: 600 }}>{L("Capas", "Layers")}</span>
                <Btn
                  type="button"
                  variant="ghost"
                  onClick={() => setEditingLp((cur) => ({
                    ...cur,
                    data: { ...cur.data, layers: [...cur.data.layers, { kind: "backend", stack: "", analyzer: "auto" }] },
                  }))}
                  style={{ padding: "3px 8px", fontSize: 11.5 }}
                >
                  + {L("Añadir capa", "Add layer")}
                </Btn>
              </div>
              <div style={{ display: "flex", flexDirection: "column", gap: 6 }}>
                {editingLp.data.layers.map((ly, idx) => (
                  <div key={idx} style={{ display: "grid", gridTemplateColumns: "120px 1fr 100px 30px", gap: 6 }}>
                    <select
                      value={ly.kind}
                      onChange={(e) => {
                        const next = editingLp.data.layers.map((x, i) => (i === idx ? { ...x, kind: e.target.value } : x));
                        setEditingLp((cur) => ({ ...cur, data: { ...cur.data, layers: next } }));
                      }}
                      style={{ ...inputStyle, fontSize: 11.5, padding: "5px 6px" }}
                    >
                      {LAYER_KINDS.map(([k, es, en]) => <option key={k} value={k}>{L(es, en)}</option>)}
                    </select>
                    <input
                      value={ly.stack}
                      placeholder={L("Stack (ej. FastAPI)", "Stack (e.g. FastAPI)")}
                      onChange={(e) => {
                        const next = editingLp.data.layers.map((x, i) => (i === idx ? { ...x, stack: e.target.value } : x));
                        setEditingLp((cur) => ({ ...cur, data: { ...cur.data, layers: next } }));
                      }}
                      style={{ ...inputStyle, fontSize: 11.5, padding: "5px 8px" }}
                    />
                    <input
                      value={ly.analyzer}
                      placeholder="auto"
                      onChange={(e) => {
                        const next = editingLp.data.layers.map((x, i) => (i === idx ? { ...x, analyzer: e.target.value } : x));
                        setEditingLp((cur) => ({ ...cur, data: { ...cur.data, layers: next } }));
                      }}
                      style={{ ...inputStyle, fontSize: 11.5, padding: "5px 8px" }}
                    />
                    <button
                      type="button"
                      className="hv"
                      onClick={() => {
                        const next = editingLp.data.layers.filter((_, i) => i !== idx);
                        setEditingLp((cur) => ({ ...cur, data: { ...cur.data, layers: next } }));
                      }}
                      style={{ borderRadius: 6, border: "1px solid var(--line)", color: "var(--muted)" }}
                    >
                      ×
                    </button>
                  </div>
                ))}
              </div>
            </div>
            <div style={{ display: "flex", justifyContent: "flex-end", gap: 8, marginTop: 6 }}>
              <Btn type="button" variant="ghost" onClick={() => setEditingLp(null)}>{L("Cancelar", "Cancel")}</Btn>
              <Btn primary type="submit" loading={savingLp}>{L("Guardar", "Save")}</Btn>
            </div>
          </form>
        </Modal>
      )}

      {/* Modal de vista previa de archivos al cambiar metodología */}
      {methPreview && (
        <Modal title={L("Regenerar reglas de metodología", "Regenerate methodology rules")} onClose={() => setMethPreview(null)} width={520}>
          <div style={{ display: "flex", flexDirection: "column", gap: 12, fontSize: 12.5 }}>
            <div>
              {L(
                `Cambiar a «${methPreview.preview.methodology_name}» afectará a los siguientes archivos:`,
                `Switching to "${methPreview.preview.methodology_name}" will affect these files:`,
              )}
            </div>
            {(methPreview.preview.files || []).length === 0 ? (
              <div style={{ color: "var(--muted)" }}>
                {L("No hay repositorios vinculados todavía.", "No linked repositories yet.")}
              </div>
            ) : (
              <ul style={{ margin: 0, paddingLeft: 18, display: "flex", flexDirection: "column", gap: 4 }}>
                {methPreview.preview.files.map((f) => (
                  <li key={f.project_id} className="mono" style={{ fontSize: 11 }}>
                    [{f.action === "create" ? L("crear", "create") : L("actualizar", "update")}] {f.path}
                  </li>
                ))}
              </ul>
            )}
            <div style={{ display: "flex", justifyContent: "flex-end", gap: 8, marginTop: 6 }}>
              <Btn type="button" variant="ghost" onClick={() => confirmMethodologyRegen(false)} loading={savingLp}>
                {L("Solo guardar", "Save only")}
              </Btn>
              <Btn primary type="button" onClick={() => confirmMethodologyRegen(true)} loading={savingLp}>
                {L("Guardar y regenerar", "Save & regenerate")}
              </Btn>
            </div>
          </div>
        </Modal>
      )}

      {inspectProject && <ProjectInfoModal project={inspectProject} onClose={() => setInspectProject(null)} />}
      {addProjectOpen && <AddProjectModal projects={allProjects} onClose={() => setAddProjectOpen(false)} />}
      {deleteProjectTarget && (
        <DeleteProjectModal
          project={deleteProjectTarget}
          onClose={() => setDeleteProjectTarget(null)}
          onDeleted={() => reloadProjects?.()}
        />
      )}
    </div>
  );
}
