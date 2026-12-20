import { useEffect, useState } from "react";
import { api } from "@/core/api";
import { useT } from "@/core/i18n";

/** Fase 3 · Paso 6: importar guías, reglas y skills desde orígenes globales y repos del paso 2 (o fallback a rule-packs). */
export default function ImportRulesSkillsStep({
  repoPaths = [],
  selectedRules = [],
  setSelectedRules,
  selectedSkills = [],
  setSelectedSkills,
  fallbackPackUI = null,
}) {
  const { L } = useT();
  const [loading, setLoading] = useState(true);
  const [ruleSources, setRuleSources] = useState({ global_rules: [], repo_rules: [] });
  const [skillSources, setSkillSources] = useState({ agents: [], projects: [] });
  const [previewItem, setPreviewItem] = useState(null);

  useEffect(() => {
    let alive = true;
    const qp = repoPaths.length ? `?paths=${encodeURIComponent(repoPaths.join(","))}` : "";
    Promise.all([
      api.get(`/api/rules/import-sources${qp}`).catch(() => ({ global_rules: [], repo_rules: [] })),
      api.get(`/api/skills/sources${qp}`).catch(() => ({ agents: [], projects: [] })),
    ])
      .then(([r, s]) => {
        if (!alive) return;
        setRuleSources(r || { global_rules: [], repo_rules: [] });
        setSkillSources(s || { agents: [], projects: [] });
      })
      .finally(() => {
        if (alive) setLoading(false);
      });
    return () => { alive = false; };
  }, [repoPaths.join(",")]);

  const allRules = [
    ...(ruleSources.global_rules || []),
    ...(ruleSources.repo_rules || []).flatMap((r) => r.rules || []),
  ];
  const allSkills = [
    ...(skillSources.agents || []).flatMap((a) => (a.skills || []).map((sk) => ({ ...sk, source_kind: "agent", source_id: a.name }))),
    ...(skillSources.projects || []).flatMap((p) => (p.skills || []).map((sk) => ({ ...sk, source_kind: p.unregistered ? "path" : "project", source_id: p.id }))),
  ];

  const toggleRule = (item) => {
    setSelectedRules((cur) => {
      const exists = cur.some((x) => x.path === item.path);
      return exists ? cur.filter((x) => x.path !== item.path) : [...cur, item];
    });
  };

  const toggleSkill = (sk) => {
    const key = `${sk.source_kind}:${sk.source_id}:${sk.slug}`;
    setSelectedSkills((cur) => {
      const exists = cur.some((x) => x.key === key);
      return exists ? cur.filter((x) => x.key !== key) : [...cur, { ...sk, key }];
    });
  };

  if (loading) {
    return <div style={{ fontSize: 12.5, color: "var(--muted)" }}>{L("Escaneando guías, reglas y skills…", "Scanning guides, rules, and skills…")}</div>;
  }

  if (allRules.length === 0 && allSkills.length === 0) {
    return (
      <div style={{ display: "flex", flexDirection: "column", gap: 10 }}>
        <div style={{ fontSize: 12.5, color: "var(--muted)" }}>
          {L(
            "No se encontraron reglas ni skills previas que importar. Puedes elegir un paquete de reglas de partida:",
            "No existing rules or skills were found to import. You can pick a starter rules pack instead:",
          )}
        </div>
        {fallbackPackUI}
      </div>
    );
  }

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 12 }}>
      {allRules.length > 0 && (
        <div style={{ display: "flex", flexDirection: "column", gap: 6 }}>
          <div style={{ fontSize: 12.5, fontWeight: 600 }}>
            {L("Guías y reglas detectadas", "Detected guides & rules")} ({allRules.length})
          </div>
          {allRules.map((item) => {
            const checked = selectedRules.some((x) => x.path === item.path);
            return (
              <div key={item.id} style={{ border: "1px solid var(--line)", borderRadius: 8, padding: "8px 10px", background: "var(--card)" }}>
                <div style={{ display: "flex", alignItems: "center", gap: 8, flexWrap: "wrap" }}>
                  <input type="checkbox" checked={checked} onChange={() => toggleRule(item)} />
                  <strong style={{ fontSize: 12 }}>{item.title}</strong>
                  <span className="mono" style={{ fontSize: 10.5, color: "var(--muted)" }}>
                    [{item.scope} · {item.origin}]
                  </span>
                  {item.duplicate && (
                    <span className="mono" style={{ fontSize: 10, padding: "1px 6px", borderRadius: 999, background: "rgba(240,180,41,.15)", color: "#F0B429" }}>
                      {L("Duplicado", "Duplicate")}
                    </span>
                  )}
                  <button
                    type="button"
                    className="hv"
                    onClick={() => setPreviewItem(previewItem?.id === item.id ? null : item)}
                    style={{ marginLeft: "auto", fontSize: 11, padding: "2px 8px", borderRadius: 6, border: "1px solid var(--line)", color: "var(--muted)" }}
                  >
                    {previewItem?.id === item.id ? L("Ocultar", "Hide") : L("Vista previa", "Preview")}
                  </button>
                </div>
                {(item.warnings || []).map((w, wi) => (
                  <div key={wi} style={{ fontSize: 11, color: "#F0B429", marginTop: 4 }}>⚠ {w}</div>
                ))}
                {previewItem?.id === item.id && (
                  <pre className="mono" style={{ marginTop: 8, fontSize: 10.5, whiteSpace: "pre-wrap", maxHeight: 160, overflow: "auto", padding: 8, borderRadius: 6, background: "var(--bg)" }}>
                    {item.preview}
                  </pre>
                )}
              </div>
            );
          })}
        </div>
      )}

      {allSkills.length > 0 && (
        <div style={{ display: "flex", flexDirection: "column", gap: 6 }}>
          <div style={{ fontSize: 12.5, fontWeight: 600 }}>
            {L("Skills detectadas", "Detected skills")} ({allSkills.length})
          </div>
          {allSkills.map((sk) => {
            const key = `${sk.source_kind}:${sk.source_id}:${sk.slug}`;
            const checked = selectedSkills.some((x) => x.key === key);
            return (
              <label key={key} style={{ display: "flex", alignItems: "center", gap: 8, padding: "8px 10px", border: "1px solid var(--line)", borderRadius: 8, background: "var(--card)", cursor: "pointer" }}>
                <input type="checkbox" checked={checked} disabled={sk.installed} onChange={() => toggleSkill(sk)} />
                <strong style={{ fontSize: 12 }}>{sk.name}</strong>
                <span style={{ fontSize: 11, color: "var(--muted)", flex: 1 }} className="trunc">{sk.description}</span>
                <span className="mono" style={{ fontSize: 10.5, color: "var(--muted)" }}>{sk.source_id}</span>
              </label>
            );
          })}
        </div>
      )}
    </div>
  );
}
