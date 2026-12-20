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

/** Fase 3 · Paso 3: vinculación de repositorios escaneados a proyectos lógicos con bloqueo si falta asignación. */
export default function RepoLinkStep({
  selectedRepos = [],
  logicalOptions = [],
  linksByPath = {},
  onChangeLink,
  onUncheckRepo,
  onBackToStep1,
}) {
  const { L } = useT();
  const missingCount = selectedRepos.filter((r) => !linksByPath[r.path]?.logical_project_id).length;

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 12 }}>
      <div style={{ fontSize: 12.5, color: "var(--muted)" }}>
        {L(
          "Confirma o ajusta el proyecto lógico y la capa de cada repositorio marcado.",
          "Confirm or adjust the logical project and layer for each selected repository.",
        )}
      </div>

      {missingCount > 0 && (
        <div
          role="alert"
          style={{
            padding: "10px 14px",
            borderRadius: 9,
            border: "1px solid rgba(240,82,82,.45)",
            background: "rgba(240,82,82,.10)",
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
              `Hay ${missingCount} repositorio(s) sin proyecto lógico asignado. Asígnalos manualmente, desmárcalos o vuelve al paso 1 para crear otro proyecto.`,
              `${missingCount} repository(ies) have no logical project assigned. Assign them manually, uncheck them, or return to step 1 to create a project.`,
            )}
          </span>
          {onBackToStep1 && (
            <Btn type="button" variant="ghost" onClick={onBackToStep1} style={{ padding: "4px 10px", fontSize: 11.5 }}>
              {L("Volver al paso 1", "Back to step 1")}
            </Btn>
          )}
        </div>
      )}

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
              padding: "10px 12px",
              borderRadius: 9,
              border: `1px solid ${missing ? "rgba(240,82,82,.45)" : "var(--line)"}`,
              background: "var(--card)",
              flexWrap: "wrap",
            }}
          >
            <div style={{ flex: "1 1 170px", minWidth: 150 }}>
              <div style={{ fontWeight: 600, fontSize: 12.5 }}>{repo.name}</div>
              <div className="mono" style={{ fontSize: 10.5, color: "var(--muted)" }}>
                {repo.stack || repo.detected_analyzer || "auto"}
                {cur.reason ? ` · ${cur.reason}` : ""}
              </div>
            </div>
            <select
              aria-label={L(`Proyecto lógico para ${repo.name}`, `Logical project for ${repo.name}`)}
              value={cur.logical_project_id || ""}
              onChange={(e) => onChangeLink(repo.path, { ...cur, logical_project_id: e.target.value })}
              style={{ ...inputStyle, width: 170, fontSize: 12, padding: "5px 8px" }}
            >
              <option value="">{L("Selecciona proyecto…", "Select project…")}</option>
              {logicalOptions.map((lp) => (
                <option key={lp.id} value={lp.id}>{lp.name}</option>
              ))}
            </select>
            <select
              aria-label={L(`Capa para ${repo.name}`, `Layer for ${repo.name}`)}
              value={cur.layer_kind || ""}
              onChange={(e) => onChangeLink(repo.path, { ...cur, layer_kind: e.target.value })}
              style={{ ...inputStyle, width: 125, fontSize: 12, padding: "5px 8px" }}
            >
              <option value="">{L("Capa…", "Layer…")}</option>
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
  );
}
