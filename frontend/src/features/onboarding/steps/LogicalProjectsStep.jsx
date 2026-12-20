import { useT } from "@/core/i18n";
import { Btn, inputStyle } from "@/shared/components/Form";

const PROJECT_TYPES = [
  ["mobile_app", "Aplicación móvil", "Mobile app"],
  ["web_app", "Aplicación web", "Web app"],
  ["rest_api", "API REST", "REST API"],
  ["distributed_system", "Sistema distribuido", "Distributed system"],
  ["library", "Librería o SDK", "Library or SDK"],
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

export const STACK_GROUPS = [
  {
    es: "Backend",
    en: "Backend",
    items: [
      { value: "FastAPI (Python)", analyzer: "python", kind: "backend" },
      { value: "Django (Python)", analyzer: "python", kind: "backend" },
      { value: "Python", analyzer: "python", kind: "backend" },
      { value: "Spring Boot (Java)", analyzer: "java", kind: "backend" },
      { value: "NestJS (TypeScript)", analyzer: "js", kind: "backend" },
      { value: "Node.js / Express", analyzer: "js", kind: "backend" },
      { value: "Go", analyzer: "go", kind: "backend" },
      { value: "Rust", analyzer: "rust", kind: "backend" },
      { value: ".NET (C#)", analyzer: "dotnet", kind: "backend" },
      { value: "Laravel (PHP)", analyzer: "php", kind: "backend" },
      { value: "Ruby on Rails", analyzer: "ruby", kind: "backend" },
    ],
  },
  {
    es: "Frontend",
    en: "Frontend",
    items: [
      { value: "React (JS/TS)", analyzer: "js", kind: "frontend" },
      { value: "Next.js (TS)", analyzer: "js", kind: "frontend" },
      { value: "Vue (JS/TS)", analyzer: "js", kind: "frontend" },
      { value: "Angular (TS)", analyzer: "js", kind: "frontend" },
      { value: "Svelte", analyzer: "js", kind: "frontend" },
    ],
  },
  {
    es: "Móvil",
    en: "Mobile",
    items: [
      { value: "Flutter (Dart)", analyzer: "flutter", kind: "mobile" },
      { value: "React Native", analyzer: "js", kind: "mobile" },
      { value: "Swift (iOS)", analyzer: "auto", kind: "mobile" },
      { value: "Kotlin (Android)", analyzer: "auto", kind: "mobile" },
    ],
  },
  {
    es: "Datos e infraestructura",
    en: "Data & infrastructure",
    items: [
      { value: "PostgreSQL", analyzer: "auto", kind: "database" },
      { value: "MongoDB", analyzer: "auto", kind: "database" },
      { value: "Docker / Kubernetes", analyzer: "auto", kind: "infra" },
      { value: "Terraform", analyzer: "auto", kind: "infra" },
      { value: "CLI / SDK", analyzer: "auto", kind: "cli_sdk" },
    ],
  },
];

const STACK_META = Object.fromEntries(
  STACK_GROUPS.flatMap((g) => g.items.map((it) => [it.value, it])),
);

const METHODOLOGIES = [
  ["spec_driven", "Spec-Driven (Spec2Ship)"],
  ["scrum", "Scrum"],
  ["kanban", "Kanban"],
  ["enterprise_hybrid", "Enterprise Hybrid"],
  ["rup", "RUP"],
  ["waterfall", "Waterfall"],
];

const ACCENT_COLORS = ["#7C7CF0", "#2FB67C", "#38BDF8", "#E5A04B", "#E06C9F", "#4CB8C4"];

/** Paso dedicado a definir proyectos lógicos con selector desplegable de stack. */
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
        color: ACCENT_COLORS[cur.length % ACCENT_COLORS.length],
        layers: [{ kind: "backend", stack: "FastAPI (Python)", analyzer: "python" }],
      },
    ]);
  };

  const removeDraft = (idx) => {
    setDrafts((cur) => (cur.length <= 1 ? cur : cur.filter((_, i) => i !== idx)));
  };

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 16 }}>
      <div style={{ display: "flex", alignItems: "flex-end", justifyContent: "space-between", gap: 12, flexWrap: "wrap" }}>
        <div>
          <h2 style={{ margin: 0, fontSize: 18, fontWeight: 600, letterSpacing: "-0.015em" }}>
            {L("Define tus proyectos lógicos", "Define your logical projects")}
          </h2>
          <p style={{ margin: "4px 0 0", fontSize: 13, color: "var(--muted)", maxWidth: 580, lineHeight: 1.5 }}>
            {L(
              "Un proyecto lógico agrupa los repositorios de un mismo producto (por ejemplo, una app móvil y su API). En el siguiente paso vincularás cada repositorio a su producto.",
              "A logical project groups the repositories of one product (for example, a mobile app and its API). In the next step you will link each repository to its product.",
            )}
          </p>
        </div>
        <Btn type="button" variant="ghost" onClick={addDraft} style={{ padding: "6px 12px", fontSize: 12 }}>
          + {L("Añadir producto", "Add product")}
        </Btn>
      </div>

      <div style={{ display: "flex", flexDirection: "column", gap: 12 }}>
        {drafts.map((lp, idx) => {
          const accent = lp.color || ACCENT_COLORS[idx % ACCENT_COLORS.length];
          return (
            <div
              key={lp.tempId || idx}
              style={{
                border: "1px solid var(--line)",
                borderLeft: `3px solid ${accent}`,
                borderRadius: 10,
                padding: "14px 16px",
                background: "var(--card)",
                display: "flex",
                flexDirection: "column",
                gap: 12,
              }}
            >
              <div style={{ display: "grid", gridTemplateColumns: "1.5fr 1fr 1fr auto", gap: 10, alignItems: "center" }}>
                <input
                  value={lp.name}
                  onChange={(e) => updateItem(idx, { name: e.target.value })}
                  placeholder={L("Nombre del producto (ej. NovaWallet)", "Product name (e.g. NovaWallet)")}
                  style={{ ...inputStyle, fontSize: 13, padding: "7px 10px", fontWeight: 500 }}
                />
                <select
                  aria-label={L("Tipo de proyecto", "Project type")}
                  value={lp.project_type}
                  onChange={(e) => updateItem(idx, { project_type: e.target.value })}
                  style={{ ...inputStyle, fontSize: 12.5, padding: "7px 8px" }}
                >
                  {PROJECT_TYPES.map(([k, es, en]) => (
                    <option key={k} value={k}>{L(es, en)}</option>
                  ))}
                </select>
                <select
                  aria-label={L("Metodología", "Methodology")}
                  value={lp.methodology_key}
                  onChange={(e) => updateItem(idx, { methodology_key: e.target.value })}
                  style={{ ...inputStyle, fontSize: 12.5, padding: "7px 8px" }}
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
                    aria-label={L("Quitar producto", "Remove product")}
                    style={{ width: 30, height: 30, borderRadius: 7, border: "1px solid var(--line)", color: "var(--muted)" }}
                  >
                    ×
                  </button>
                )}
              </div>

              <div style={{ display: "flex", flexDirection: "column", gap: 8 }}>
                <div style={{ fontSize: 12, color: "var(--muted)", fontWeight: 500 }}>
                  {L("Capas y lenguaje principal", "Layers and main stack")}
                </div>
                <div style={{ display: "flex", gap: 8, flexWrap: "wrap", alignItems: "center" }}>
                  {(lp.layers || []).map((ly, li) => (
                    <div
                      key={li}
                      style={{
                        display: "inline-flex",
                        alignItems: "center",
                        gap: 6,
                        padding: "4px 6px",
                        borderRadius: 8,
                        border: "1px solid var(--line)",
                        background: "var(--bg)",
                      }}
                    >
                      <select
                        aria-label={L("Tipo de capa", "Layer kind")}
                        value={ly.kind}
                        onChange={(e) => {
                          const next = lp.layers.map((x, j) => (j === li ? { ...x, kind: e.target.value } : x));
                          updateItem(idx, { layers: next });
                        }}
                        style={{ ...inputStyle, width: 112, fontSize: 11.5, padding: "4px 6px", border: "none", background: "transparent" }}
                      >
                        {LAYER_KINDS.map(([k, es, en]) => <option key={k} value={k}>{L(es, en)}</option>)}
                      </select>
                      <span style={{ width: 1, height: 16, background: "var(--line)" }} />
                      <select
                        aria-label={L("Lenguaje o stack", "Language or stack")}
                        value={ly.stack || ""}
                        onChange={(e) => {
                          const val = e.target.value;
                          const meta = STACK_META[val];
                          const next = lp.layers.map((x, j) =>
                            j === li ? { ...x, stack: val, analyzer: meta?.analyzer || "auto", kind: meta?.kind || x.kind } : x,
                          );
                          updateItem(idx, { layers: next });
                        }}
                        style={{ ...inputStyle, width: 170, fontSize: 11.5, padding: "4px 6px", border: "none", background: "transparent" }}
                      >
                        <option value="">{L("Elegir lenguaje…", "Choose language…")}</option>
                        {STACK_GROUPS.map((grp) => (
                          <optgroup key={grp.en} label={L(grp.es, grp.en)}>
                            {grp.items.map((it) => (
                              <option key={it.value} value={it.value}>{it.value}</option>
                            ))}
                          </optgroup>
                        ))}
                      </select>
                      {(lp.layers || []).length > 1 && (
                        <button
                          type="button"
                          className="hv"
                          onClick={() => updateItem(idx, { layers: lp.layers.filter((_, j) => j !== li) })}
                          aria-label={L("Quitar capa", "Remove layer")}
                          style={{ width: 22, height: 22, borderRadius: 5, color: "var(--muted)", fontSize: 13 }}
                        >
                          ×
                        </button>
                      )}
                    </div>
                  ))}
                  <button
                    type="button"
                    className="hv"
                    onClick={() => updateItem(idx, { layers: [...(lp.layers || []), { kind: "frontend", stack: "React (JS/TS)", analyzer: "js" }] })}
                    style={{ fontSize: 12, padding: "6px 10px", borderRadius: 8, border: "1px dashed var(--line)", color: "var(--muted)" }}
                  >
                    + {L("Añadir capa", "Add layer")}
                  </button>
                </div>
              </div>
            </div>
          );
        })}
      </div>
    </div>
  );
}
