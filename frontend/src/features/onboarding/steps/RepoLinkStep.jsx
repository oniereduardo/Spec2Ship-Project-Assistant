import { useT } from "@/core/i18n";
import { Btn, inputStyle } from "@/shared/components/Form";

const LAYER_KINDS = [
  ["backend", "Backend", "Backend"],
  ["frontend", "Frontend", "Frontend"],
  ["mobile", "Móvil", "Mobile"],
  ["database", "Base de datos", "Database"],
  ["infra", "Infraestructura", "Infrastructure"],
  ["cli_sdk", "CLI / SDK", "CLI / SDK"],
];

export function hasUnlinkedSelectedRepos(selectedRepos = [], linksByPath = {}) {
  return selectedRepos.some((r) => !linksByPath[r.path]?.logical_project_id);
}

/** Relación visual clara entre proyectos lógicos definidos y repositorios escaneados. */
export default function RepoLinkStep({
  selectedRepos = [],
  logicalOptions = [],
  linksByPath = {},
  onChangeLink,
  onUncheckRepo,
  onBackToStep1,
}) {
  const { L } = useT();
  const missingRepos = selectedRepos.filter((r) => !linksByPath[r.path]?.logical_project_id);

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 14, marginTop: 14 }}>
      <div>
        <div style={{ fontSize: 14, fontWeight: 600 }}>
          {L("Relación entre proyectos lógicos y repositorios", "Relationship between logical projects and repositories")}
        </div>
        <div style={{ fontSize: 12.5, color: "var(--muted)", marginTop: 2 }}>
          {L(
            "Asigna cada repositorio seleccionado a su producto. El mapa superior se actualiza al instante.",
            "Assign each selected repository to its product. The map above updates live.",
          )}
        </div>
      </div>

      {/* Mapa visual agrupado por proyecto lógico */}
      <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(210px, 1fr))", gap: 10 }}>
        {logicalOptions.map((lp) => {
          const linked = selectedRepos.filter((r) => linksByPath[r.path]?.logical_project_id === lp.id);
          return (
            <div
              key={lp.id}
              style={{
                border: "1px solid var(--line)",
                borderTop: `3px solid ${lp.color || "var(--acc)"}`,
                borderRadius: 9,
                padding: "10px 12px",
                background: "var(--card)",
                display: "flex",
                flexDirection: "column",
                gap: 6,
              }}
            >
              <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", gap: 6 }}>
                <strong style={{ fontSize: 12.5 }}>{lp.name}</strong>
                <span style={{ fontSize: 11, color: "var(--muted)" }}>
                  {linked.length} {linked.length === 1 ? "repo" : "repos"}
                </span>
              </div>
              {linked.length === 0 ? (
                <div style={{ fontSize: 11.5, color: "var(--muted)", fontStyle: "italic" }}>
                  {L("Sin repositorios vinculados", "No repositories linked")}
                </div>
              ) : (
                <div style={{ display: "flex", flexDirection: "column", gap: 4 }}>
                  {linked.map((r) => (
                    <div
                      key={r.path}
                      style={{
                        display: "flex",
                        alignItems: "center",
                        justifyContent: "space-between",
                        gap: 6,
                        padding: "4px 8px",
                        borderRadius: 6,
                        background: "var(--bg)",
                        fontSize: 11.5,
                      }}
                    >
                      <span className="trunc" style={{ fontWeight: 500 }}>{r.name}</span>
                      {linksByPath[r.path]?.layer_kind && (
                        <span style={{ fontSize: 10.5, color: "var(--muted)" }}>
                          {linksByPath[r.path].layer_kind}
                        </span>
                      )}
                    </div>
                  ))}
                </div>
              )}
            </div>
          );
        })}
      </div>

      {missingRepos.length > 0 && (
        <div
          role="alert"
          style={{
            padding: "10px 14px",
            borderRadius: 9,
            border: "1px solid rgba(240,82,82,.45)",
            background: "rgba(240,82,82,.09)",
            fontSize: 12,
            display: "flex",
            alignItems: "center",
            justifyContent: "space-between",
            gap: 10,
            flexWrap: "wrap",
          }}
        >
          <span>
            {L(
              `Quedan ${missingRepos.length} repositorio(s) sin proyecto lógico. Asígnalos abajo, desmárcalos o vuelve atrás para crear otro producto.`,
              `${missingRepos.length} repository(ies) still need a logical project. Assign them below, uncheck them, or go back to create another product.`,
            )}
          </span>
          {onBackToStep1 && (
            <Btn type="button" variant="ghost" onClick={onBackToStep1} style={{ padding: "4px 10px", fontSize: 11.5 }}>
              {L("Crear otro producto", "Create another product")}
            </Btn>
          )}
        </div>
      )}

      {/* Lista interactiva de asignación */}
      <div style={{ display: "flex", flexDirection: "column", gap: 8 }}>
        {selectedRepos.map((repo) => {
          const cur = linksByPath[repo.path] || { logical_project_id: "", layer_kind: repo.layer_kind || "", reason: "" };
          const missing = !cur.logical_project_id;
          return (
            <div
              key={repo.path}
              style={{
                display: "flex",
                alignItems: "center",
                gap: 10,
                padding: "9px 12px",
                borderRadius: 9,
                border: `1px solid ${missing ? "rgba(240,82,82,.45)" : "var(--line)"}`,
                background: "var(--card)",
                flexWrap: "wrap",
              }}
            >
              <div style={{ flex: "1 1 170px", minWidth: 150 }}>
                <div style={{ fontWeight: 600, fontSize: 12.5 }}>{repo.name}</div>
                <div style={{ fontSize: 11, color: "var(--muted)" }}>
                  {repo.stack || repo.detected_analyzer || "auto"}
                  {cur.reason ? ` — ${cur.reason}` : ""}
                </div>
              </div>
              <select
                aria-label={L(`Proyecto lógico para ${repo.name}`, `Logical project for ${repo.name}`)}
                value={cur.logical_project_id || ""}
                onChange={(e) => onChangeLink(repo.path, { ...cur, logical_project_id: e.target.value })}
                style={{ ...inputStyle, width: 175, fontSize: 12, padding: "5px 8px" }}
              >
                <option value="">{L("Asignar proyecto…", "Assign project…")}</option>
                {logicalOptions.map((lp) => (
                  <option key={lp.id} value={lp.id}>{lp.name}</option>
                ))}
              </select>
              <select
                aria-label={L(`Capa para ${repo.name}`, `Layer for ${repo.name}`)}
                value={cur.layer_kind || ""}
                onChange={(e) => onChangeLink(repo.path, { ...cur, layer_kind: e.target.value })}
                style={{ ...inputStyle, width: 130, fontSize: 12, padding: "5px 8px" }}
              >
                <option value="">{L("Elegir capa…", "Choose layer…")}</option>
                {LAYER_KINDS.map(([k, es, en]) => <option key={k} value={k}>{L(es, en)}</option>)}
              </select>
              {onUncheckRepo && (
                <Btn type="button" variant="ghost" onClick={() => onUncheckRepo(repo.path)} style={{ padding: "4px 8px", fontSize: 11 }}>
                  {L("Desmarcar", "Uncheck")}
                </Btn>
              )}
            </div>
          );
        })}
      </div>
    </div>
  );
}
