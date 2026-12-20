import { useT } from "@/core/i18n";
import { Btn, inputStyle } from "@/shared/components/Form";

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

/** Fase 3 · Paso 1: definición dinámica de 1 o más proyectos lógicos. */
export default function LogicalProjectsStep({ drafts, setDrafts }) {
  const { L } = useT();

  const updateItem = (idx, patch) => {
    setDrafts((cur) => cur.map((it, i) => (i === idx ? { ...it, ...patch } : it)));
  };

  const addDraft = () => {
    setDrafts((cur) => [
      ...cur,
      {
        tempId: `lp-${Date.now()}-${cur.length}`,
        name: "",
        project_type: "web_app",
        methodology_key: "spec_driven",
        domain_context: "",
        layers: [{ kind: "backend", stack: "", analyzer: "auto" }],
      },
    ]);
  };

  const removeDraft = (idx) => {
    setDrafts((cur) => (cur.length <= 1 ? cur : cur.filter((_, i) => i !== idx)));
  };

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 12, marginTop: 14 }}>
      <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", gap: 8 }}>
        <div>
          <div style={{ fontSize: 13.5, fontWeight: 600 }}>
            {L("Proyectos lógicos", "Logical projects")}
          </div>
          <div style={{ fontSize: 12, color: "var(--muted)" }}>
            {L(
              "Define los productos que agrupan tus repositorios (ej. NovaWallet con capas móvil y backend).",
              "Define the products that group your repositories (e.g. NovaWallet with mobile and backend layers).",
            )}
          </div>
        </div>
        <Btn type="button" variant="ghost" onClick={addDraft} style={{ padding: "5px 10px", fontSize: 11.5 }}>
          + {L("Añadir producto", "Add product")}
        </Btn>
      </div>

      {drafts.map((lp, idx) => (
        <div
          key={lp.tempId || idx}
          style={{
            border: "1px solid var(--line)",
            borderRadius: 10,
            padding: 12,
            background: "var(--bg)",
            display: "flex",
            flexDirection: "column",
            gap: 8,
          }}
        >
          <div style={{ display: "grid", gridTemplateColumns: "1.4fr 1fr 1fr auto", gap: 8, alignItems: "center" }}>
            <input
              value={lp.name}
              onChange={(e) => updateItem(idx, { name: e.target.value })}
              placeholder={L("Nombre del producto (ej. NovaWallet)", "Product name (e.g. NovaWallet)")}
              style={{ ...inputStyle, fontSize: 12.5, padding: "6px 9px" }}
            />
            <select
              value={lp.project_type}
              onChange={(e) => updateItem(idx, { project_type: e.target.value })}
              style={{ ...inputStyle, fontSize: 12, padding: "6px 8px" }}
            >
              {PROJECT_TYPES.map(([k, es, en]) => (
                <option key={k} value={k}>{L(es, en)}</option>
              ))}
            </select>
            <select
              value={lp.methodology_key}
              onChange={(e) => updateItem(idx, { methodology_key: e.target.value })}
              style={{ ...inputStyle, fontSize: 12, padding: "6px 8px" }}
            >
              {METHODOLOGIES.map(([k, label]) => (
                <option key={k} value={k}>{label}</option>
              ))}
            </select>
            {drafts.length > 1 && (
              <button
                type="button"
                className="hv"
                onClick={() => removeDraft(idx)}
                aria-label={L("Quitar proyecto lógico", "Remove logical project")}
                style={{ width: 28, height: 28, borderRadius: 6, border: "1px solid var(--line)", color: "var(--muted)" }}
              >
                ×
              </button>
            )}
          </div>
          <div style={{ display: "flex", gap: 6, flexWrap: "wrap", alignItems: "center" }}>
            {(lp.layers || []).map((ly, li) => (
              <div key={li} style={{ display: "inline-flex", gap: 4, alignItems: "center" }}>
                <select
                  value={ly.kind}
                  onChange={(e) => {
                    const next = lp.layers.map((x, j) => (j === li ? { ...x, kind: e.target.value } : x));
                    updateItem(idx, { layers: next });
                  }}
                  style={{ ...inputStyle, width: 105, fontSize: 11, padding: "4px 6px" }}
                >
                  {LAYER_KINDS.map(([k, es, en]) => <option key={k} value={k}>{L(es, en)}</option>)}
                </select>
                <input
                  value={ly.stack || ""}
                  placeholder={L("Stack", "Stack")}
                  onChange={(e) => {
                    const next = lp.layers.map((x, j) => (j === li ? { ...x, stack: e.target.value } : x));
                    updateItem(idx, { layers: next });
                  }}
                  style={{ ...inputStyle, width: 110, fontSize: 11, padding: "4px 6px" }}
                />
              </div>
            ))}
            <button
              type="button"
              className="hv"
              onClick={() => updateItem(idx, { layers: [...(lp.layers || []), { kind: "frontend", stack: "", analyzer: "auto" }] })}
              style={{ fontSize: 11, padding: "4px 8px", borderRadius: 6, border: "1px dashed var(--line)", color: "var(--muted)" }}
            >
              + {L("Capa", "Layer")}
            </button>
          </div>
        </div>
      ))}
    </div>
  );
}
