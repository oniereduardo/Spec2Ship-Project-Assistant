import { useEffect, useMemo, useState } from "react";
import { api } from "@/core/api";
import { useT } from "@/core/i18n";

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
          type: s.type,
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

/** Fase 3 · Paso 5: importar MCPs desde los agentes (deduplicados) y asegurar spec2ship-memory-graph. */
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

  const toggle = (item) => {
    setSelectedMcps((cur) => {
      const exists = cur.some((x) => x.sig === item.sig);
      return exists ? cur.filter((x) => x.sig !== item.sig) : [...cur, item];
    });
  };

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 10 }}>
      <div style={{ fontSize: 12.5, color: "var(--muted)" }}>
        {L(
          "Selecciona los servidores MCP detectados en tus agentes para importarlos sin duplicados. `spec2ship-memory-graph` se instalará automáticamente.",
          "Select MCP servers detected in your agents to import without duplicates. `spec2ship-memory-graph` will be installed automatically.",
        )}
      </div>
      {loading ? (
        <div style={{ fontSize: 12, color: "var(--muted)" }}>{L("Buscando MCPs en agentes…", "Scanning agent MCPs…")}</div>
      ) : deduped.length === 0 ? (
        <div style={{ fontSize: 12, color: "var(--muted)", padding: 12, border: "1px solid var(--line)", borderRadius: 8 }}>
          {L(
            "No se encontraron MCPs adicionales en tus agentes. Solo se configurará `spec2ship-memory-graph`.",
            "No additional MCPs found in your agents. Only `spec2ship-memory-graph` will be configured.",
          )}
        </div>
      ) : (
        deduped.map((item) => {
          const checked = selectedMcps.some((x) => x.sig === item.sig);
          return (
            <label
              key={item.sig}
              style={{
                display: "flex",
                alignItems: "center",
                gap: 10,
                padding: "9px 12px",
                borderRadius: 8,
                border: "1px solid var(--line)",
                cursor: "pointer",
                background: "var(--card)",
              }}
            >
              <input
                type="checkbox"
                checked={checked}
                disabled={item.already_imported}
                onChange={() => toggle(item)}
              />
              <div style={{ flex: 1, minWidth: 160 }}>
                <div style={{ fontWeight: 600, fontSize: 12.5 }}>{item.name}</div>
                <div className="mono" style={{ fontSize: 10.5, color: "var(--muted)" }}>{item.target}</div>
              </div>
              <span className="mono" style={{ fontSize: 10.5, color: "var(--muted)" }}>
                {item.agents.join(", ")}
              </span>
            </label>
          );
        })
      )}
    </div>
  );
}
