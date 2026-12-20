import { useEffect, useState } from "react";
import { api } from "@/core/api";
import { useData, useToast } from "@/core/live";
import { useConfirm } from "@/shared/components/Confirm";
import { useT } from "@/core/i18n";
import Icon, { PlayIcon } from "@/shared/components/Icons";
import { Btn, GlassTabs } from "@/shared/components/Form";
import {
  ErrorLine,
  IntegrationLogo,
  ResultConsole,
} from "@/shared/components/Shared";
import McpForm from "@/features/integrations/components/McpForm";
import ImportAgentMcpsModal from "@/features/integrations/components/ImportAgentMcpsModal";
import ConnectorAccessPanel from "@/features/integrations/components/ConnectorAccessPanel";
import InfoNote from "@/shared/components/InfoNote";
import { OpenApiForm, OpenApiPanel, sourceOf } from "@/features/integrations/components/OpenApi";
import ModuleTemplates from "@/features/rules-skills/components/ModuleTemplates";
import {
  isInstalledInAgent,
  normalizeAgentNames,
} from "@/features/integrations/utils/mcpAgents";

const GRID = "140px minmax(260px, 1fr) 110px 116px";
const isScript = (s) => s.type === "external-script";
const isContract = (s) => s.type === "openapi";
const kindOf = (s) =>
  isScript(s) ? "script" : isContract(s) ? "openapi" : "mcp";

function commandOf(s) {
  if (s.type === "stdio") return `${s.command} ${(s.args ?? []).join(" ")}`;
  if (isScript(s))
    return `${s.command} adapters/${s.script} ${(s.default_args ?? []).join(" ")}`.trim();
  if (isContract(s)) return sourceOf(s);
  return s.url ?? "—";
}
function paramsOf(s, projLabel) {
  const out = [];
  if (isContract(s))
    return [
      { name: s.project_id, req: false },
      ...(s.planned_count
        ? [{ name: `${s.planned_count} plan.`, req: false }]
        : []),
    ];
  if (s.requires?.includes("PROJECT_ROOT"))
    out.push({ name: projLabel, req: !s.project_id });
  (s.params ?? []).forEach((p) => out.push({ name: p.name, req: p.required }));
  (s.headers ?? []).forEach((h) =>
    out.push({ name: h, req: true, secret: true }),
  );
  return out;
}
function splitArgs(text) {
  return text.trim()
    ? text.match(/(?:[^\s"]+|"[^"]*")+/g).map((a) => a.replace(/^"|"$/g, ""))
    : [];
}

export default function Mcps({
  projects,
  configuredAgents = [],
  arg,
  setCrumb,
  go,
}) {
  const { L } = useT();
  const { data, error } = useData("/api/mcps", ["mcp"]);
  const { data: tpl } = useData("/api/templates", ["template"]);
  const [kind, setKind] = useState("all");
  const [open, setOpen] = useState(arg || null);
  const [running, setRunning] = useState(null);
  const [results, setResults] = useState({});
  const [inputs, setInputs] = useState({});
  const toast = useToast();
  const confirm = useConfirm();
  const [form, setForm] = useState(null);
  const [importOpen, setImportOpen] = useState(false);
  const [installingKey, setInstallingKey] = useState("");
  const agentNames = normalizeAgentNames(configuredAgents);
  const toggleInstallAgent = async (s, agentName) => {
    const key = `${s.id}:${agentName}`;
    setInstallingKey(key);
    const already = isInstalledInAgent(s.clients, agentName);
    try {
      if (already) {
        await api.del(
          `/api/mcps/${encodeURIComponent(s.id)}/install-agent/${encodeURIComponent(agentName)}`,
        );
        toast(
          L(`Retirado de ${agentName}`, `Removed from ${agentName}`),
          s.name,
        );
      } else {
        const r = await api.post(
          `/api/mcps/${encodeURIComponent(s.id)}/install-agent`,
          { agent: agentName, overwrite: true },
        );
        toast(
          L(`Instalado en ${agentName}`, `Installed in ${agentName}`),
          r.config_file || s.name,
        );
      }
    } catch (e) {
      toast(
        L("No se pudo actualizar el agente", "Could not update agent"),
        e.message,
        true,
      );
    } finally {
      setInstallingKey("");
    }
  };
  const remove = async (s) => {
    const ok = await confirm({
      always: true,
      danger: true,
      ok: L("Eliminar", "Remove"),
      title: L(
        `¿Quitar ${s.name} del registro?`,
        `Remove ${s.name} from registry?`,
      ),
      detail: L(
        "Se guarda una copia de seguridad del registro. No se borra ningún script ni configuración de los clientes.",
        "A backup of the registry is saved. No scripts or client configs are deleted.",
      ),
      prefix: "✕",
      command: s.id,
    });
    if (!ok) return;
    try {
      await api.del(`/api/mcps/${s.id}`);
      toast(
        L("Conector eliminado", "Connector removed"),
        L("copia de seguridad guardada", "backup saved"),
      );
    } catch (e) {
      toast(L("No se pudo eliminar", "Could not remove"), e.message, true);
    }
  };
  useEffect(() => {
    setCrumb(`connectors / ${kind}`);
  }, [kind, setCrumb]);
  useEffect(() => {
    if (arg) setOpen(arg);
  }, [arg]);

  const servers = data?.servers ?? [];
  const count = (k) =>
    k === "templates"
      ? (tpl?.templates?.length ?? 0)
      : servers.filter((s) => k === "all" || kindOf(s) === k).length;
  const rows = servers.filter((s) => kind === "all" || kindOf(s) === kind);
  const inp = (id) => inputs[id] ?? {};
  const setInp = (id, patch) =>
    setInputs((x) => ({ ...x, [id]: { ...inp(id), ...patch } }));

  const run = async (s) => {
    if (running) return;
    if (isContract(s)) {
      setOpen(s.id);
      return;
    } // se analiza desde su panel
    const v = inp(s.id);
    const args = splitArgs(v.args ?? "");
    const needsConfirm = (s.confirm_flags ?? []).some((f) => args.includes(f));
    setOpen(s.id);
    if (needsConfirm && !v.confirm) {
      toast(
        L("Confirma el efecto externo", "Confirm external side effect"),
        (s.confirm_flags ?? []).join(", "),
        true,
      );
      return;
    }
    const cmd = isScript(s)
      ? `${commandOf(s)}${args.length ? " " + args.join(" ") : ""}`
      : `${s.type === "stdio" ? "" : "POST "}${commandOf(s)}  # initialize + tools/list`;
    const ok = await confirm({
      title: isScript(s)
        ? L(`Ejecutar ${s.name}`, `Run ${s.name}`)
        : L(`Probar conexión con ${s.name}`, `Test connection to ${s.name}`),
      detail: isScript(s)
        ? L(
            "Se ejecutará este comando en tu equipo desde el espacio local de Spec2Ship.",
            "This command will run on your machine from the local Spec2Ship workspace.",
          )
        : L(
            "Se abre una sesión MCP y se piden sus herramientas; no se ejecuta ninguna.",
            "Opens an MCP session and lists its tools without running any.",
          ),
      command: cmd,
      warning: needsConfirm
        ? L(
            `Incluye ${(s.confirm_flags ?? []).filter((f) => args.includes(f)).join(", ")}: produce efectos en un servicio externo.`,
            `Includes ${(s.confirm_flags ?? []).filter((f) => args.includes(f)).join(", ")}: produces effects on an external service.`,
          )
        : null,
      danger: needsConfirm,
    });
    if (!ok) return;
    setRunning(s.id);
    try {
      const r = await api.post(`/api/mcps/${s.id}/run`, {
        args,
        confirm: !!v.confirm,
        project_id: v.project || s.project_id || null,
        timeout: 120,
      });
      setResults((x) => ({ ...x, [s.id]: r }));
      toast(
        r.ok
          ? L(
              `${s.name} respondió correctamente`,
              `${s.name} responded successfully`,
            )
          : L(`${s.name} falló`, `${s.name} failed`),
        r.exit_code != null
          ? `exit ${r.exit_code} · ${r.duration_ms} ms`
          : `${r.duration_ms ?? ""} ms`,
        !r.ok,
      );
    } catch (e) {
      setResults((x) => ({ ...x, [s.id]: { ok: false, stderr: e.message } }));
      toast(L(`${s.name} falló`, `${s.name} failed`), e.message, true);
    } finally {
      setRunning(null);
    }
  };

  const projTag = L("PROYECTO", "PROJECT");

  return (
    <section
      className="fill-view"
      style={{ display: "flex", flexDirection: "column", minHeight: 0 }}
    >
      <div
        style={{
          flex: "none",
          padding: "16px 20px 12px",
          display: "flex",
          alignItems: "center",
          gap: 10,
          flexWrap: "wrap",
        }}
      >
        <GlassTabs
          value={kind}
          onChange={setKind}
          label={L("Filtrar conectores", "Filter connectors")}
          options={[
            { id: "all", label: L("Todos", "All"), count: count("all") },
            {
              id: "mcp",
              label: L("MCP nativo", "Native MCP"),
              count: count("mcp"),
            },
            {
              id: "openapi",
              label: L("Contrato OpenAPI", "OpenAPI contract"),
              count: count("openapi"),
            },
            {
              id: "script",
              label: L("Script externo", "External script"),
              count: count("script"),
            },
            {
              id: "templates",
              label: L("Plantillas de módulo", "Module templates"),
              count: count("templates"),
            },
          ]}
        />
        <span style={{ marginLeft: "auto" }} />
        <button
          type="button"
          className="hv"
          onClick={() => setImportOpen(true)}
          style={{
            display: "inline-flex",
            alignItems: "center",
            gap: 6,
            padding: "6px 11px",
            borderRadius: 7,
            border: "1px solid var(--line)",
            fontSize: 12,
          }}
        >
          <Icon name="plug" size={13} stroke={2} />
          {L("Importar desde agente", "Import from agent")}
        </button>
        <button
          className="btnp"
          onClick={() => setForm({})}
          style={{
            display: "inline-flex",
            alignItems: "center",
            gap: 6,
            padding: "6px 12px",
            borderRadius: 7,
            background: "var(--acc)",
            color: "var(--accfg)",
            fontWeight: 500,
            fontSize: 12.5,
          }}
        >
          <Icon name="plus" size={13} stroke={2.2} />
          {L("Conector", "Connector")}
        </button>
      </div>
      <div
        style={{
          flex: 1,
          minHeight: 0,
          overflowY: "auto",
          padding: "0 20px 16px",
          display: "flex",
          flexDirection: "column",
          gap: 14,
        }}
      >
        {importOpen && (
          <ImportAgentMcpsModal onClose={() => setImportOpen(false)} />
        )}
        {form && (form.openapi || isContract(form.server ?? {})) ? (
          <OpenApiForm
            server={form.server}
            projects={projects}
            agents={configuredAgents.map((a) => a.name)}
            onClose={() => setForm(null)}
          />
        ) : (
          form && (
            <McpForm
              server={form.server}
              onClose={() => setForm(null)}
              onOpenApi={() => setForm({ openapi: true })}
            />
          )
        )}
        {error && <ErrorLine text={error} />}
        {kind === "templates" ? (
          tpl && !(tpl.templates ?? []).length ? (
            <EmptyConnectors
              kind="templates"
              total={servers.length}
              onReset={() => setKind("all")}
              onNew={() => setForm({})}
              onNewOpenApi={() => setForm({ openapi: true })}
            />
          ) : (
            <ModuleTemplates
              templates={tpl?.templates ?? []}
              dir={tpl?.dir}
              projects={projects}
            />
          )
        ) : data && !rows.length ? (
          <EmptyConnectors
            kind={kind}
            total={servers.length}
            onReset={() => setKind("all")}
            onNew={() => setForm({})}
            onNewOpenApi={() => setForm({ openapi: true })}
          />
        ) : (
          <div
            style={{
              flex: "none",
              overflowX: "auto",
              overscrollBehaviorY: "auto",
              border: "1px solid var(--line)",
              borderRadius: 10,
              background: "var(--card)",
            }}
          >
            <div style={{ minWidth: 640 }}>
              <div
                className="mono"
                style={{
                  display: "grid",
                  gridTemplateColumns: GRID,
                  gap: 14,
                  padding: "9px 16px",
                  fontSize: 10.5,
                  letterSpacing: ".05em",
                  textTransform: "uppercase",
                  color: "var(--muted)",
                  borderBottom: "1px solid var(--line)",
                }}
              >
                <span>{L("Tipo", "Type")}</span>
                <span>{L("Nombre", "Name")}</span>
                <span>{L("Estado", "Status")}</span>
                <span />
              </div>
              {!data &&
                Array.from({ length: 6 }).map((_, i) => (
                  <div
                    key={i}
                    className="skel"
                    style={{ height: 40, margin: 10 }}
                  />
                ))}
              {rows.map((s) => {
                const script = isScript(s);
                const ok = s.status === "active";
                const params = paramsOf(s, projTag);
                const r = results[s.id];
                const isRunning = running === s.id;
                const v = inp(s.id);
                const args = splitArgs(v.args ?? "");
                const confirmFlags = (s.confirm_flags ?? []).filter((f) =>
                  args.includes(f),
                );
                const cmdLine = script
                  ? `${commandOf(s)}${args.length ? " " + args.join(" ") : ""}`
                  : commandOf(s);
                return (
                  <div
                    key={s.id}
                    style={{ borderBottom: "1px solid var(--line)" }}
                  >
                    <div
                      style={{
                        display: "grid",
                        gridTemplateColumns: GRID,
                        gap: 14,
                        padding: "12px 16px",
                        alignItems: "center",
                      }}
                    >
                      {isContract(s) ? (
                        <span
                          className="mono"
                          style={{
                            display: "inline-flex",
                            alignItems: "center",
                            justifyContent: "center",
                            gap: 6,
                            fontSize: 10.5,
                            padding: "3px 8px",
                            borderRadius: 5,
                            width: 92,
                            background: "rgba(47,182,124,.12)",
                            color: "#2FB67C",
                            border: "1px solid rgba(47,182,124,.3)",
                          }}
                        >
                          <IntegrationLogo
                            item="openapi"
                            size={13}
                            fallback="⇄"
                          />
                          OpenAPI
                        </span>
                      ) : (
                        <span
                          className="mono"
                          style={{
                            display: "inline-flex",
                            alignItems: "center",
                            justifyContent: "center",
                            gap: 6,
                            fontSize: 10.5,
                            padding: "3px 8px",
                            borderRadius: 5,
                            width: 92,
                            background: script
                              ? "rgba(229,160,75,.12)"
                              : "rgba(124,124,240,.12)",
                            color: script ? "#E5A04B" : "#A5A5F5",
                            border: `1px solid ${script ? "rgba(229,160,75,.3)" : "rgba(124,124,240,.3)"}`,
                          }}
                        >
                          {script ? (
                            "⌘ Script"
                          ) : (
                            <>
                              <IntegrationLogo
                                item="mcp"
                                size={13}
                                fallback="◆"
                              />
                              MCP
                            </>
                          )}
                        </span>
                      )}
                      <button
                        onClick={() => setOpen(open === s.id ? null : s.id)}
                        style={{
                          display: "flex",
                          alignItems: "center",
                          gap: 10,
                          minWidth: 0,
                          textAlign: "left",
                        }}
                        aria-expanded={open === s.id}
                      >
                        <IntegrationLogo item={s} size={26} />
                        <span
                          style={{
                            display: "flex",
                            flexDirection: "column",
                            gap: 2,
                            minWidth: 0,
                            flex: 1,
                          }}
                        >
                          <span style={{ fontWeight: 600 }}>{s.name}</span>
                          <span
                            className="trunc"
                            style={{
                              fontSize: 12,
                              color: "var(--muted)",
                              maxWidth: "100%",
                            }}
                            title={s.description}
                          >
                            {s.description}
                          </span>
                        </span>
                      </button>
                      <span
                        style={{
                          display: "inline-flex",
                          alignItems: "center",
                          gap: 6,
                          fontSize: 12,
                        }}
                        title={s.status_detail}
                      >
                        <span
                          className={ok ? "pulse" : ""}
                          style={{
                            width: 7,
                            height: 7,
                            borderRadius: "50%",
                            background: ok ? "#2FB67C" : "#8B93A1",
                            boxShadow: `0 0 0 3px ${ok ? "rgba(47,182,124,.18)" : "transparent"}`,
                          }}
                        />
                        {ok ? L("Activo", "Active") : L("Inactivo", "Inactive")}
                      </span>
                      <Btn
                        primary={ok}
                        type="button"
                        onClick={() => run(s)}
                        disabled={!ok || !!running}
                        loading={isRunning}
                        style={{
                          padding: "6px 10px",
                          fontSize: 12,
                          ...(!ok
                            ? {
                                background: "var(--elev)",
                                color: "var(--muted)",
                              }
                            : {}),
                        }}
                      >
                        <PlayIcon />
                        {isContract(s)
                          ? L("Analizar", "Analyze")
                          : L("Probar", "Test")}
                      </Btn>
                    </div>
                    {open === s.id && (
                      <div
                        className="fade"
                        style={{
                          padding: "0 16px 14px",
                          display: "flex",
                          flexDirection: "column",
                          gap: 10,
                        }}
                      >
                        <div
                          style={{
                            display: "flex",
                            gap: 6,
                            alignItems: "center",
                            flexWrap: "wrap",
                          }}
                        >
                          {!ok && (
                            <span
                              style={{
                                fontSize: 12,
                                color: "#D29922",
                                flex: 1,
                              }}
                            >
                              {s.status_detail}
                            </span>
                          )}
                          <button
                            className="hv"
                            onClick={() => setForm({ server: s })}
                            style={{
                              marginLeft: "auto",
                              display: "inline-flex",
                              alignItems: "center",
                              gap: 6,
                              padding: "4px 10px",
                              borderRadius: 6,
                              border: "1px solid var(--line)",
                              fontSize: 12,
                            }}
                          >
                            <Icon name="edit" size={12} />
                            {L("Editar", "Edit")}
                          </button>
                          <button
                            className="hv"
                            onClick={() => remove(s)}
                            style={{
                              display: "inline-flex",
                              alignItems: "center",
                              gap: 6,
                              padding: "4px 10px",
                              borderRadius: 6,
                              border: "1px solid rgba(240,82,82,.4)",
                              color: "#F05252",
                              fontSize: 12,
                            }}
                          >
                            <Icon name="trash" size={12} />
                            {L("Quitar", "Remove")}
                          </button>
                        </div>
                        {(s.type === "http" || s.type === "sse" || s.type === "stdio") &&
                          agentNames.length > 0 && (
                            <div
                              style={{
                                display: "flex",
                                alignItems: "center",
                                gap: 6,
                                flexWrap: "wrap",
                                padding: "8px 10px",
                                borderRadius: 7,
                                border: "1px solid var(--line)",
                                background: "var(--bg)",
                              }}
                            >
                              <span
                                style={{
                                  fontSize: 11.5,
                                  color: "var(--muted)",
                                  marginRight: 4,
                                }}
                              >
                                {L("Instalar en agentes:", "Install in agents:")}
                              </span>
                              {agentNames.map((agName) => {
                                const installed = isInstalledInAgent(
                                  s.clients,
                                  agName,
                                );
                                const busy =
                                  installingKey === `${s.id}:${agName}`;
                                return (
                                  <button
                                    key={agName}
                                    type="button"
                                    className="hv mono"
                                    disabled={busy}
                                    onClick={() => toggleInstallAgent(s, agName)}
                                    style={{
                                      fontSize: 11,
                                      padding: "3px 8px",
                                      borderRadius: 5,
                                      border: `1px solid ${installed ? "rgba(47,182,124,.5)" : "var(--line)"}`,
                                      background: installed
                                        ? "rgba(47,182,124,.12)"
                                        : "var(--elev)",
                                      color: installed
                                        ? "#2FB67C"
                                        : "var(--txt)",
                                    }}
                                  >
                                    {busy
                                      ? "…"
                                      : `${installed ? "✓ " : "+ "}${agName}`}
                                  </button>
                                );
                              })}
                            </div>
                          )}
                        {script && (
                          <div
                            style={{
                              display: "flex",
                              gap: 10,
                              flexWrap: "wrap",
                              alignItems: "center",
                            }}
                          >
                            {s.requires?.includes("PROJECT_ROOT") && (
                              <label
                                style={{
                                  display: "flex",
                                  alignItems: "center",
                                  border: "1px solid var(--line)",
                                  borderRadius: 7,
                                  overflow: "hidden",
                                  background: "var(--bg)",
                                }}
                              >
                                <span
                                  className="mono"
                                  style={{
                                    fontSize: 11,
                                    padding: "6px 8px",
                                    background: "var(--elev)",
                                    color: "var(--muted)",
                                    borderRight: "1px solid var(--line)",
                                  }}
                                >
                                  {projTag}
                                </span>
                                <select
                                  value={v.project || s.project_id || ""}
                                  disabled={!!s.project_id}
                                  onChange={(e) =>
                                    setInp(s.id, { project: e.target.value })
                                  }
                                  className="mono"
                                  style={{
                                    border: 0,
                                    outline: "none",
                                    background: "transparent",
                                    padding: "6px 8px",
                                    fontSize: 11.5,
                                  }}
                                >
                                  <option value="">
                                    {L("elige…", "choose…")}
                                  </option>
                                  {projects.map((p) => (
                                    <option key={p.id} value={p.id}>
                                      {p.short}
                                    </option>
                                  ))}
                                </select>
                              </label>
                            )}
                            <label
                              style={{
                                display: "flex",
                                alignItems: "center",
                                border: "1px solid var(--line)",
                                borderRadius: 7,
                                overflow: "hidden",
                                background: "var(--bg)",
                                flex: "1 1 280px",
                                maxWidth: 520,
                              }}
                            >
                              <span
                                className="mono"
                                style={{
                                  fontSize: 11,
                                  padding: "6px 8px",
                                  background: "var(--elev)",
                                  color: "var(--muted)",
                                  borderRight: "1px solid var(--line)",
                                }}
                              >
                                ARGS
                              </span>
                              <input
                                className="mono"
                                value={v.args ?? ""}
                                onChange={(e) =>
                                  setInp(s.id, {
                                    args: e.target.value,
                                    confirm: false,
                                  })
                                }
                                placeholder={
                                  (s.params ?? [])
                                    .map((p) => p.name)
                                    .join(" ") || L("argumentos", "arguments")
                                }
                                style={{
                                  border: 0,
                                  outline: "none",
                                  background: "transparent",
                                  padding: "6px 8px",
                                  fontSize: 11.5,
                                  flex: 1,
                                }}
                              />
                            </label>
                            {confirmFlags.length > 0 && (
                              <label
                                style={{
                                  display: "flex",
                                  alignItems: "center",
                                  gap: 8,
                                  padding: "5px 10px",
                                  borderRadius: 7,
                                  border: "1px solid rgba(210,153,34,.4)",
                                  background: "rgba(210,153,34,.08)",
                                  color: "#D29922",
                                  fontSize: 12,
                                }}
                              >
                                <input
                                  type="checkbox"
                                  checked={!!v.confirm}
                                  onChange={(e) =>
                                    setInp(s.id, { confirm: e.target.checked })
                                  }
                                  style={{ accentColor: "#D29922" }}
                                />
                                {L(
                                  `Confirmo: ${confirmFlags.join(", ")} produce efectos en un servicio externo`,
                                  `I confirm: ${confirmFlags.join(", ")} affects an external service`,
                                )}
                              </label>
                            )}
                          </div>
                        )}
                        {isContract(s) ? (
                          <OpenApiPanel server={s} go={go} />
                        ) : (
                          <ResultConsole
                            cmd={cmdLine}
                            result={r}
                            running={isRunning}
                            idleHint={L(
                              "# pulsa “Probar” para ejecutar el conector",
                              "# click “Test” to run the connector",
                            )}
                            onClose={() => setOpen(null)}
                            onCopy={(text) => {
                              try {
                                navigator.clipboard.writeText(text);
                              } catch {
                                /* */
                              }
                              toast(
                                L("Salida copiada", "Output copied"),
                                s.name,
                              );
                            }}
                          />
                        )}
                      </div>
                    )}
                  </div>
                );
              })}
            </div>
          </div>
        )}
      </div>
      <div
        style={{
          flex: "none",
          padding: "12px 20px 16px",
          borderTop: "1px solid var(--line)",
          background: "color-mix(in srgb, var(--bg) 52%, transparent)",
          backdropFilter: "blur(16px)",
          WebkitBackdropFilter: "blur(16px)",
        }}
      >
        <InfoNote
          compact
          title={L("Sobre los conectores", "About connectors")}
          items={[
            {
              label: L("Para todos los proyectos", "For every project"),
              text: L(
                "los conectores no se filtran por proyecto.",
                "connectors are not filtered by project.",
              ),
            },
            {
              label: L("Probar", "Test"),
              text: L(
                "un MCP responde con la lista de sus herramientas; un script se ejecuta en tu equipo y muestra su salida.",
                "an MCP replies with its list of tools; a script runs on your computer and shows its output.",
              ),
            },
            {
              label: L("Contrato OpenAPI", "OpenAPI contract"),
              text: L(
                "compara el contrato de una API (URL, archivo o WSO2) con el código del proyecto y crea tareas con subtareas por capa para los endpoints que faltan; las credenciales van al llavero.",
                "compares an API contract (URL, file or WSO2) with the project code and creates tasks with per-layer subtasks for the missing endpoints; credentials go to the keychain.",
              ),
            },
            {
              label: L("Plantillas de módulo", "Module templates"),
              text: L(
                "crean las carpetas y archivos de un módulo nuevo (Flutter Clean Architecture, Spring Boot por capas o tus plantillas personalizadas); nunca sobrescriben.",
                "create the folders and files of a new module (Flutter Clean Architecture, layered Spring Boot, or your custom templates); they never overwrite.",
              ),
            },
          ]}
        />
        <ConnectorAccessPanel />
      </div>
    </section>
  );
}

function EmptyConnectors({ kind, total, onReset, onNew, onNewOpenApi }) {
  const { L } = useT();
  const meta =
    {
      all: {
        icon: "plug",
        title: L("No hay conectores registrados", "No connectors registered"),
        detail: L(
          "Añade un servidor MCP, un contrato OpenAPI o un script externo para empezar.",
          "Add an MCP server, an OpenAPI contract, or an external script to get started.",
        ),
        cta: L("Conector", "Connector"),
        onCta: onNew,
      },
      mcp: {
        icon: "plug",
        title: L("No hay servidores MCP nativos", "No native MCP servers"),
        detail: L(
          "Registra un servidor MCP (stdio o HTTP) para listar y probar sus herramientas desde aquí.",
          "Register an MCP server (stdio or HTTP) to list and test its tools from here.",
        ),
        cta: L("Conector", "Connector"),
        onCta: onNew,
      },
      openapi: {
        icon: "fileText",
        title: L("No hay contratos OpenAPI", "No OpenAPI contracts"),
        detail: L(
          "Conecta un contrato OpenAPI (URL, archivo o WSO2) para comparar endpoints y crear tareas.",
          "Connect an OpenAPI contract (URL, file or WSO2) to compare endpoints and create tasks.",
        ),
        cta: L("Nuevo contrato OpenAPI", "New OpenAPI contract"),
        onCta: onNewOpenApi,
      },
      script: {
        icon: "bolt",
        title: L("No hay scripts externos", "No external scripts"),
        detail: L(
          "Registra un script local de mcps/adapters para ejecutarlo con parámetros y confirmación.",
          "Register a local script from mcps/adapters to run it with parameters and confirmation.",
        ),
        cta: L("Conector", "Connector"),
        onCta: onNew,
      },
      templates: {
        icon: "folder",
        title: L("No hay plantillas de módulo", "No module templates"),
        detail: L(
          "Añade tus plantillas personalizadas con definición y archivos base en la carpeta de plantillas local.",
          "Add your custom templates with definition and base files in your local templates folder.",
        ),
      },
    }[kind] ?? {};
  return (
    <div
      style={{
        flex: 1,
        minHeight: 220,
        border: "1px dashed var(--line)",
        borderRadius: 10,
        background: "var(--card)",
        padding: "36px 24px",
        display: "flex",
        flexDirection: "column",
        alignItems: "center",
        justifyContent: "center",
        gap: 10,
        textAlign: "center",
      }}
    >
      <span
        style={{
          width: 42,
          height: 42,
          borderRadius: 11,
          display: "grid",
          placeItems: "center",
          background: "var(--elev)",
          color: "var(--muted)",
        }}
      >
        <Icon name={meta.icon || "plug"} size={19} stroke={1.9} />
      </span>
      <span style={{ fontWeight: 600, fontSize: 14 }}>{meta.title}</span>
      <span
        style={{
          fontSize: 12.5,
          color: "var(--muted)",
          maxWidth: 440,
          lineHeight: 1.5,
        }}
      >
        {meta.detail}
      </span>
      <div
        style={{
          display: "flex",
          alignItems: "center",
          gap: 8,
          marginTop: 4,
          flexWrap: "wrap",
          justifyContent: "center",
        }}
      >
        {meta.onCta && (
          <button
            type="button"
            className="btnp"
            onClick={meta.onCta}
            style={{
              display: "inline-flex",
              alignItems: "center",
              gap: 6,
              padding: "6px 12px",
              borderRadius: 7,
              background: "var(--acc)",
              color: "var(--accfg)",
              fontWeight: 500,
              fontSize: 12.5,
            }}
          >
            <Icon name="plus" size={13} stroke={2.2} />
            {meta.cta}
          </button>
        )}
        {kind !== "all" && total > 0 && (
          <button
            type="button"
            className="hv"
            onClick={onReset}
            style={{
              padding: "6px 12px",
              borderRadius: 7,
              border: "1px solid var(--line)",
              fontSize: 12.5,
            }}
          >
            {L(`Ver todos (${total})`, `Show all (${total})`)}
          </button>
        )}
      </div>
    </div>
  );
}
