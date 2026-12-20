import { useEffect, useMemo, useState } from "react";
import { api } from "@/core/api";
import { useT } from "@/core/i18n";
import { Isotype } from "@/shared/components/Brand";
import Icon from "@/shared/components/Icons";
import { IntegrationLogo } from "@/shared/components/Shared";

/** Deduplica servidores MCP repetidos entre varios agentes por comando/URL. */
export function deduplicateAgentMcps(sources = []) {
  const byKey = new Map();
  for (const ag of sources) {
    for (const s of ag.servers || []) {
      const sig = s.url
        ? `url:${String(s.url).trim().toLowerCase()}`
        : `cmd:${String(s.command || "").trim().toLowerCase()}:${(s.args || []).join(" ")}`;
      if (!byKey.has(sig)) {
        byKey.set(sig, {
          sig,
          name: s.name || s.id,
          id: s.id,
          type: s.type || (s.url ? "http" : "stdio"),
          url: s.url || "",
          command: s.command || "",
          target: s.url || s.command || "",
          already_imported: Boolean(s.already_imported),
          agents: [ag.name],
          primaryAgent: ag.name,
        });
      } else {
        const prev = byKey.get(sig);
        if (!prev.agents.includes(ag.name)) prev.agents.push(ag.name);
      }
    }
  }
  return [...byKey.values()];
}

/** Fase 3 · Paso 5: grid interactivo de servidores MCP con iconos y deduplicación por agente. */
export default function ImportMcpsStep({ selectedMcps, setSelectedMcps }) {
  const { L } = useT();
  const [loading, setLoading] = useState(true);
  const [sources, setSources] = useState([]);

  useEffect(() => {
    let alive = true;
    api.get("/api/mcps/agent-sources")
      .then((r) => {
        if (!alive) return;
        setSources(r?.agents ?? []);
      })
      .catch(() => {
        if (alive) setSources([]);
      })
      .finally(() => {
        if (alive) setLoading(false);
      });
    return () => { alive = false; };
  }, []);

  const deduped = useMemo(() => deduplicateAgentMcps(sources), [sources]);
  const selectable = useMemo(() => deduped.filter((x) => !x.already_imported), [deduped]);

  const toggle = (item) => {
    if (item.already_imported) return;
    setSelectedMcps((cur) => {
      const exists = cur.some((x) => x.sig === item.sig);
      return exists ? cur.filter((x) => x.sig !== item.sig) : [...cur, item];
    });
  };

  const selectAll = () => setSelectedMcps(selectable);
  const clearAll = () => setSelectedMcps([]);

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 14 }}>
      {/* Servidor base garantizado */}
      <div
        style={{
          display: "flex",
          alignItems: "center",
          gap: 12,
          padding: "12px 14px",
          borderRadius: 12,
          border: "1px solid rgba(124,124,240,.35)",
          background: "rgba(124,124,240,.08)",
        }}
      >
        <div
          style={{
            width: 36,
            height: 36,
            borderRadius: 9,
            display: "grid",
            placeItems: "center",
            background: "var(--card)",
            border: "1px solid var(--line)",
            flex: "none",
          }}
        >
          <Isotype size={22} />
        </div>
        <div style={{ flex: 1, minWidth: 0 }}>
          <div style={{ fontSize: 13, fontWeight: 600 }}>spec2ship-memory-graph</div>
          <div style={{ fontSize: 12, color: "var(--muted)", marginTop: 1 }}>
            {L(
              "Se instala automáticamente en tus agentes para habilitar la memoria del proyecto.",
              "Installed automatically in your agents to enable project memory.",
            )}
          </div>
        </div>
        <span
          style={{
            fontSize: 11.5,
            fontWeight: 600,
            padding: "3px 9px",
            borderRadius: 999,
            background: "rgba(47,182,124,.14)",
            color: "#2FB67C",
            flex: "none",
          }}
        >
          {L("Incluido", "Included")}
        </span>
      </div>

      {/* Barra de conteo y selección rápida */}
      {!loading && deduped.length > 0 && (
        <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", gap: 8, flexWrap: "wrap" }}>
          <span style={{ fontSize: 12.5, color: "var(--muted)" }}>
            {L(
              `${deduped.length} servidor${deduped.length === 1 ? "" : "es"} detectado${deduped.length === 1 ? "" : "s"} en tus agentes · ${selectedMcps.length} seleccionado${selectedMcps.length === 1 ? "" : "s"}`,
              `${deduped.length} server${deduped.length === 1 ? "" : "s"} detected across your agents · ${selectedMcps.length} selected`,
            )}
          </span>
          {selectable.length > 1 && (
            <div style={{ display: "flex", gap: 8 }}>
              <button
                type="button"
                className="hv"
                onClick={selectedMcps.length === selectable.length ? clearAll : selectAll}
                style={{ fontSize: 12, padding: "4px 10px", borderRadius: 7, border: "1px solid var(--line)", color: "var(--fg)" }}
              >
                {selectedMcps.length === selectable.length
                  ? L("Limpiar selección", "Clear selection")
                  : L("Seleccionar todos", "Select all")}
              </button>
            </div>
          )}
        </div>
      )}

      {loading ? (
        <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fill, minmax(220px, 1fr))", gap: 10 }}>
          {[0, 1, 2].map((i) => (
            <div key={i} className="skel" style={{ height: 108, borderRadius: 12 }} />
          ))}
        </div>
      ) : deduped.length === 0 ? (
        <div
          style={{
            padding: "18px 16px",
            borderRadius: 12,
            border: "1px dashed var(--line)",
            background: "var(--card)",
            fontSize: 12.5,
            color: "var(--muted)",
            lineHeight: 1.5,
          }}
        >
          {L(
            "No se encontraron servidores MCP adicionales en tus agentes. Puedes continuar y añadir otros más adelante desde la sección MCPs.",
            "No additional MCP servers were found in your agents. You can continue and add more later from the MCPs section.",
          )}
        </div>
      ) : (
        <div
          className="scroll-shadows"
          style={{
            display: "grid",
            gridTemplateColumns: "repeat(auto-fill, minmax(220px, 1fr))",
            gap: 10,
            maxHeight: 300,
            overflowY: "auto",
            paddingRight: 2,
          }}
        >
          {deduped.map((item) => {
            const checked = selectedMcps.some((x) => x.sig === item.sig);
            const active = checked || item.already_imported;
            return (
              <button
                key={item.sig}
                type="button"
                aria-pressed={checked}
                disabled={item.already_imported}
                onClick={() => toggle(item)}
                className="hv"
                style={{
                  textAlign: "left",
                  padding: "12px 13px",
                  borderRadius: 12,
                  border: `1px solid ${
                    item.already_imported
                      ? "rgba(47,182,124,.4)"
                      : checked
                        ? "var(--acc)"
                        : "var(--line)"
                  }`,
                  background: checked
                    ? "rgba(124,124,240,.10)"
                    : "var(--card)",
                  display: "flex",
                  flexDirection: "column",
                  gap: 10,
                  cursor: item.already_imported ? "default" : "pointer",
                  opacity: item.already_imported ? 0.85 : 1,
                  transition: "border-color 160ms ease, background 160ms ease",
                }}
              >
                <div style={{ display: "flex", alignItems: "flex-start", justifyContent: "space-between", gap: 8 }}>
                  <div style={{ display: "flex", alignItems: "center", gap: 10, minWidth: 0 }}>
                    <div
                      style={{
                        width: 34,
                        height: 34,
                        borderRadius: 9,
                        display: "grid",
                        placeItems: "center",
                        background: "var(--bg)",
                        border: "1px solid var(--line)",
                        flex: "none",
                      }}
                    >
                      <IntegrationLogo item={item} size={22} />
                    </div>
                    <div style={{ minWidth: 0 }}>
                      <div className="trunc" style={{ fontSize: 13, fontWeight: 600, color: "var(--fg)" }}>
                        {item.name}
                      </div>
                      <div style={{ fontSize: 11, color: "var(--muted)", marginTop: 1 }}>
                        {item.type === "http" ? "HTTP" : "Local"}
                      </div>
                    </div>
                  </div>
                  <span
                    aria-hidden="true"
                    style={{
                      width: 20,
                      height: 20,
                      borderRadius: "50%",
                      border: `1.5px solid ${
                        item.already_imported
                          ? "#2FB67C"
                          : checked
                            ? "var(--acc)"
                            : "var(--line)"
                      }`,
                      background: item.already_imported
                        ? "#2FB67C"
                        : checked
                          ? "var(--acc)"
                          : "transparent",
                      display: "grid",
                      placeItems: "center",
                      flex: "none",
                      color: "#fff",
                    }}
                  >
                    {active && <Icon name="check" size={11} stroke={2.8} />}
                  </span>
                </div>

                <div
                  className="trunc"
                  title={item.target}
                  style={{ fontSize: 11.5, color: "var(--muted)" }}
                >
                  {item.target}
                </div>

                <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", gap: 6, marginTop: "auto", flexWrap: "wrap" }}>
                  <div style={{ display: "flex", gap: 4, flexWrap: "wrap" }}>
                    {item.agents.map((ag) => (
                      <span
                        key={ag}
                        style={{
                          fontSize: 10.5,
                          padding: "2px 7px",
                          borderRadius: 999,
                          background: "var(--bg)",
                          border: "1px solid var(--line)",
                          color: "var(--muted)",
                        }}
                      >
                        {ag}
                      </span>
                    ))}
                  </div>
                  {item.already_imported && (
                    <span style={{ fontSize: 10.5, fontWeight: 600, color: "#2FB67C" }}>
                      {L("Ya importado", "Imported")}
                    </span>
                  )}
                </div>
              </button>
            );
          })}
        </div>
      )}
    </div>
  );
}
