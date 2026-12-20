import { useMemo, useState } from "react";
import { api, baseUrl } from "@/core/api";
import { useAnalyzers } from "@/features/projects/utils/analyzers";
import { useToast } from "@/core/live";
import { useSettings } from "@/core/settings";
import { useT } from "@/core/i18n";
import { PROJECT_PALETTE, home } from "@/shared/utils/util";
import { Btn, Modal, inputStyle } from "@/shared/components/Form";
import Icon from "@/shared/components/Icons";
import PathBrowseButton from "@/shared/components/PathBrowseButton";
import { ProjectIcon, StackBadges } from "@/shared/components/Shared";
import { InsideLabel, ScanRootNotice, preselect } from "@/features/projects/components/ScanNotice";

/** Modal compacto desde Ajustes › General para escanear una carpeta y añadir proyectos con bootstrap automático. */
export default function AddProjectModal({ projects = [], onClose, onAdded }) {
  const { settings } = useSettings();
  const { L } = useT();
  const toast = useToast();
  const { list: analyzerList, labels: apiLabels } = useAnalyzers();
  const analyzerLabels = {
    ...apiLabels,
    manual: L("ninguno", "none"),
    multi: L("varios (subcarpetas)", "several (subfolders)"),
  };

  const [folder, setFolder] = useState(home(settings.workspace || "~/dev"));
  const [scanning, setScanning] = useState(false);
  const [scanned, setScanned] = useState(false);
  const [found, setFound] = useState([]);
  const [scanInfo, setScanInfo] = useState(null);
  const [sel, setSel] = useState({});
  const [analyzers, setAnalyzers] = useState({});
  const [methodologyKey, setMethodologyKey] = useState("spec_driven");
  const [submitting, setSubmitting] = useState(false);
  const [statusMsg, setStatusMsg] = useState("");
  const [error, setError] = useState("");

  const rows = useMemo(
    () =>
      found.map((f) => ({
        ...f,
        reg: projects.find((p) => p.path === f.path),
      })),
    [found, projects],
  );
  const chosen = rows.filter((r) => !r.reg && sel[r.path]);

  const scan = async (override) => {
    const target = typeof override === "string" ? override : folder.trim();
    if (!target || scanning) return;
    if (typeof override === "string") setFolder(override);
    setScanning(true);
    setError("");
    try {
      const r = await api.post("/api/onboarding/scan", { path: target });
      const items = r.found ?? [];
      setFound(items);
      setScanInfo(r);
      setSel(Object.fromEntries(items.map((f) => [f.path, preselect(f)])));
      setAnalyzers(Object.fromEntries(items.map((f) => [f.path, "auto"])));
      setScanned(true);
    } catch (e) {
      setError(e.message || L("No se pudo escanear la carpeta", "Could not scan folder"));
    } finally {
      setScanning(false);
    }
  };

  const addSelected = async () => {
    if (!chosen.length || submitting) return;
    setSubmitting(true);
    setError("");
    try {
      setStatusMsg(
        L(
          `Registrando ${chosen.length} proyecto${chosen.length === 1 ? "" : "s"}…`,
          `Registering ${chosen.length} project${chosen.length === 1 ? "" : "s"}…`,
        ),
      );
      const reg = await api.post("/api/onboarding/register", {
        workspace: folder.trim(),
        projects: chosen.map((c) => ({
          name: c.name,
          path: c.path,
          stack: c.stack,
          analyzer: analyzers[c.path] || "auto",
          methodology_key: methodologyKey,
        })),
      });
      const created = reg.created ?? [];
      for (const proj of created) {
        setStatusMsg(
          L(
            `Configurando ${proj.name}: mapa de código, red de casos de uso e instrucciones de agentes…`,
            `Configuring ${proj.name}: code map, use-case network, and agent instructions…`,
          ),
        );
        await api
          .post(`/api/projects/${encodeURIComponent(proj.id)}/bootstrap`, {
            install_agents: true,
          })
          .catch(() => {});
      }
      toast(
        L(
          `${created.length} proyecto${created.length === 1 ? "" : "s"} agregado${created.length === 1 ? "" : "s"}`,
          `${created.length} project${created.length === 1 ? "" : "s"} added`,
        ),
        L(
          "mapa de código e instrucciones de agentes configurados",
          "code map and agent instructions configured",
        ),
      );
      onAdded?.(created);
      onClose();
    } catch (e) {
      setError(e.message || L("No se pudo agregar el proyecto", "Could not add project"));
    } finally {
      setSubmitting(false);
      setStatusMsg("");
    }
  };

  return (
    <Modal
      title={L("Añadir proyecto", "Add project")}
      subtitle={L(
        "Escanea una carpeta, elige los proyectos y los dejaremos configurados automáticamente para tus agentes.",
        "Scan a folder, pick your projects, and we will configure them automatically for your agents.",
      )}
      onClose={submitting ? undefined : onClose}
      width={680}
      footer={
        <>
          {statusMsg && (
            <span
              className="mono trunc"
              style={{
                fontSize: 11.5,
                color: "var(--acc)",
                marginRight: "auto",
                maxWidth: 360,
              }}
              title={statusMsg}
            >
              {statusMsg}
            </span>
          )}
          <button
            type="button"
            className="hv"
            disabled={submitting}
            onClick={onClose}
            style={{
              padding: "7px 13px",
              borderRadius: 7,
              border: "1px solid var(--line)",
            }}
          >
            {L("Cancelar", "Cancel")}
          </button>
          <Btn
            type="button"
            primary
            loading={submitting}
            disabled={!chosen.length || submitting}
            onClick={addSelected}
            style={{ padding: "7px 15px" }}
          >
            <Icon name="plus" size={13} stroke={2.2} />
            {chosen.length
              ? L(
                  `Agregar ${chosen.length} proyecto${chosen.length === 1 ? "" : "s"}`,
                  `Add ${chosen.length} project${chosen.length === 1 ? "" : "s"}`,
                )
              : L("Agregar proyecto", "Add project")}
          </Btn>
        </>
      }
    >
      <div style={{ display: "flex", flexDirection: "column", gap: 14 }}>
        <div style={{ display: "flex", flexDirection: "column", gap: 6 }}>
          <label
            htmlFor="add-proj-folder"
            style={{ fontSize: 12, fontWeight: 500 }}
          >
            {L("Carpeta donde se aloja tu proyecto", "Folder containing your project")}
          </label>
          <div style={{ display: "flex", gap: 8 }}>
            <input
              id="add-proj-folder"
              className="mono"
              value={folder}
              onChange={(e) => setFolder(e.target.value)}
              onKeyDown={(e) => e.key === "Enter" && scan()}
              placeholder="~/dev"
              style={{ ...inputStyle, flex: 1, fontSize: 12.5 }}
            />
            <PathBrowseButton
              mode="dir"
              value={folder}
              onSelect={(selected) => setFolder(selected)}
              title={L("Selecciona la carpeta del proyecto", "Select project folder")}
            />
            <Btn
              type="button"
              loading={scanning}
              onClick={scan}
              style={{ padding: "7px 14px", flex: "none" }}
            >
              <Icon name="search" size={13} stroke={2} />
              {L("Escanear", "Scan")}
            </Btn>
          </div>
          <span style={{ fontSize: 11.5, color: "var(--muted)", lineHeight: 1.45 }}>
            {L(
              "Al agregar cada proyecto se generará su PROJECT_MAP.md, se sincronizará la red de casos de uso y se verificarán las instrucciones y hooks de tus agentes activos.",
              "Adding each project generates its PROJECT_MAP.md, syncs the use-case network, and ensures instructions and hooks are active for your agents.",
            )}
          </span>
        </div>

        <div style={{ display: "flex", flexDirection: "column", gap: 6 }}>
          <label
            htmlFor="add-proj-methodology"
            style={{ fontSize: 12, fontWeight: 500 }}
          >
            {L("Metodología de trabajo", "Workflow methodology")}
          </label>
          <select
            id="add-proj-methodology"
            value={methodologyKey}
            onChange={(e) => setMethodologyKey(e.target.value)}
            style={{ ...inputStyle, fontSize: 12.5 }}
          >
            <option value="spec_driven">Spec-Driven (Spec2Ship)</option>
            <option value="scrum">Scrum</option>
            <option value="kanban">{L("Kanban continuo", "Continuous Kanban")}</option>
            <option value="enterprise_hybrid">Enterprise Hybrid</option>
          </select>
        </div>

        {error && (
          <div
            role="alert"
            style={{
              padding: "8px 11px",
              borderRadius: 8,
              border: "1px solid rgba(240,82,82,.45)",
              background: "rgba(240,82,82,.08)",
              color: "#F05252",
              fontSize: 12,
            }}
          >
            {error}
          </div>
        )}

        {scanned && (
          <div style={{ display: "flex", flexDirection: "column", gap: 8 }}>
            <ScanRootNotice scan={scanInfo} onScanParent={scan} disabled={scanning || submitting} />
            <div
              className="mono"
              style={{ fontSize: 11, color: "var(--muted)" }}
            >
              {L(
                `${rows.length} carpeta${rows.length === 1 ? "" : "s"} encontrada${rows.length === 1 ? "" : "s"} · ${chosen.length} seleccionada${chosen.length === 1 ? "" : "s"}`,
                `${rows.length} folder${rows.length === 1 ? "" : "s"} found · ${chosen.length} selected`,
              )}
            </div>
            <div
              className="scroll-shadows"
              style={{
                display: "grid",
                gridTemplateColumns: "repeat(auto-fill, minmax(260px, 1fr))",
                gap: 9,
                maxHeight: 320,
                overflowY: "auto",
                paddingRight: 2,
              }}
            >
              {rows.map((r, idx) => {
                const on = r.reg ? true : !!sel[r.path];
                const det = r.detected_analyzer || "manual";
                const an = analyzers[r.path] || "auto";
                const iconProj = r.reg ?? {
                  id: r.project_id || r.name,
                  name: r.name,
                  color: PROJECT_PALETTE[idx % PROJECT_PALETTE.length],
                  has_icon: !!r.has_icon,
                };
                const iconUrl =
                  !r.reg && r.has_icon
                    ? `${baseUrl()}/api/onboarding/icon?path=${encodeURIComponent(r.path)}`
                    : null;
                return (
                  <div
                    key={r.path}
                    style={{
                      padding: 11,
                      borderRadius: 10,
                      border: `1px solid ${on ? "var(--acc)" : "var(--line)"}`,
                      background: "var(--bg)",
                      display: "flex",
                      flexDirection: "column",
                      gap: 7,
                      opacity: on ? 1 : 0.72,
                      minWidth: 0,
                    }}
                  >
                    <label
                      style={{
                        display: "flex",
                        alignItems: "center",
                        gap: 8,
                        cursor: r.reg ? "default" : "pointer",
                        minWidth: 0,
                      }}
                    >
                      <input
                        type="checkbox"
                        disabled={!!r.reg || submitting}
                        checked={on}
                        onChange={() =>
                          setSel((x) => ({ ...x, [r.path]: !x[r.path] }))
                        }
                        style={{
                          accentColor: "var(--acc)",
                          width: 15,
                          height: 15,
                          flex: "none",
                        }}
                      />
                      <ProjectIcon
                        project={iconProj}
                        iconUrl={iconUrl}
                        size={20}
                      />
                      <span
                        className="trunc"
                        style={{ fontWeight: 600, fontSize: 13, flex: 1 }}
                      >
                        {r.name}
                      </span>
                      <StackBadges
                        stack={r.stack}
                        size={14}
                        align="right"
                        fallback={null}
                      />
                    </label>
                    <InsideLabel inside={r.reg ? null : r.inside} />
                    {r.reg ? (
                      <span
                        className="mono"
                        style={{ fontSize: 11, color: "#2FB67C" }}
                      >
                        {L("✓ ya registrado", "✓ already registered")}
                      </span>
                    ) : (
                      <select
                        disabled={submitting}
                        aria-label={L(
                          `Analizador para ${r.name}`,
                          `Analyzer for ${r.name}`,
                        )}
                        value={an}
                        onChange={(e) =>
                          setAnalyzers((a) => ({
                            ...a,
                            [r.path]: e.target.value,
                          }))
                        }
                        style={{
                          ...inputStyle,
                          padding: "4px 8px",
                          fontSize: 11.5,
                        }}
                      >
                        <option value="auto">
                          {L(
                            `Automático (${analyzerLabels[det] ?? det})`,
                            `Automatic (${analyzerLabels[det] ?? det})`,
                          )}
                        </option>
                        {analyzerList.map((x) => (
                          <option key={x.id} value={x.id}>
                            {x.name}
                          </option>
                        ))}
                        <option value="manual">Manual</option>
                      </select>
                    )}
                  </div>
                );
              })}
              {!rows.length && (
                <div style={{ color: "var(--muted)", fontSize: 12.5, padding: 8 }}>
                  {L(
                    "No se encontraron subcarpetas de proyectos en esta ruta.",
                    "No project folders were found in this path.",
                  )}
                </div>
              )}
            </div>
          </div>
        )}
      </div>
    </Modal>
  );
}
