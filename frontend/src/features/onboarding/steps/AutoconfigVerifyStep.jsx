import { useState } from "react";
import { api } from "@/core/api";
import { useT } from "@/core/i18n";
import { useToast } from "@/core/live";
import { Btn } from "@/shared/components/Form";

const STATUS_BADGE = {
  ok: { bg: "rgba(47,182,124,.14)", fg: "#2FB67C", es: "OK", en: "OK" },
  outdated: { bg: "rgba(240,180,41,.16)", fg: "#F0B429", es: "Desactualizado", en: "Outdated" },
  missing: { bg: "rgba(240,82,82,.16)", fg: "#F05252", es: "Falta", en: "Missing" },
  manual: { bg: "rgba(148,163,184,.16)", fg: "var(--muted)", es: "Manual", en: "Manual" },
  error: { bg: "rgba(240,82,82,.18)", fg: "#F05252", es: "Error", en: "Error" },
};

/** Fase 3 · Paso 7: tabla verificada de autoconfiguración por agente, aviso de reinicio y resumen final. */
export default function AutoconfigVerifyStep({
  agents = [],
  onRefresh,
  warnings = [],
  importSummary = null,
}) {
  const { L } = useT();
  const toast = useToast();
  const [busyKey, setBusyKey] = useState("");
  const [snippetModal, setSnippetModal] = useState(null);

  const hasFailures = agents.some((row) =>
    ["instructions", "hook", "mcp"].some((p) => ["error", "missing"].includes(row[p]?.status)),
  );

  const retryPiece = async (agent, piece) => {
    const key = `${agent}:${piece}`;
    setBusyKey(key);
    try {
      await api.post("/api/agents/autoconfig/apply", { agent, piece });
      toast(L("Reintento aplicado", "Retry applied"), `${agent} · ${piece}`);
      await onRefresh?.();
    } catch (err) {
      toast(L("Error al reintentar", "Retry failed"), err.message, true);
    } finally {
      setBusyKey("");
    }
  };

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 12 }}>
      {hasFailures && (
        <div
          role="alert"
          style={{
            padding: "10px 14px",
            borderRadius: 9,
            border: "1px solid rgba(240,82,82,.45)",
            background: "rgba(240,82,82,.10)",
            fontSize: 12,
          }}
        >
          {L(
            "Algunas piezas de autoconfiguración fallaron o quedaron pendientes. Puedes reintentar cada una o continuar y completarlas luego en Ajustes › Configurar Proyectos.",
            "Some autoconfiguration items failed or are missing. You can retry each one or finish and complete them later in Settings › Configure Projects.",
          )}
        </div>
      )}

      {warnings.length > 0 && (
        <div style={{ padding: "8px 12px", borderRadius: 8, border: "1px solid rgba(240,180,41,.4)", background: "rgba(240,180,41,.08)", fontSize: 11.5 }}>
          {warnings.map((w, i) => <div key={i}>⚠ {w}</div>)}
        </div>
      )}

      <div style={{ border: "1px solid var(--line)", borderRadius: 10, overflowX: "auto", background: "var(--card)" }}>
        <table style={{ width: "100%", borderCollapse: "collapse", fontSize: 12 }}>
          <thead>
            <tr style={{ borderBottom: "1px solid var(--line)", color: "var(--muted)", textAlign: "left" }}>
              <th style={{ padding: "8px 12px" }}>{L("Agente", "Agent")}</th>
              <th style={{ padding: "8px 10px" }}>{L("Instrucciones", "Instructions")}</th>
              <th style={{ padding: "8px 10px" }}>{L("Hook", "Hook")}</th>
              <th style={{ padding: "8px 10px" }}>MCP</th>
            </tr>
          </thead>
          <tbody>
            {agents.map((row) => (
              <tr key={row.agent} style={{ borderBottom: "1px solid var(--line)" }}>
                <td style={{ padding: "8px 12px", fontWeight: 600 }}>{row.agent}</td>
                {["instructions", "hook", "mcp"].map((piece) => {
                  const info = row[piece] || { status: "missing", path: "", detail: "" };
                  const st = STATUS_BADGE[info.status] || STATUS_BADGE.missing;
                  const key = `${row.agent}:${piece}`;
                  return (
                    <td key={piece} style={{ padding: "8px 10px" }} title={info.path || info.detail || ""}>
                      <div style={{ display: "flex", alignItems: "center", gap: 6, flexWrap: "wrap" }}>
                        <span className="mono" style={{ fontSize: 10.5, fontWeight: 600, padding: "2px 7px", borderRadius: 999, background: st.bg, color: st.fg }}>
                          {L(st.es, st.en)}
                        </span>
                        {(info.status === "error" || info.status === "missing" || info.status === "outdated") && (
                          <Btn type="button" variant="ghost" loading={busyKey === key} onClick={() => retryPiece(row.agent, piece)} style={{ padding: "2px 7px", fontSize: 10.5 }}>
                            {L("Reintentar", "Retry")}
                          </Btn>
                        )}
                        {info.status === "manual" && info.snippet && (
                          <Btn type="button" variant="ghost" onClick={() => setSnippetModal({ agent: row.agent, snippet: info.snippet })} style={{ padding: "2px 7px", fontSize: 10.5 }}>
                            {L("Ver snippet", "View snippet")}
                          </Btn>
                        )}
                      </div>
                      {(info.status === "error" || info.status === "missing") && info.path && (
                        <div className="mono" style={{ fontSize: 10, color: "#F05252", marginTop: 2 }}>{info.path}</div>
                      )}
                    </td>
                  );
                })}
              </tr>
            ))}
          </tbody>
        </table>
      </div>

      {snippetModal && (
        <div style={{ border: "1px solid var(--line)", borderRadius: 8, padding: 10, background: "var(--bg)" }}>
          <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginBottom: 6 }}>
            <strong style={{ fontSize: 12 }}>MCP · {snippetModal.agent}</strong>
            <Btn type="button" variant="ghost" onClick={() => setSnippetModal(null)} style={{ padding: "2px 8px", fontSize: 11 }}>
              {L("Cerrar", "Close")}
            </Btn>
          </div>
          <pre className="mono" style={{ fontSize: 10.5, margin: 0, whiteSpace: "pre-wrap" }}>{snippetModal.snippet}</pre>
        </div>
      )}

      <div style={{ padding: "9px 12px", borderRadius: 8, border: "1px solid rgba(56,189,248,.35)", background: "rgba(56,189,248,.08)", fontSize: 12 }}>
        {L(
          "Recuerda reiniciar tus agentes (IDE/CLI) para que carguen el servidor MCP `spec2ship-memory-graph` recién configurado.",
          "Remember to restart your agents (IDE/CLI) so they load the newly configured `spec2ship-memory-graph` MCP server.",
        )}
      </div>

      {importSummary && (
        <div style={{ fontSize: 12, color: "var(--muted)", display: "flex", gap: 14, flexWrap: "wrap" }}>
          <span>MCPs: <strong>{importSummary.mcps ?? 0}</strong></span>
          <span>Skills: <strong>{importSummary.skills ?? 0}</strong></span>
          <span>{L("Guías/Reglas", "Guides/Rules")}: <strong>{importSummary.rules ?? 0}</strong></span>
        </div>
      )}
    </div>
  );
}
