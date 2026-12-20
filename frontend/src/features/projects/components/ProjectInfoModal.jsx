import { useEffect, useMemo, useState } from "react";
import { api, baseUrl } from "@/core/api";
import { useToast } from "@/core/live";
import { useT } from "@/core/i18n";
import { PROJECT_PALETTE, tint } from "@/shared/utils/util";
import { Btn, Modal, Seg, inputStyle } from "@/shared/components/Form";
import Icon, { Spinner } from "@/shared/components/Icons";
import { ProjectIcon, StackBadges } from "@/shared/components/Shared";

const COLOR_SWATCHES = [
  ...PROJECT_PALETTE,
  "#4C8DFF",
  "#F05252",
  "#D29922",
  "#A855F7",
  "#14B8A6",
  "#F97316",
  "#EC4899",
  "#22C55E",
];

function normalizeHex(raw = "") {
  const s = String(raw).trim();
  if (!s) return null;
  const h = s.startsWith("#") ? s : `#${s}`;
  if (/^#[0-9a-fA-F]{6}$/.test(h)) return h.toUpperCase();
  if (/^#[0-9a-fA-F]{3}$/.test(h)) {
    return `#${h[1]}${h[1]}${h[2]}${h[2]}${h[3]}${h[3]}`.toUpperCase();
  }
  return null;
}

/** Modal con la información de un proyecto, editor de color y selector separado de foto de proyecto e isotipo de reporte. */
export default function ProjectInfoModal({ project, onClose, onUpdated }) {
  const { L } = useT();
  const toast = useToast();
  const [info, setInfo] = useState(project);
  const [images, setImages] = useState([]);
  const [loading, setLoading] = useState(true);
  const [target, setTarget] = useState("project"); // 'project' | 'report'
  const [selectedIconRel, setSelectedIconRel] = useState("");
  const [selectedReportRel, setSelectedReportRel] = useState("");
  const [colorInput, setColorInput] = useState((project?.color || "#7C7CF0").toUpperCase());
  const [phasePolicy, setPhasePolicy] = useState(project?.methodology_config?.phase_policy || "propose");
  const [paletteOpen, setPaletteOpen] = useState(false);
  const [query, setQuery] = useState("");
  const [saving, setSaving] = useState(false);

  useEffect(() => {
    let alive = true;
    setLoading(true);
    setTarget("project");
    setSelectedIconRel("");
    setSelectedReportRel("");
    setPaletteOpen(false);
    setQuery("");
    setInfo(project);
    setColorInput((project?.color || "#7C7CF0").toUpperCase());
    Promise.all([
      api.get(`/api/projects/${encodeURIComponent(project.id)}`).catch(() => project),
      api.get(`/api/projects/${encodeURIComponent(project.id)}/images`).catch(() => ({ images: [] })),
    ]).then(([projData, imgData]) => {
      if (!alive) return;
      if (projData) {
        setInfo(projData);
        setColorInput((projData.color || "#7C7CF0").toUpperCase());
        setPhasePolicy(projData.methodology_config?.phase_policy || "propose");
      }
      setImages(Array.isArray(imgData?.images) ? imgData.images : []);
      setLoading(false);
    });
    return () => {
      alive = false;
    };
  }, [project]);

  const filtered = useMemo(() => {
    const q = query.trim().toLowerCase();
    if (!q) return images;
    return images.filter((img) => img.name.toLowerCase().includes(q));
  }, [images, query]);

  const counts = info?.task_counts ?? {};
  const totalTasks = Object.values(counts).reduce((a, b) => a + Number(b || 0), 0);
  const doneTasks = Number(counts.done || 0);
  const activeTasks = Math.max(0, totalTasks - doneTasks);

  const normalizedColor = normalizeHex(colorInput);
  const currentColor = (info?.color || "#7C7CF0").toUpperCase();
  const previewColor = normalizedColor || currentColor;
  const colorChanged = Boolean(normalizedColor && normalizedColor !== currentColor);
  const colorInvalid = colorInput.trim() !== "" && !normalizedColor;
  const currentPolicy = info?.methodology_config?.phase_policy || "propose";
  const policyChanged = phasePolicy !== currentPolicy;
  const hasChanges = Boolean(selectedIconRel) || Boolean(selectedReportRel) || colorChanged || policyChanged;

  const activeRel = target === "report" ? selectedReportRel : selectedIconRel;
  const setActiveRel = (rel) => {
    if (target === "report") setSelectedReportRel(rel);
    else setSelectedIconRel(rel);
  };

  const imgUrl = (rel) =>
    rel
      ? `${baseUrl()}/api/projects/${encodeURIComponent(info.id)}/image?rel=${encodeURIComponent(rel)}`
      : null;

  const saveChanges = async () => {
    if (!hasChanges || colorInvalid) return;
    setSaving(true);
    try {
      let nextInfo = info;
      if (colorChanged || policyChanged) {
        const patchBody = {};
        if (colorChanged) patchBody.color = normalizedColor;
        if (policyChanged) patchBody.phase_policy = phasePolicy;
        const updated = await api.patch(`/api/projects/${encodeURIComponent(info.id)}`, patchBody);
        nextInfo = { ...nextInfo, ...updated, ...(colorChanged ? { color: normalizedColor } : {}) };
        if (colorChanged) setColorInput(normalizedColor);
      }
      if (selectedIconRel) {
        const r = await api.put(`/api/projects/${encodeURIComponent(info.id)}/icon`, {
          rel_path: selectedIconRel,
        });
        nextInfo = { ...nextInfo, ...r };
        setSelectedIconRel("");
      }
      if (selectedReportRel) {
        const r = await api.put(`/api/projects/${encodeURIComponent(info.id)}/report-icon`, {
          rel_path: selectedReportRel,
        });
        nextInfo = { ...nextInfo, ...r };
        setSelectedReportRel("");
      }
      setInfo(nextInfo);
      setPaletteOpen(false);
      toast(L("Proyecto actualizado", "Project updated"), info.name);
      onUpdated?.();
    } catch (e) {
      toast(L("No se pudieron guardar los cambios", "Could not save changes"), e.message, true);
    } finally {
      setSaving(false);
    }
  };

  const resetAsset = async (which) => {
    setSaving(true);
    try {
      const endpoint = which === "report" ? "report-icon" : "icon";
      const r = await api.del(`/api/projects/${encodeURIComponent(info.id)}/${endpoint}`);
      setInfo((cur) => ({ ...cur, ...r }));
      if (which === "report") setSelectedReportRel("");
      else setSelectedIconRel("");
      toast(
        which === "report"
          ? L("Isotipo de reporte restaurado", "Report isotype restored")
          : L("Imagen automática restaurada", "Automatic image restored"),
        info.name,
      );
      onUpdated?.();
    } catch (e) {
      toast(L("No se pudo restaurar la imagen", "Could not restore image"), e.message, true);
    } finally {
      setSaving(false);
    }
  };

  const infoItemStyle = {
    padding: "9px 11px",
    borderRadius: 8,
    border: "1px solid var(--line)",
    background: "var(--bg)",
    display: "flex",
    flexDirection: "column",
    gap: 3,
    minWidth: 0,
  };

  return (
    <Modal
      title={info?.name || project.name}
      kicker={L("Información del proyecto", "Project information")}
      width={680}
      onClose={onClose}
      footer={
        <>
          {target === "project" && info?.custom_icon && (
            <Btn onClick={() => resetAsset("project")} disabled={saving}>
              {L("Restaurar foto automática", "Restore automatic photo")}
            </Btn>
          )}
          {target === "report" && info?.custom_report_icon && (
            <Btn onClick={() => resetAsset("report")} disabled={saving}>
              {L("Usar foto del proyecto", "Use project photo")}
            </Btn>
          )}
          <span style={{ flex: 1 }} />
          <Btn onClick={onClose}>{L("Cerrar", "Close")}</Btn>
          <Btn primary onClick={saveChanges} disabled={!hasChanges || colorInvalid || saving}>
            {saving ? L("Guardando…", "Saving…") : L("Guardar cambios", "Save changes")}
          </Btn>
        </>
      }
    >
      {/* Cabecera del proyecto */}
      <div
        style={{
          display: "flex",
          alignItems: "center",
          gap: 14,
          padding: 14,
          borderRadius: 11,
          border: "1px solid var(--line)",
          background: "var(--bg)",
        }}
      >
        <ProjectIcon
          project={{ ...info, color: previewColor }}
          iconUrl={imgUrl(selectedIconRel)}
          size={52}
        />
        <div style={{ display: "flex", flexDirection: "column", gap: 4, flex: 1, minWidth: 0 }}>
          <div style={{ display: "flex", alignItems: "center", gap: 8, flexWrap: "wrap" }}>
            <span style={{ fontWeight: 600, fontSize: 15 }}>{info?.name}</span>
            <span
              className="mono"
              style={{
                fontSize: 10.5,
                padding: "2px 7px",
                borderRadius: 99,
                background: tint(previewColor, 0.16),
                color: previewColor,
              }}
            >
              {info?.id}
            </span>
          </div>
          {info?.description && (
            <span style={{ fontSize: 12.5, color: "var(--muted)", lineHeight: 1.45 }}>
              {info.description}
            </span>
          )}
          <StackBadges stack={info?.stack} size={16} />
        </div>
      </div>

      {/* Metadatos del proyecto */}
      <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(170px, 1fr))", gap: 8 }}>
        <div style={infoItemStyle}>
          <span style={{ fontSize: 11, color: "var(--muted)" }}>{L("Analizador", "Analyzer")}</span>
          <span className="mono" style={{ fontSize: 12.5, fontWeight: 500 }}>
            {info?.detected_analyzer || info?.analyzer || "auto"}
          </span>
        </div>
        <div style={infoItemStyle}>
          <span style={{ fontSize: 11, color: "var(--muted)" }}>{L("Tareas", "Tasks")}</span>
          <span style={{ fontSize: 12.5, fontWeight: 500 }}>
            {totalTasks}{" "}
            <span style={{ color: "var(--muted)", fontWeight: 400 }}>
              ({activeTasks} {L("activas", "active")} · {doneTasks} {L("completadas", "done")})
            </span>
          </span>
        </div>
        <div style={infoItemStyle}>
          <span style={{ fontSize: 11, color: "var(--muted)" }}>{L("Avance por evidencia", "Phase evidence policy")}</span>
          <select
            value={phasePolicy}
            onChange={(e) => setPhasePolicy(e.target.value)}
            aria-label={L("Política de avance por evidencia", "Phase evidence policy")}
            style={{
              width: "100%",
              padding: "4px 7px",
              borderRadius: 6,
              border: "1px solid var(--line)",
              background: "var(--elev)",
              color: "var(--fg)",
              fontSize: 12,
              outline: "none",
            }}
          >
            <option value="manual">{L("Manual (sin cambios automáticos)", "Manual (no automatic changes)")}</option>
            <option value="propose">{L("Proponer cierre tras QA", "Propose close after QA")}</option>
            <option value="auto">{L("Automático (cierra tras QA)", "Automatic (close after QA)")}</option>
          </select>
        </div>
        <div style={infoItemStyle}>
          <span style={{ fontSize: 11, color: "var(--muted)" }}>{L("Color", "Color")}</span>
          <div style={{ display: "flex", alignItems: "center", gap: 7, minWidth: 0 }}>
            <button
              type="button"
              onClick={() => setPaletteOpen((o) => !o)}
              aria-label={L("Abrir paleta de colores", "Open color palette")}
              title={L("Elegir color de la paleta", "Pick color from palette")}
              style={{
                width: 22,
                height: 22,
                borderRadius: "50%",
                background: previewColor,
                border: `2px solid ${paletteOpen ? "var(--fg)" : "var(--line)"}`,
                boxShadow: paletteOpen ? `0 0 0 2px ${tint(previewColor, 0.35)}` : "none",
                cursor: "pointer",
                flex: "none",
              }}
            />
            <input
              className="mono"
              value={colorInput}
              onChange={(e) => setColorInput(e.target.value)}
              onBlur={() => {
                const norm = normalizeHex(colorInput);
                if (norm) setColorInput(norm);
              }}
              placeholder="#7C7CF0"
              aria-label={L("Código hexadecimal del color", "Hex color code")}
              style={{
                width: "100%",
                minWidth: 0,
                padding: "3px 7px",
                borderRadius: 6,
                border: `1px solid ${colorInvalid ? "#F05252" : "var(--line)"}`,
                background: "var(--elev)",
                color: "var(--fg)",
                fontSize: 12,
                outline: "none",
              }}
            />
          </div>
          {colorInvalid && (
            <span style={{ fontSize: 10.5, color: "#F05252" }}>
              {L("Usa formato #RRGGBB", "Use #RRGGBB format")}
            </span>
          )}
        </div>
      </div>

      {paletteOpen && (
        <div
          style={{
            padding: "10px 12px",
            borderRadius: 10,
            border: "1px solid var(--line)",
            background: "var(--bg)",
            display: "flex",
            flexDirection: "column",
            gap: 8,
          }}
        >
          <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", gap: 8 }}>
            <span style={{ fontSize: 11.5, color: "var(--muted)", fontWeight: 500 }}>
              {L("Paleta de colores", "Color palette")}
            </span>
            <label
              style={{
                display: "inline-flex",
                alignItems: "center",
                gap: 6,
                fontSize: 11.5,
                color: "var(--muted)",
                cursor: "pointer",
              }}
            >
              <span>{L("Personalizado", "Custom")}</span>
              <input
                type="color"
                value={previewColor}
                onChange={(e) => setColorInput(e.target.value.toUpperCase())}
                aria-label={L("Selector de color personalizado", "Custom color picker")}
                style={{
                  width: 24,
                  height: 20,
                  padding: 0,
                  border: "1px solid var(--line)",
                  borderRadius: 4,
                  background: "transparent",
                  cursor: "pointer",
                }}
              />
            </label>
          </div>
          <div style={{ display: "flex", alignItems: "center", gap: 7, flexWrap: "wrap" }}>
            {COLOR_SWATCHES.map((c) => {
              const active = previewColor.toUpperCase() === c.toUpperCase();
              return (
                <button
                  key={c}
                  type="button"
                  onClick={() => {
                    setColorInput(c.toUpperCase());
                    setPaletteOpen(false);
                  }}
                  title={c}
                  aria-label={c}
                  style={{
                    width: 24,
                    height: 24,
                    borderRadius: "50%",
                    background: c,
                    border: active ? "2px solid var(--fg)" : "1px solid rgba(255,255,255,.18)",
                    boxShadow: active ? `0 0 0 2px ${tint(c, 0.35)}` : "none",
                    cursor: "pointer",
                    display: "grid",
                    placeItems: "center",
                    color: "#fff",
                    flex: "none",
                  }}
                >
                  {active && <Icon name="check" size={11} stroke={2.8} />}
                </button>
              );
            })}
          </div>
        </div>
      )}

      {/* Resumen visual de ambos slots: Foto del proyecto + Isotipo del reporte */}
      <div style={{ display: "grid", gridTemplateColumns: "repeat(2, minmax(0, 1fr))", gap: 8 }}>
        {[
          {
            id: "project",
            title: L("Foto del proyecto", "Project photo"),
            sub: selectedIconRel
              ? L("Nueva seleccionada", "New selected")
              : info?.custom_icon
                ? L("Personalizada", "Custom")
                : L("Automática", "Automatic"),
            preview: (
              <ProjectIcon
                project={{ ...info, color: previewColor }}
                iconUrl={imgUrl(selectedIconRel)}
                size={34}
              />
            ),
          },
          {
            id: "report",
            title: L("Isotipo del reporte", "Report isotype"),
            sub: selectedReportRel
              ? L("Nuevo seleccionado", "New selected")
              : info?.custom_report_icon
                ? L("Personalizado", "Custom")
                : L("Usa la foto del proyecto", "Uses project photo"),
            preview: (
              <ProjectIcon
                project={{ ...info, color: previewColor }}
                variant="report"
                iconUrl={imgUrl(selectedReportRel)}
                size={34}
              />
            ),
          },
        ].map((slot) => {
          const isCur = target === slot.id;
          return (
            <button
              key={slot.id}
              type="button"
              onClick={() => setTarget(slot.id)}
              className="hv"
              style={{
                display: "flex",
                alignItems: "center",
                gap: 10,
                padding: "10px 12px",
                borderRadius: 10,
                border: `1.5px solid ${isCur ? "var(--acc)" : "var(--line)"}`,
                background: isCur ? "var(--acc-soft)" : "var(--bg)",
                textAlign: "left",
                minWidth: 0,
              }}
            >
              {slot.preview}
              <span style={{ display: "flex", flexDirection: "column", gap: 2, minWidth: 0 }}>
                <span style={{ fontSize: 12.5, fontWeight: 600 }}>{slot.title}</span>
                <span style={{ fontSize: 11, color: "var(--muted)" }} className="trunc">
                  {slot.sub}
                </span>
              </span>
            </button>
          );
        })}
      </div>

      {/* Selector de imagen desde las carpetas de imágenes del proyecto */}
      <div style={{ display: "flex", flexDirection: "column", gap: 10 }}>
        <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", gap: 10, flexWrap: "wrap" }}>
          <div style={{ display: "flex", flexDirection: "column", gap: 2 }}>
            <span style={{ fontSize: 13, fontWeight: 600 }}>
              {target === "report"
                ? L("Elegir isotipo del reporte", "Choose report isotype")
                : L("Elegir foto del proyecto", "Choose project photo")}
            </span>
            <span style={{ fontSize: 12, color: "var(--muted)" }}>
              {L(
                "Imágenes encontradas en todas las subcarpetas de imágenes y recursos del proyecto.",
                "Images found across all image and asset subfolders of the project.",
              )}
            </span>
          </div>
          <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
            <Seg
              label={L("Destino de la imagen", "Image target")}
              value={target}
              options={[
                ["project", L("Proyecto", "Project")],
                ["report", L("Reporte", "Report")],
              ]}
              onChange={setTarget}
            />
            {images.length > 0 && (
              <span className="mono" style={{ fontSize: 11, color: "var(--muted)" }}>
                {filtered.length}/{images.length}
              </span>
            )}
          </div>
        </div>

        {images.length > 8 && (
          <input
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            placeholder={L("Filtrar imágenes por nombre…", "Filter images by name…")}
            style={inputStyle}
          />
        )}

        {loading ? (
          <div style={{ display: "flex", alignItems: "center", gap: 8, padding: "22px 12px", justifyContent: "center", color: "var(--muted)", fontSize: 12.5 }}>
            <Spinner size={15} />
            {L("Buscando imágenes en el proyecto…", "Scanning images in project…")}
          </div>
        ) : filtered.length === 0 ? (
          <div
            style={{
              padding: "20px 14px",
              borderRadius: 10,
              border: "1px dashed var(--line)",
              textAlign: "center",
              color: "var(--muted)",
              fontSize: 12.5,
            }}
          >
            {images.length === 0
              ? L(
                  "No se encontraron imágenes en las carpetas del proyecto. Se mostrará el círculo de color con sus iniciales.",
                  "No images were found in the project folders. A colored circle with its initials will be shown.",
                )
              : L("Ninguna imagen coincide con el filtro.", "No images match the filter.")}
          </div>
        ) : (
          <div
            style={{
              display: "grid",
              gridTemplateColumns: "repeat(auto-fill, minmax(112px, 1fr))",
              gap: 8,
              maxHeight: 260,
              overflowY: "auto",
              padding: 2,
            }}
          >
            {filtered.map((img) => {
              const active = activeRel === img.rel_path;
              const isProjSel = selectedIconRel === img.rel_path;
              const isRepSel = selectedReportRel === img.rel_path;
              const src = imgUrl(img.rel_path);
              return (
                <button
                  key={img.rel_path}
                  type="button"
                  onClick={() => setActiveRel(active ? "" : img.rel_path)}
                  title={img.name}
                  className="hv"
                  style={{
                    display: "flex",
                    flexDirection: "column",
                    alignItems: "center",
                    gap: 6,
                    padding: "10px 8px",
                    borderRadius: 10,
                    border: `1.5px solid ${active ? "var(--acc)" : "var(--line)"}`,
                    background: active ? "var(--acc-soft)" : "var(--bg)",
                    minWidth: 0,
                    position: "relative",
                  }}
                >
                  {(isProjSel || isRepSel) && (
                    <span
                      style={{
                        position: "absolute",
                        top: 5,
                        right: 5,
                        display: "inline-flex",
                        alignItems: "center",
                        gap: 3,
                        padding: "1px 5px",
                        borderRadius: 99,
                        background: "var(--acc)",
                        color: "#fff",
                        fontSize: 9,
                        fontWeight: 600,
                      }}
                    >
                      <Icon name="check" size={9} stroke={2.6} />
                      {isProjSel && isRepSel ? "P+R" : isProjSel ? "P" : "R"}
                    </span>
                  )}
                  <span
                    style={{
                      width: 44,
                      height: 44,
                      borderRadius: 8,
                      display: "grid",
                      placeItems: "center",
                      background: "var(--elev)",
                      overflow: "hidden",
                      flex: "none",
                    }}
                  >
                    <img
                      src={src}
                      alt={img.name}
                      loading="lazy"
                      draggable={false}
                      style={{ width: 38, height: 38, objectFit: "contain", display: "block" }}
                    />
                  </span>
                  <span className="trunc" style={{ fontSize: 11.5, fontWeight: 500, maxWidth: "100%" }}>
                    {img.name}
                  </span>
                </button>
              );
            })}
          </div>
        )}
      </div>
    </Modal>
  );
}
