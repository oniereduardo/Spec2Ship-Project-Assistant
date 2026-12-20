import { useEffect, useMemo, useState } from "react";
import { api } from "@/core/api";
import { diffLines } from "@/shared/utils/diff";
import { useToast } from "@/core/live";
import { useT } from "@/core/i18n";
import { home } from "@/shared/utils/util";
import { Btn, Field, Modal, inputStyle } from "@/shared/components/Form";
import InfoNote from "@/shared/components/InfoNote";
import {
  AGENT_COLORS,
  AGENT_PRESETS,
  AUTO_DELIVERY_TYPES,
  DELIVERY_FILE_LABEL,
  INSTRUCTIONS_FILE_LABEL,
} from "@/shared/components/Shared";

/** Modal para añadir o editar un agente configurado. */
export function AgentModal({
  agent,
  preset,
  existingNames = [],
  onClose,
  onSaved,
  onOpenHook,
}) {
  const { en, L } = useT();
  const editing = !!agent && agent.configured !== false;
  const toast = useToast();

  const [profiles, setProfiles] = useState([]);
  const [runnerDefaults, setRunnerDefaults] = useState({});
  const [roleCatalog, setRoleCatalog] = useState([]);
  const [manageRoles, setManageRoles] = useState(false);

  const initialPreset =
    preset ??
    AGENT_PRESETS.find(
      (p) =>
        p.name.toLowerCase() === (agent?.name || "").toLowerCase() ||
        (agent?.delivery && p.autoDelivery === agent.delivery),
    ) ??
    null;

  // Catálogo unificado: perfiles reales del backend (built-in + custom) con fallback a AGENT_PRESETS
  const catalog = useMemo(() => {
    const presetByDelivery = new Map(
      AGENT_PRESETS.map((p) => [p.autoDelivery, p]),
    );
    const presetByName = new Map(
      AGENT_PRESETS.map((p) => [p.name.toLowerCase(), p]),
    );
    if (profiles.length > 0) {
      return profiles.map((prof) => {
        const pr =
          presetByDelivery.get(prof.id) ||
          presetByName.get(String(prof.name || "").toLowerCase());
        const supportsHook = Boolean(
          prof.hook_file && prof.hook_strategy && prof.hook_strategy !== "none",
        );
        return {
          id: prof.id,
          name: prof.name,
          roles: pr?.roles ?? [],
          color: prof.color || pr?.color || AGENT_COLORS[3],
          deliveryId: prof.id,
          supportsHook,
          hookFile: supportsHook ? prof.hook_file : null,
          instructionsFile:
            prof.instructions_file || INSTRUCTIONS_FILE_LABEL[prof.id] || null,
        };
      });
    }
    return AGENT_PRESETS.map((p) => {
      const supportsHook = AUTO_DELIVERY_TYPES.has(p.autoDelivery);
      return {
        id: p.autoDelivery || p.id,
        name: p.name,
        roles: p.roles ?? [],
        color: p.color,
        deliveryId: p.autoDelivery || null,
        supportsHook,
        hookFile: supportsHook ? DELIVERY_FILE_LABEL[p.autoDelivery] : null,
        instructionsFile: INSTRUCTIONS_FILE_LABEL[p.autoDelivery] ?? null,
      };
    });
  }, [profiles]);

  const [selProfileId, setSelProfileId] = useState(() => {
    if (agent?.delivery && agent.delivery !== "manual" && agent.delivery !== "none") {
      return agent.delivery;
    }
    if (initialPreset?.autoDelivery) return initialPreset.autoDelivery;
    return agent ? "custom" : "claude-hook";
  });
  const [name, setName] = useState(
    agent?.name ?? initialPreset?.name ?? "Claude Code",
  );
  const [roles, setRoles] = useState(
    agent?.roles ?? (initialPreset?.roles ?? []),
  );
  const [color, setColor] = useState(
    agent?.color || initialPreset?.color || AGENT_COLORS[0],
  );

  // Al cargar perfiles reales del backend, enlazar el perfil del agente editado si coincide por nombre o delivery
  useEffect(() => {
    if (!profiles.length) return;
    if (editing) {
      const match =
        profiles.find((p) => p.id === agent?.delivery) ||
        profiles.find(
          (p) => p.name.toLowerCase() === (agent?.name || "").toLowerCase(),
        );
      if (match) setSelProfileId(match.id);
    }
  }, [profiles, editing, agent?.delivery, agent?.name]);

  const selectedProfile = useMemo(
    () =>
      catalog.find((p) => p.id === selProfileId) ||
      catalog.find(
        (p) => p.name.toLowerCase() === (name || "").trim().toLowerCase(),
      ) ||
      null,
    [catalog, selProfileId, name],
  );

  const supportsHook = Boolean(selectedProfile?.supportsHook);
  const supportsMcpCli = Boolean(selectedProfile && !supportsHook);

  const [mode, setMode] = useState(() => {
    if (agent?.delivery === "none") return "none";
    if (agent?.delivery === "manual") return "manual";
    if (agent?.delivery && AUTO_DELIVERY_TYPES.has(agent.delivery)) return "auto";
    if (agent?.delivery && agent.delivery !== "manual" && agent.delivery !== "none") {
      return "mcp";
    }
    if (initialPreset?.autoDelivery) {
      return AUTO_DELIVERY_TYPES.has(initialPreset.autoDelivery) ? "auto" : "mcp";
    }
    return agent ? "manual" : "auto";
  });
  const [installNow, setInstallNow] = useState(false);
  const [addInstr, setAddInstr] = useState(false);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState({});

  useEffect(() => {
    let alive = true;
    Promise.all([
      api.get("/api/agents/roles").catch(() => []),
      api.get("/api/agents/profiles").catch(() => ({ profiles: [] })),
      api.get("/api/agents/runner/config").catch(() => ({ defaults: {} })),
    ]).then(([rolesRes, profRes, runRes]) => {
      if (!alive) return;
      setRoleCatalog(Array.isArray(rolesRes) ? rolesRes : rolesRes?.roles ?? []);
      const plist = Array.isArray(profRes) ? profRes : profRes?.profiles ?? [];
      setProfiles(plist);
      setRunnerDefaults(runRes?.defaults || {});
    });
    return () => { alive = false; };
  }, []);

  const pickProfile = (p) => {
    setSelProfileId(p.id);
    if (!editing) {
      setName(p.id === "custom" ? "" : p.name);
      setRoles(p.id === "custom" ? [] : (p.roles ?? []));
      setColor(p.color || AGENT_COLORS[3]);
    }
    if (p.supportsHook) setMode("auto");
    else if (p.deliveryId) setMode("mcp");
    else setMode("manual");
    setInstallNow(false);
    setAddInstr(false);
    setErr({});
  };

  const finalDelivery =
    mode === "auto"
      ? (selectedProfile?.supportsHook ? selectedProfile.deliveryId : "manual")
      : mode === "mcp"
        ? (selectedProfile?.deliveryId ?? "manual")
        : mode === "none"
          ? "none"
          : "manual";
  const hookFile =
    mode === "auto" && selectedProfile?.supportsHook
      ? selectedProfile.hookFile
      : null;
  const instrFile =
    (mode === "auto" || mode === "mcp")
      ? (selectedProfile?.instructionsFile ?? INSTRUCTIONS_FILE_LABEL[finalDelivery] ?? null)
      : null;
  const runnerInfo =
    runnerDefaults[(name || "").trim()] ||
    (selectedProfile ? runnerDefaults[selectedProfile.name] : null) ||
    null;

  const validate = () => {
    const e = {};
    const n = name.trim();
    if (!n) e.name = L("Escribe un nombre", "Enter a name");
    else if (n.toLowerCase() === "usuario")
      e.name = L(
        "«Usuario» es un nombre reservado",
        "“Usuario” is a reserved name",
      );
    else if (
      !editing &&
      existingNames.some((x) => x.toLowerCase() === n.toLowerCase())
    )
      e.name = L(
        `Ya existe un agente llamado «${n}»`,
        `An agent named “${n}” already exists`,
      );
    setErr(e);
    return Object.keys(e).length === 0;
  };

  const save = async (ev) => {
    ev?.preventDefault();
    if (!validate()) return;
    setBusy(true);
    try {
      let saved;
      if (editing) {
        saved = await api.put(
          `/api/agents/config/${encodeURIComponent(agent.name)}`,
          { roles, color, delivery: finalDelivery },
        );
      } else {
        saved = await api.post("/api/agents/config", {
          name: name.trim(),
          roles,
          color,
          delivery: finalDelivery,
        });
      }
      if (mode === "auto" && installNow && supportsHook) {
        try {
          await api.post(
            `/api/agents/config/${encodeURIComponent(saved.name)}/hook`,
            { action: "install", confirm: true },
          );
          toast(
            L(`${saved.name} guardado`, `${saved.name} saved`),
            L(
              "entrega automática instalada (.orch-bak)",
              "automatic delivery installed (.orch-bak)",
            ),
          );
        } catch (he) {
          toast(
            L(
              `${saved.name} guardado, pero falló el hook`,
              `${saved.name} saved, but hook failed`,
            ),
            he.message,
            true,
          );
        }
      } else {
        toast(
          editing
            ? L(`${saved.name} actualizado`, `${saved.name} updated`)
            : L(`${saved.name} añadido`, `${saved.name} added`),
          finalDelivery === "none"
            ? L("sin buzón", "no inbox")
            : mode === "mcp"
              ? "MCP / CLI"
              : finalDelivery,
        );
      }
      // S2S-108: con el rol nuevo recibe las tareas sin empezar que ahora cubre (o las cede si lo pierde)
      const moved = saved?.reassigned ?? [];
      if (moved.length) {
        const list = moved
          .map((t) => `${t.code || `#${t.id}`} → ${t.agent}`)
          .join(", ");
        toast(
          L(
            `${moved.length} tarea(s) reasignada(s) por el cambio de rol`,
            `${moved.length} task(s) reassigned after the role change`,
          ),
          list,
        );
      }
      if ((mode === "auto" || mode === "mcp") && addInstr && instrFile) {
        try {
          await api.post(
            `/api/agents/config/${encodeURIComponent(saved.name)}/instructions`,
            { action: "install", confirm: true },
          );
          toast(L("Indicaciones añadidas", "Instructions added"), instrFile);
        } catch (ie) {
          toast(
            ie.status === 409
              ? L("Indicaciones no añadidas", "Instructions not added")
              : L(
                  "No se pudieron añadir las indicaciones",
                  "Could not add the instructions",
                ),
            ie.status === 409
              ? L(
                  `${instrFile} ya las tiene escritas a mano`,
                  `${instrFile} already has them written by hand`,
                )
              : ie.message,
            ie.status !== 409,
          );
        }
      }
      onSaved?.(saved, {
        hookInstalled: (mode === "auto" && installNow) || addInstr,
      });
      onClose();
    } catch (e2) {
      setErr({ form: e2.message });
    } finally {
      setBusy(false);
    }
  };

  const manualCmd = `ORCH_AGENT="${name.trim() || "MyAgent"}" ~/.ai-orchestrator/bin/orch inbox`;

  const deliveryOptions = [
    ...(supportsHook
      ? [
          {
            id: "auto",
            title: L("Automático (Hook / Plugin)", "Automatic (Hook / Plugin)"),
            desc: L(
              "Le llegan los mensajes automáticamente mediante su hook o plugin nativo.",
              "Messages arrive automatically via its native hook or plugin.",
            ),
          },
        ]
      : []),
    ...(supportsMcpCli
      ? [
          {
            id: "mcp",
            title: "MCP / CLI",
            desc: L(
              "No requiere hook: se comunica con Spec2Ship mediante el servidor MCP y/o su CLI directa.",
              "No hook needed: communicates with Spec2Ship via the MCP server and/or its direct CLI.",
            ),
          },
        ]
      : []),
    {
      id: "manual",
      title: "Manual",
      desc: L(
        "Le pides que revise su buzón cuando quieras con orch inbox.",
        "Ask it to check its inbox whenever you want with orch inbox.",
      ),
    },
    {
      id: "none",
      title: L("Sin buzón", "No inbox"),
      desc: L(
        "No recibe mensajes. Solo aparece en el tablero y filtros.",
        "Does not receive messages. Only appears on the board and filters.",
      ),
    },
  ];

  return (
    <Modal
      title={
        editing
          ? L(`Editar ${agent.name}`, `Edit ${agent.name}`)
          : L("Añadir agente", "Add agent")
      }
      kicker={L("Agentes", "Agents")}
      onClose={onClose}
      width={600}
      footer={
        <>
          <span style={{ marginLeft: "auto" }} />
          <Btn type="button" onClick={onClose}>
            {L("Cancelar", "Cancel")}
          </Btn>
          <Btn primary type="submit" form="agent-modal-form" loading={busy}>
            {editing
              ? L("Guardar cambios", "Save changes")
              : L("Añadir agente", "Add agent")}
          </Btn>
        </>
      }
    >
      <form
        id="agent-modal-form"
        onSubmit={save}
        style={{ display: "flex", flexDirection: "column", gap: 14 }}
      >
        {!editing && (
          <div style={{ display: "flex", flexDirection: "column", gap: 6 }}>
            <span style={{ fontSize: 12, fontWeight: 500 }}>
              {L("Agente", "Agent")}
            </span>
            <div style={{ display: "flex", gap: 6, flexWrap: "wrap" }}>
              {[
                ...catalog,
                {
                  id: "custom",
                  name: L("Personalizado", "Custom"),
                  color: "#8B93A1",
                  deliveryId: null,
                  supportsHook: false,
                },
              ].map((p) => {
                const on = selProfileId === p.id;
                const cliAvail = Boolean(runnerDefaults[p.name]?.available);
                return (
                  <button
                    key={p.id}
                    type="button"
                    onClick={() => pickProfile(p)}
                    title={
                      cliAvail
                        ? L("CLI detectado en este equipo", "CLI detected on this machine")
                        : undefined
                    }
                    style={{
                      display: "inline-flex",
                      alignItems: "center",
                      gap: 6,
                      padding: "5px 10px",
                      borderRadius: 999,
                      border: `1px solid ${on ? "var(--acc)" : "var(--line)"}`,
                      background: on ? "rgba(124,124,240,.14)" : "var(--bg)",
                      color: on ? "var(--fg)" : "var(--muted)",
                      fontSize: 12,
                    }}
                  >
                    <span
                      style={{
                        width: 7,
                        height: 7,
                        borderRadius: "50%",
                        background: p.color,
                      }}
                    />
                    {p.name}
                    {cliAvail && (
                      <span
                        style={{
                          width: 5,
                          height: 5,
                          borderRadius: "50%",
                          background: "#2FB67C",
                        }}
                      />
                    )}
                  </button>
                );
              })}
            </div>
          </div>
        )}

        <div
          style={{
            display: "grid",
            gridTemplateColumns: "repeat(auto-fit, minmax(220px, 1fr))",
            gap: 12,
          }}
        >
          <Field label={L("Nombre", "Name")} error={err.name}>
            <input
              value={name}
              disabled={editing}
              onChange={(e) => setName(e.target.value)}
              placeholder={L("p. ej. Claude Code", "e.g. Claude Code")}
              style={{ ...inputStyle, opacity: editing ? 0.65 : 1 }}
            />
          </Field>
          <Field label={L("Roles (seleccionar)", "Roles (select)")}>
            <div style={{ display: "flex", flexWrap: "wrap", gap: 6, padding: 4 }}>
              {roleCatalog.map((r) => {
                const on = roles.includes(r.id);
                return (
                  <button
                    key={r.id}
                    type="button"
                    aria-pressed={on}
                    onClick={() =>
                      setRoles(on ? roles.filter((x) => x !== r.id) : [...roles, r.id])
                    }
                    style={{
                      display: "inline-flex",
                      alignItems: "center",
                      gap: 5,
                      padding: "3px 8px",
                      borderRadius: 999,
                      border: `1px solid ${on ? "var(--acc)" : "var(--line)"}`,
                      background: on ? "rgba(124,124,240,.14)" : "var(--bg)",
                      color: on ? "var(--fg)" : "var(--muted)",
                      fontSize: 11.5,
                    }}
                  >
                    {en ? r.name_en || r.name_es : r.name_es || r.name_en}
                  </button>
                );
              })}
              {roles.length === 0 && (
                <span style={{ fontSize: 11, color: "var(--muted)", fontStyle: "italic" }}>
                  {L("Sin roles definidos", "No roles defined")}
                </span>
              )}
            </div>
          </Field>
        </div>

        <button
          type="button"
          onClick={() => setManageRoles(true)}
          style={{
            textAlign: "left",
            padding: "6px 10px",
            borderRadius: 7,
            border: "1px solid var(--line)",
            background: "transparent",
            color: "var(--muted)",
            fontSize: 11.5,
            cursor: "pointer",
            width: "fit-content",
          }}
        >
          {L("Gestionar roles del catálogo", "Manage role catalog")}
        </button>

        <div style={{ display: "flex", flexDirection: "column", gap: 6 }}>
          <span style={{ fontSize: 12, fontWeight: 500 }}>
            {L("Color", "Color")}
          </span>
          <div style={{ display: "flex", gap: 8, flexWrap: "wrap" }}>
            {AGENT_COLORS.map((c) => {
              const on = color.toLowerCase() === c.toLowerCase();
              return (
                <button
                  key={c}
                  type="button"
                  aria-label={`Color ${c}`}
                  aria-pressed={on}
                  onClick={() => setColor(c)}
                  style={{
                    width: 24,
                    height: 24,
                    borderRadius: "50%",
                    background: c,
                    boxShadow: on
                      ? `0 0 0 2px var(--card), 0 0 0 4px ${c}`
                      : "none",
                  }}
                />
              );
            })}
          </div>
        </div>

        <div style={{ display: "flex", flexDirection: "column", gap: 8 }}>
          <span style={{ fontSize: 12, fontWeight: 500 }}>
            {L(
              "¿Cómo se comunica con Spec2Ship?",
              "How does it communicate with Spec2Ship?",
            )}
          </span>
          {deliveryOptions.map((opt) => {
            const on = mode === opt.id;
            return (
              <button
                key={opt.id}
                type="button"
                onClick={() => setMode(opt.id)}
                style={{
                  textAlign: "left",
                  padding: "10px 12px",
                  borderRadius: 9,
                  border: `1px solid ${on ? "var(--acc)" : "var(--line)"}`,
                  background: on ? "rgba(124,124,240,.08)" : "var(--bg)",
                  display: "flex",
                  alignItems: "flex-start",
                  gap: 10,
                }}
              >
                <span
                  style={{
                    width: 16,
                    height: 16,
                    borderRadius: "50%",
                    border: `2px solid ${on ? "var(--acc)" : "var(--subtle)"}`,
                    display: "grid",
                    placeItems: "center",
                    marginTop: 2,
                    flex: "none",
                  }}
                >
                  {on && (
                    <span
                      style={{
                        width: 8,
                        height: 8,
                        borderRadius: "50%",
                        background: "var(--acc)",
                      }}
                    />
                  )}
                </span>
                <span
                  style={{ display: "flex", flexDirection: "column", gap: 2 }}
                >
                  <span style={{ fontWeight: 500 }}>{opt.title}</span>
                  <span style={{ fontSize: 12, color: "var(--muted)" }}>
                    {opt.desc}
                  </span>
                </span>
              </button>
            );
          })}
        </div>

        {mode === "auto" && hookFile && (
          <div
            style={{
              padding: "10px 12px",
              borderRadius: 9,
              border: "1px solid var(--line)",
              background: "var(--bg)",
              display: "flex",
              flexDirection: "column",
              gap: 8,
            }}
          >
            <div
              style={{
                display: "flex",
                alignItems: "center",
                gap: 8,
                flexWrap: "wrap",
                fontSize: 12,
              }}
            >
              <span style={{ color: "var(--muted)" }}>
                {L("Archivo que se modifica:", "File to modify:")}
              </span>
              <span className="mono">{hookFile}</span>
              {editing && onOpenHook && (
                <button
                  type="button"
                  className="hv"
                  onClick={() => onOpenHook(agent.name, "install")}
                  style={{
                    marginLeft: "auto",
                    padding: "3px 8px",
                    borderRadius: 6,
                    border: "1px solid var(--line)",
                    color: "var(--acc)",
                    fontSize: 11.5,
                  }}
                >
                  {L("Ver qué se añadirá", "Preview changes")}
                </button>
              )}
            </div>
            <label
              style={{
                display: "flex",
                alignItems: "center",
                gap: 8,
                fontSize: 12,
                cursor: "pointer",
              }}
            >
              <input
                type="checkbox"
                checked={installNow}
                onChange={(e) => setInstallNow(e.target.checked)}
                style={{ accentColor: "var(--acc)" }}
              />
              <span>
                {L(
                  "Instalar ahora (doy permiso para modificar este archivo; se guarda copia ",
                  "Install now (I allow modifying this file; a backup is saved as ",
                )}
                <span className="mono">.orch-bak</span>)
              </span>
            </label>
            {instrFile && (
              <label
                style={{
                  display: "flex",
                  alignItems: "center",
                  gap: 8,
                  fontSize: 12,
                  cursor: "pointer",
                }}
              >
                <input
                  type="checkbox"
                  checked={addInstr}
                  onChange={(e) => setAddInstr(e.target.checked)}
                  style={{ accentColor: "var(--acc)" }}
                />
                <span>
                  {L(
                    "Añadir también las indicaciones de Spec2Ship en ",
                    "Also add Spec2Ship instructions to ",
                  )}
                  <span className="mono">{instrFile}</span>
                  {L(
                    " (dónde están las reglas y cómo informar)",
                    " (where the rules are and how to report)",
                  )}
                </span>
              </label>
            )}
          </div>
        )}

        {mode === "mcp" && (
          <div
            style={{
              padding: "10px 12px",
              borderRadius: 9,
              border: "1px solid rgba(76,141,255,.35)",
              background: "rgba(76,141,255,.06)",
              display: "flex",
              flexDirection: "column",
              gap: 8,
              fontSize: 12,
            }}
          >
            <div style={{ color: "var(--fg)", lineHeight: 1.45 }}>
              {L(
                "Este agente no usa hooks de buzón: consulta y responde a Spec2Ship mediante el servidor MCP (spec2ship-memory-graph) y/o su CLI.",
                "This agent does not use inbox hooks: it queries and replies to Spec2Ship via the MCP server (spec2ship-memory-graph) and/or its CLI.",
              )}
            </div>
            {instrFile && (
              <label
                style={{
                  display: "flex",
                  alignItems: "center",
                  gap: 8,
                  fontSize: 12,
                  cursor: "pointer",
                }}
              >
                <input
                  type="checkbox"
                  checked={addInstr}
                  onChange={(e) => setAddInstr(e.target.checked)}
                  style={{ accentColor: "var(--acc)" }}
                />
                <span>
                  {L(
                    "Añadir también las indicaciones de Spec2Ship en ",
                    "Also add Spec2Ship instructions to ",
                  )}
                  <span className="mono">{instrFile}</span>
                </span>
              </label>
            )}
          </div>
        )}

        {runnerInfo && mode !== "none" && (
          <div
            style={{
              padding: "10px 12px",
              borderRadius: 9,
              border: "1px solid var(--line)",
              background: "var(--bg)",
              display: "flex",
              flexDirection: "column",
              gap: 6,
              fontSize: 12,
            }}
          >
            <div style={{ display: "flex", alignItems: "center", gap: 8, flexWrap: "wrap" }}>
              <span style={{ fontWeight: 500 }}>
                {L("Ejecutor CLI (respuesta automática en chat)", "CLI runner (auto-reply in chat)")}
              </span>
              <span
                className="mono"
                style={{
                  marginLeft: "auto",
                  fontSize: 10.5,
                  padding: "2px 7px",
                  borderRadius: 999,
                  background: runnerInfo.available ? "rgba(47,182,124,.14)" : "var(--elev)",
                  color: runnerInfo.available ? "#2FB67C" : "var(--muted)",
                }}
              >
                {runnerInfo.available
                  ? L(`CLI «${runnerInfo.binary}» disponible`, `CLI “${runnerInfo.binary}” available`)
                  : L(`CLI «${runnerInfo.binary}» no detectado`, `CLI “${runnerInfo.binary}” not found`)}
              </span>
            </div>
            <div className="mono" style={{ fontSize: 11, color: "var(--muted)", overflowWrap: "anywhere" }}>
              {(runnerInfo.command || []).join(" ")}
            </div>
            <div style={{ fontSize: 11.5, color: "var(--muted)" }}>
              {L(
                "Activa o desactiva la autoejecución por proyecto en Ajustes › Configurar agentes.",
                "Enable or disable auto-execution per project in Settings › Configure agents.",
              )}
            </div>
          </div>
        )}

        {mode === "manual" && (
          <div
            style={{
              padding: "9px 12px",
              borderRadius: 9,
              border: "1px solid var(--line)",
              background: "var(--bg)",
              display: "flex",
              alignItems: "center",
              gap: 8,
            }}
          >
            <span
              className="mono trunc"
              style={{ fontSize: 11.5, color: "var(--muted)", flex: 1 }}
            >
              {manualCmd}
            </span>
            <button
              type="button"
              className="hv"
              onClick={() => {
                try {
                  navigator.clipboard.writeText(manualCmd);
                } catch {
                  /* */
                }
                toast(
                  L("Comando copiado", "Command copied"),
                  L("portapapeles", "clipboard"),
                );
              }}
              style={{
                padding: "3px 8px",
                borderRadius: 5,
                border: "1px solid var(--line)",
                fontSize: 11.5,
              }}
            >
              {L("Copiar", "Copy")}
            </button>
          </div>
        )}

        {err.form && (
          <div
            role="alert"
            style={{
              padding: "8px 10px",
              borderRadius: 8,
              border: "1px solid rgba(240,82,82,.45)",
              background: "rgba(240,82,82,.08)",
              color: "#F05252",
              fontSize: 12,
            }}
          >
            {err.form}
          </div>
        )}
      </form>
      {manageRoles && (
        <RoleManagerModal
          catalog={roleCatalog}
          onClose={() => setManageRoles(false)}
          onReload={() => api.get("/api/agents/roles").then((d) => setRoleCatalog(Array.isArray(d) ? d : d?.roles ?? []))}
        />
      )}
    </Modal>
  );
}

/** Modal para crear/editar/eliminar roles del catálogo. */
export function RoleManagerModal({
  catalog,
  onClose,
  onReload,
}) {
  const { en, L } = useT();
  const [roles, setRoles] = useState(Array.isArray(catalog) ? catalog : []);
  const [draftId, setDraftId] = useState("");
  const [draftEs, setDraftEs] = useState("");
  const [draftEn, setDraftEn] = useState("");
  const [draftDesc, setDraftDesc] = useState("");
  const [editingId, setEditingId] = useState(null);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState("");

  const saveRole = async (id) => {
    setErr("");
    if (!draftId.trim() || !draftEs.trim() || !draftEn.trim()) {
      setErr(L("Completa id, nombre ES y nombre EN", "Fill id, ES name and EN name"));
      return;
    }
    const rid = id ? editingId : draftId.trim().toLowerCase();
    const body = { id: rid, name_es: draftEs.trim(), name_en: draftEn.trim(), description: draftDesc.trim() };
    try {
      setBusy(true);
      if (id) {
        await api.put(`/api/agents/roles/${encodeURIComponent(rid)}`, body);
      } else {
        await api.post("/api/agents/roles", body);
      }
      setDraftId(""); setDraftEs(""); setDraftEn(""); setDraftDesc("");
      setEditingId(null);
      const data = await api.get("/api/agents/roles");
      const list = Array.isArray(data) ? data : data?.roles ?? [];
      setRoles(list);
      onReload?.();
    } catch (e) {
      setErr(e.message);
    } finally { setBusy(false); }
  };

  const deleteRole = async (rid) => {
    if (!window.confirm(L(`¿Borrar el role «${rid}»?`, `Delete role “${rid}”?`))) return;
    try {
      setBusy(true);
      await api.del(`/api/agents/roles/${encodeURIComponent(rid)}`);
      const data = await api.get("/api/agents/roles");
      const list = Array.isArray(data) ? data : data?.roles ?? [];
      setRoles(list);
      onReload?.();
    } catch (e) {
      setErr(e.message === "409" ? L("El role está en uso y no se puede borrar", "Role is in use and cannot be deleted") : e.message);
    } finally { setBusy(false); }
  };

  const startEdit = (r) => {
    setEditingId(r.id);
    setDraftId(r.id);
    setDraftEs(r.name_es);
    setDraftEn(r.name_en);
    setDraftDesc(r.description || "");
  };

  const cancelEdit = () => {
    setEditingId(null);
    setDraftId(""); setDraftEs(""); setDraftEn(""); setDraftDesc("");
  };

  return (
    <Modal
      title={L("Gestionar roles", "Manage roles")}
      kicker={L("Catálogo de roles", "Role catalog")}
      onClose={onClose}
      width={700}
    >
      <div style={{ display: "flex", flexDirection: "column", gap: 14 }}>
        <div style={{ border: "1px solid var(--line)", borderRadius: 8, padding: 12, background: "var(--bg)" }}>
          <span style={{ fontSize: 12, fontWeight: 600, display: "block", marginBottom: 6 }}>
            {L("Añadir / editar role", "Add / edit role")}
          </span>
          <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr 1fr 1fr", gap: 8 }}>
            <input
              value={draftId}
              onChange={(e) => setDraftId(e.target.value)}
              placeholder={L("id (ej. analyst)", "id (e.g. analyst)")}
              style={{ ...inputStyle, fontSize: 11.5 }}
            />
            <input
              value={draftEs}
              onChange={(e) => setDraftEs(e.target.value)}
              placeholder={L("Nombre ES", "Name ES")}
              style={{ ...inputStyle, fontSize: 11.5 }}
            />
            <input
              value={draftEn}
              onChange={(e) => setDraftEn(e.target.value)}
              placeholder={L("Nombre EN", "Name EN")}
              style={{ ...inputStyle, fontSize: 11.5 }}
            />
            <input
              value={draftDesc}
              onChange={(e) => setDraftDesc(e.target.value)}
              placeholder={L("Descripción", "Description")}
              style={{ ...inputStyle, fontSize: 11.5 }}
            />
          </div>
          <div style={{ display: "flex", gap: 8, marginTop: 8 }}>
            <Btn primary type="button" loading={busy} onClick={() => saveRole(editingId)} disabled={busy}>
              {editingId ? L("Guardar cambios", "Save changes") : L("Añadir", "Add")}
            </Btn>
            {editingId && (
              <Btn type="button" onClick={cancelEdit} style={{ fontSize: 12 }}>
                {L("Cancelar", "Cancel")}
              </Btn>
            )}
          </div>
          {err && (
            <div style={{ marginTop: 6, fontSize: 12, color: "#F05252" }}>{err}</div>
          )}
        </div>

        <div style={{ border: "1px solid var(--line)", borderRadius: 8, padding: 12, background: "var(--bg)" }}>
          <span style={{ fontSize: 12, fontWeight: 600, display: "block", marginBottom: 8 }}>
            {L("Roles existentes", "Existing roles")}
          </span>
          <div style={{ display: "flex", flexDirection: "column", gap: 4, maxHeight: 300, overflowY: "auto" }}>
            {roles.map((r) => {
              const builtin = r.builtin;
              return (
                <div
                  key={r.id}
                  style={{
                    display: "flex", alignItems: "center", justifyContent: "space-between",
                    gap: 8, padding: "6px 8px", borderRadius: 6,
                    background: builtin ? "rgba(124,124,240,.06)" : "transparent",
                    border: `1px solid ${builtin ? "rgba(124,124,240,.25)" : "var(--line)"}`,
                  }}
                >
                  <div style={{ flex: 1, minWidth: 0 }}>
                    <span style={{ fontWeight: 600, fontSize: 12.5 }}>
                      {en ? r.name_en || r.name_es : r.name_es || r.name_en}
                    </span>
                    <span className="mono" style={{ fontSize: 10, color: "var(--muted)", marginLeft: 6 }}>
                      [{r.id}]
                    </span>
                    {r.description && (
                      <span style={{ fontSize: 11, color: "var(--muted)", marginLeft: 6 }}>{r.description}</span>
                    )}
                    {builtin && (
                      <span style={{ fontSize: 9.5, color: "#A5A5F5", background: "rgba(165,165,245,.15)", padding: "1px 5px", borderRadius: 4, marginLeft: 6 }}>
                        {L("builtin", "builtin")}
                      </span>
                    )}
                  </div>
                  <div style={{ display: "flex", gap: 5 }}>
                    {!builtin && (
                      <Btn type="button" size="small" onClick={() => startEdit(r)} style={{ fontSize: 11, padding: "3px 8px" }}>
                        {L("Editar", "Edit")}
                      </Btn>
                    )}
                    {!builtin && (
                      <Btn danger type="button" size="small" onClick={() => deleteRole(r.id)} style={{ fontSize: 11, padding: "3px 8px" }}>
                        {L("Borrar", "Delete")}
                      </Btn>
                    )}
                  </div>
                </div>
              );
            })}
            {roles.length === 0 && (
              <span style={{ fontSize: 11.5, color: "var(--muted)", fontStyle: "italic", padding: "8px 0" }}>
                {L("Sin roles", "No roles")}
              </span>
            )}
          </div>
        </div>
      </div>
      <div style={{ display: "flex", justifyContent: "flex-end", marginTop: 8 }}>
        <Btn type="button" onClick={onClose}>
          {L("Listo", "Done")}
        </Btn>
      </div>
    </Modal>
  );
}

/** Modal «Ver qué se añadirá / Retirar» con diff real + backup .orch-bak.
 *  kind='hook': entrega automática del buzón · kind='instructions': indicaciones en el archivo global del agente. */
export function HookPreviewModal({
  agentName,
  action = "install",
  kind = "hook",
  onClose,
  onApplied,
  initialPlan = null,
}) {
  const { L } = useT();
  const toast = useToast();
  const [plan, setPlan] = useState(initialPlan);
  const [err, setErr] = useState("");
  const [allowed, setAllowed] = useState(false);
  const [busy, setBusy] = useState(false);
  const [done, setDone] = useState(false);
  const [force, setForce] = useState(false);
  const isInstr = kind === "instructions";
  const url = `/api/agents/config/${encodeURIComponent(agentName)}/${isInstr ? "instructions" : "hook"}`;
  const what = isInstr
    ? L("Indicaciones de Spec2Ship", "Spec2Ship instructions")
    : L("Entrega automática", "Automatic delivery");
  const removeLabel = isInstr
    ? L(
        "Retirar indicaciones de Spec2Ship",
        "Remove Spec2Ship instructions",
      )
    : L("Retirar entrega automática", "Remove automatic delivery");

  useEffect(() => {
    if (initialPlan) return undefined;
    let alive = true;
    api
      .get(`${url}?action=${action}`)
      .then((d) => {
        if (alive) setPlan(d);
      })
      .catch((e) => {
        if (alive) setErr(e.message);
      });
    return () => {
      alive = false;
    };
  }, [url, action, initialPlan]);

  const lines = useMemo(
    () => (plan ? diffLines(plan.old_content ?? "", plan.content ?? "") : []),
    [plan],
  );
  const isRemove = action === "uninstall";
  const manual = isInstr && !isRemove && plan?.status === "manual";

  const apply = async () => {
    if (!allowed || busy || (manual && !force)) return;
    setBusy(true);
    try {
      const r = await api.post(url, {
        action,
        confirm: true,
        ...(isInstr ? { force } : {}),
      });
      setDone(true);
      const msg = isInstr
        ? isRemove
          ? L("Indicaciones retiradas", "Instructions removed")
          : L("Indicaciones añadidas", "Instructions added")
        : isRemove
          ? L("Entrega automática retirada", "Automatic delivery removed")
          : L("Entrega automática instalada", "Automatic delivery installed");
      toast(msg, home(r.file));
      onApplied?.(r);
    } catch (e) {
      setErr(e.message);
    } finally {
      setBusy(false);
    }
  };

  return (
    <Modal
      title={`${isRemove ? removeLabel : what} · ${agentName}`}
      kicker={
        isRemove ? removeLabel : L("Vista previa del archivo", "File preview")
      }
      onClose={onClose}
      width={680}
      footer={
        done ? (
          <>
            <span style={{ color: "#2FB67C", fontWeight: 500 }}>
              ✓ {isRemove ? L("Retirado", "Removed") : L("Hecho", "Done")}
            </span>
            <span style={{ marginLeft: "auto" }} />
            <Btn primary type="button" onClick={onClose}>
              {L("Listo", "Done")}
            </Btn>
          </>
        ) : (
          <>
            <span style={{ marginLeft: "auto" }} />
            <Btn type="button" onClick={onClose}>
              {L("Cancelar", "Cancel")}
            </Btn>
            {isRemove ? (
              <Btn
                danger
                type="button"
                disabled={!allowed || !plan}
                loading={busy}
                onClick={apply}
              >
                {removeLabel}
              </Btn>
            ) : (
              <Btn
                primary
                type="button"
                disabled={!allowed || !plan || (manual && !force)}
                loading={busy}
                onClick={apply}
              >
                {plan?.changes === false
                  ? L("Ya está (volver a aplicar)", "Already there (reapply)")
                  : isInstr
                    ? L("Añadir", "Add")
                    : L("Instalar", "Install")}
              </Btn>
            )}
          </>
        )
      }
    >
      {err && (
        <div
          role="alert"
          style={{
            padding: "9px 12px",
            borderRadius: 8,
            border: "1px solid rgba(240,82,82,.45)",
            background: "rgba(240,82,82,.08)",
            color: "#F05252",
            fontSize: 12,
          }}
        >
          {err}
        </div>
      )}
      {!plan && !err && <div className="skel" style={{ height: 180 }} />}
      {plan && (
        <>
          <div style={{ display: "flex", flexDirection: "column", gap: 4 }}>
            <div style={{ fontSize: 12.5 }}>
              {L("Archivo", "File")}{" "}
              <span
                className="mono"
                style={{
                  padding: "2px 6px",
                  borderRadius: 5,
                  background: "var(--elev)",
                }}
              >
                {home(plan.file)}
              </span>
            </div>
            <div style={{ fontSize: 12, color: "var(--muted)" }}>
              {isRemove
                ? L(
                    "Así quedará el archivo sin lo que añadió Spec2Ship:",
                    "Here is the file without what Spec2Ship added:",
                  )
                : L(
                    "Así quedará el archivo. Las líneas nuevas están resaltadas:",
                    "Here is the resulting file. New lines are highlighted:",
                  )}
            </div>
          </div>

          {isInstr && !isRemove && (
            <InfoNote compact tone={manual ? "warn" : "info"}>
              {manual
                ? L(
                    "Este archivo ya tiene indicaciones de Spec2Ship escritas a mano, así que no hace falta añadirlas. Añádelas solo si quieres sustituirlas por las de Spec2Ship (después borra las tuyas).",
                    "This file already has Spec2Ship instructions written by hand, so you do not need to add them. Add them only if you want to replace yours (then delete your own).",
                  )
                : L(
                    "Le dice al agente dónde están las reglas, las skills y cómo informar a Spec2Ship. El resto del archivo no se toca.",
                    "Tells the agent where the rules and skills are and how to report to Spec2Ship. The rest of the file is not touched.",
                  )}
            </InfoNote>
          )}

          <div
            className="mono"
            style={{
              border: "1px solid var(--line)",
              borderRadius: 9,
              background: "var(--bg)",
              maxHeight: 280,
              overflow: "auto",
              fontSize: 11.5,
              lineHeight: 1.65,
            }}
          >
            {lines.map((ln, idx) => (
              <div
                key={idx}
                style={{
                  padding: "0 12px",
                  whiteSpace: "pre",
                  background:
                    ln.kind === "add"
                      ? "rgba(47,182,124,.12)"
                      : ln.kind === "del"
                        ? "rgba(240,82,82,.12)"
                        : "transparent",
                  color:
                    ln.kind === "add"
                      ? "#2FB67C"
                      : ln.kind === "del"
                        ? "#F05252"
                        : "var(--muted)",
                }}
              >
                {ln.kind === "add" ? "+ " : ln.kind === "del" ? "− " : "  "}
                {ln.text}
              </div>
            ))}
          </div>

          <div
            style={{
              padding: "9px 12px",
              borderRadius: 8,
              border: "1px solid var(--line)",
              background: "var(--elev)",
              fontSize: 12,
              color: "var(--muted)",
            }}
          >
            {L(
              "Antes de cambiar nada se guarda una copia:",
              "Before changing anything, a backup is saved:",
            )}{" "}
            <span className="mono" style={{ color: "var(--fg)" }}>
              {home(plan.backup || `${plan.file}.orch-bak`)}
            </span>
            .{" "}
            {L(
              "Tus otros ajustes se conservan.",
              "Your other settings are preserved.",
            )}
          </div>

          {!done && (
            <label
              style={{
                display: "flex",
                alignItems: "center",
                gap: 8,
                fontSize: 12.5,
                cursor: "pointer",
              }}
            >
              <input
                type="checkbox"
                checked={allowed}
                onChange={(e) => setAllowed(e.target.checked)}
                style={{ accentColor: "var(--acc)", width: 15, height: 15 }}
              />
              <span>
                {L(
                  "Doy permiso para modificar este archivo",
                  "I allow modifying this file",
                )}
              </span>
            </label>
          )}
          {!done && manual && (
            <label
              style={{
                display: "flex",
                alignItems: "center",
                gap: 8,
                fontSize: 12.5,
                cursor: "pointer",
              }}
            >
              <input
                type="checkbox"
                checked={force}
                onChange={(e) => setForce(e.target.checked)}
                style={{ accentColor: "var(--acc)", width: 15, height: 15 }}
              />
              <span>{L("Añadirlas igualmente", "Add them anyway")}</span>
            </label>
          )}
        </>
      )}
    </Modal>
  );
}
