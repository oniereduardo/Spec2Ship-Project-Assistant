import { useEffect, useMemo, useRef, useState } from "react";
import { api, qs } from "@/core/api";
import { useData, useToast } from "@/core/live";
import { STATUS, ago } from "@/shared/utils/util";
import { useT } from "@/core/i18n";
import { usePresence } from "@/shared/utils/motion";
import { ResizeHandle, usePanelWidth } from "@/shared/components/Resizable";
import Chat from "@/features/task-chat/components/Chat";
import Icon from "@/shared/components/Icons";
import OverlayPortal from "@/shared/components/OverlayPortal";
import InfoNote from "@/shared/components/InfoNote";
import {
  AgentModal,
  HookPreviewModal,
} from "@/features/agents/components/AgentModals";
import {
  AUTO_DELIVERY_TYPES,
  AgentAvatar,
  DeliveryBadge,
  ErrorLine,
  PRESENCE_META,
  Switch,
  presenceLabel,
} from "@/shared/components/Shared";

function ageLabel(s, en) {
  if (s == null) return en ? "no activity" : "sin actividad";
  if (s < 60) return en ? `${s}s ago` : `hace ${s} s`;
  if (s < 3600)
    return en ? `${Math.round(s / 60)}m ago` : `hace ${Math.round(s / 60)} min`;
  if (s < 86400)
    return en
      ? `${Math.round(s / 3600)}h ago`
      : `hace ${Math.round(s / 3600)} h`;
  return en
    ? `${Math.round(s / 86400)}d ago`
    : `hace ${Math.round(s / 86400)} d`;
}

export default function Agents({ project = "all", byId, go, arg, setCrumb }) {
  const { lang, en, L } = useT();
  const { data, error, reload } = useData("/api/agents", [
    "agent",
    "agent_run",
    "runner",
    "task",
    "handoff",
    "message",
    "log",
    "settings",
  ]);
  const [chatAgent, setChatAgent] = useState(arg || null);
  const [agentModal, setAgentModal] = useState(null);
  const [hookModal, setHookModal] = useState(null);
  const panel = usePanelWidth("agent-chat", {
    initial: 440,
    min: 340,
    max: () => Math.max(420, window.innerWidth - 240 - 380),
  });

  useEffect(() => {
    if (arg) setChatAgent(arg);
  }, [arg]);
  useEffect(() => {
    const list = (data?.agents ?? [])
      .filter((a) => a.configured !== false)
      .map((a) => a.name)
      .join(" · ");
    setCrumb(
      chatAgent
        ? `${L("agentes", "agents")} / ${chatAgent}`
        : `${L("agentes", "agents")} / ${list || L("sin configurar", "not configured")}`,
    );
  }, [chatAgent, data, setCrumb, en]); // eslint-disable-line react-hooks/exhaustive-deps

  useEffect(() => {
    if (!chatAgent) return undefined;
    const onKey = (e) => {
      if (
        e.key === "Escape" &&
        !document.querySelector("[role=dialog][aria-modal=true]")
      )
        setChatAgent(null);
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [chatAgent]);

  const allAgents = data?.agents ?? [];
  const roleCatalog = Array.isArray(data?.role_catalog)
    ? data.role_catalog
    : [];
  const configured = allAgents.filter((a) => a.configured !== false);
  const detected = allAgents.filter((a) => a.configured === false);
  const online = configured.filter(
    (a) => a.presence === "online" || a.presence === "thinking",
  ).length;
  const activeAgent = chatAgent
    ? (allAgents.find((a) => a.name === chatAgent) ?? null)
    : null;
  // Conserva el agente durante la animación de salida para no vaciar el panel.
  const lastAgentRef = useRef(null);
  useEffect(() => {
    if (activeAgent) lastAgentRef.current = activeAgent;
  }, [activeAgent]);
  const paneAgent = activeAgent ?? lastAgentRef.current;
  const { mounted: chatMounted, state: chatState } = usePresence(
    !!activeAgent,
    260,
  );

  const toggleChat = (name) =>
    setChatAgent((cur) => (cur === name ? null : name));
  const openChat = (name) => setChatAgent(name);

  return (
    <section
      className="fill-view split-view"
      style={{
        display: "flex",
        minHeight: 0,
        overflow: "hidden",
        position: "relative",
      }}
    >
      <div
        style={{
          flex: 1,
          minWidth: 320,
          height: "100%",
          overflowY: "auto",
          overscrollBehavior: "contain",
          padding: "18px 20px 40px",
          display: "flex",
          flexDirection: "column",
          gap: 14,
        }}
      >
        <div
          style={{
            display: "flex",
            alignItems: "center",
            gap: 10,
            flexWrap: "wrap",
          }}
        >
          <span
            className="mono"
            style={{ fontSize: 11.5, color: "var(--muted)" }}
          >
            {data
              ? L(
                  `${configured.length} agente${configured.length === 1 ? "" : "s"} · ${online} en línea`,
                  `${configured.length} agent${configured.length === 1 ? "" : "s"} · ${online} online`,
                )
              : L("cargando…", "loading…")}
          </span>
          {data?.last_handoff && (
            <span
              className="mono trunc"
              style={{ fontSize: 11.5, color: "var(--muted)", maxWidth: 460 }}
              title={data.last_handoff.message}
            >
              · {L("último relevo", "last handoff")}{" "}
              {ago(data.last_handoff.created_at, Date.now(), lang)}
            </span>
          )}
          <span style={{ marginLeft: "auto" }} />
          <button
            type="button"
            className="hv"
            onClick={() => go("settings", "agents")}
            style={{
              padding: "6px 11px",
              borderRadius: 7,
              border: "1px solid var(--line)",
              fontSize: 12,
            }}
          >
            {L("Gestionar en Ajustes", "Manage in Settings")}
          </button>
          <button
            type="button"
            className="btnp"
            onClick={() => setAgentModal({})}
            style={{
              display: "inline-flex",
              alignItems: "center",
              gap: 6,
              padding: "6px 12px",
              borderRadius: 7,
              background: "var(--acc)",
              color: "var(--accfg)",
              fontWeight: 500,
              fontSize: 12,
            }}
          >
            <Icon name="plus" size={12} stroke={2.2} />
            {L("Añadir agente", "Add agent")}
          </button>
        </div>

        {error && <ErrorLine text={error} />}

        {!data && (
          <div
            style={{
              display: "grid",
              gridTemplateColumns: "repeat(auto-fill, minmax(320px, 1fr))",
              gap: 12,
            }}
          >
            {Array.from({ length: 4 }).map((_, i) => (
              <div key={i} className="skel" style={{ height: 210 }} />
            ))}
          </div>
        )}

        {data && !configured.length && !detected.length ? (
          <div
            style={{
              border: "1px dashed var(--line)",
              borderRadius: 12,
              background: "var(--card)",
              padding: "48px 24px",
              textAlign: "center",
              display: "flex",
              flexDirection: "column",
              alignItems: "center",
              gap: 12,
            }}
          >
            <span
              style={{
                width: 42,
                height: 42,
                borderRadius: 10,
                display: "grid",
                placeItems: "center",
                background: "var(--elev)",
                color: "var(--muted)",
              }}
            >
              <Icon name="robot" size={20} />
            </span>
            <h2 style={{ margin: 0, fontSize: 17, fontWeight: 600 }}>
              {L(
                "Aún no tienes agentes configurados",
                "No agents configured yet",
              )}
            </h2>
            <p
              style={{
                margin: 0,
                maxWidth: 460,
                color: "var(--muted)",
                lineHeight: 1.55,
              }}
            >
              {L(
                "Añade los agentes que usas (Claude Code, Antigravity, OpenCode, Cursor, Codex o uno propio) para ver su estado, relevos y chatear con ellos.",
                "Add the agents you use (Claude Code, Antigravity, OpenCode, Cursor, Codex, or a custom one) to track their status, handoffs, and chat with them.",
              )}
            </p>
            <button
              type="button"
              className="btnp"
              onClick={() => setAgentModal({})}
              style={{
                padding: "8px 15px",
                borderRadius: 8,
                background: "var(--acc)",
                color: "var(--accfg)",
                fontWeight: 500,
              }}
            >
              {L("+ Añadir primer agente", "+ Add first agent")}
            </button>
          </div>
        ) : (
          data && (
            <div
              style={{
                display: "grid",
                gridTemplateColumns: "repeat(auto-fill, minmax(340px, 1fr))",
                gap: 12,
              }}
            >
              {configured.map((a) => (
                <AgentCard
                  key={a.name}
                  a={a}
                  byId={byId}
                  go={go}
                  chatOpen={chatAgent === a.name}
                  roleCatalog={roleCatalog}
                  onOpenChat={() => openChat(a.name)}
                  onOpenHook={() =>
                    setHookModal({ name: a.name, action: "install" })
                  }
                  onOpenInstructions={() =>
                    setHookModal({
                      name: a.name,
                      action: "install",
                      kind: "instructions",
                    })
                  }
                />
              ))}

              {detected.map((d) => (
                <div
                  key={d.name}
                  style={{
                    background: "var(--card)",
                    border: "1.5px dashed rgba(210,153,34,.55)",
                    borderRadius: 12,
                    padding: 16,
                    display: "flex",
                    flexDirection: "column",
                    gap: 12,
                  }}
                >
                  <div
                    style={{ display: "flex", alignItems: "center", gap: 11 }}
                  >
                    <AgentAvatar
                      name={d.name}
                      color="#D29922"
                      presence={d.presence}
                      size={38}
                    />
                    <div style={{ flex: 1, minWidth: 0 }}>
                      <div
                        style={{
                          display: "flex",
                          alignItems: "center",
                          gap: 8,
                          flexWrap: "wrap",
                        }}
                      >
                        <span style={{ fontWeight: 600, fontSize: 14.5 }}>
                          {d.name}
                        </span>
                        <span
                          className="mono"
                          style={{
                            fontSize: 10,
                            padding: "2px 7px",
                            borderRadius: 999,
                            background: "rgba(210,153,34,.14)",
                            color: "#D29922",
                          }}
                        >
                          {L("Sin configurar", "Not configured")}
                        </span>
                      </div>
                      <span
                        className="mono"
                        style={{ fontSize: 11, color: "var(--muted)" }}
                      >
                        {L("visto", "seen")} {ageLabel(d.last_seen_age_s, en)}
                      </span>
                    </div>
                  </div>
                  <p
                    style={{
                      margin: 0,
                      fontSize: 12.5,
                      color: "var(--muted)",
                      lineHeight: 1.5,
                    }}
                  >
                    {L(
                      "Se ha conectado a Spec2Ship, pero no está en tus agentes. Añádelo para definir su rol, color y entrega de mensajes.",
                      "Connected to Spec2Ship, but not in your configured agents yet. Add it to define its role, color, and message delivery.",
                    )}
                  </p>
                  <div style={{ marginTop: "auto", display: "flex", gap: 8 }}>
                    <button
                      type="button"
                      className="btnp"
                      onClick={() =>
                        setAgentModal({ agent: { ...d, configured: false } })
                      }
                      style={{
                        padding: "7px 12px",
                        borderRadius: 7,
                        background: "var(--acc)",
                        color: "var(--accfg)",
                        fontWeight: 500,
                        fontSize: 12,
                      }}
                    >
                      {L("Añadir a mis agentes", "Add to my agents")}
                    </button>
                    <button
                      type="button"
                      className="hv"
                      onClick={() => toggleChat(d.name)}
                      style={{
                        padding: "7px 10px",
                        borderRadius: 7,
                        border: "1px solid var(--line)",
                        fontSize: 12,
                      }}
                    >
                      {L("Mensajes", "Messages")}
                    </button>
                  </div>
                </div>
              ))}
            </div>
          )
        )}

        <InfoNote
          title={L("Cómo leer esta pantalla", "How to read this screen")}
          items={[
            {
              color: "#2FB67C",
              label: L("En línea", "Online"),
              text: L(
                "el agente se ha comunicado con Spec2Ship en los últimos 2 minutos.",
                "the agent has talked to Spec2Ship in the last 2 minutes.",
              ),
            },
            {
              color: "var(--acc)",
              label: L("Entrega automática", "Automatic delivery"),
              text: L(
                "tus mensajes le llegan solos cuando empieza su siguiente turno.",
                "your messages reach it on their own when its next turn starts.",
              ),
            },
            {
              color: "#D29922",
              label: L("Activo · Inactivo · Deshabilitado", "Assignable · Standby · Disabled"),
              text: L(
                "decide quién recibe las tareas nuevas: primero un agente activo con el rol de la tarea; los inactivos solo si no hay ninguno activo; los deshabilitados nunca, y sus tareas sin terminar pasan a otro agente.",
                "decides who gets new tasks: first an assignable agent with the task's role; standby agents only when none is assignable; disabled agents never, and their unfinished tasks go to another agent.",
              ),
            },
          ]}
        />
      </div>

      {chatMounted && paneAgent && (
        <OverlayPortal>
          <div
            className="panel-backdrop panel-backdrop--fixed"
            data-state={chatState}
            onClick={() => setChatAgent(null)}
            aria-hidden="true"
          />
          <aside
            className="resizable-col liquid-glass panel-overlay panel-overlay--flush"
            data-state={chatState}
            aria-label={L(
              `Chat con ${paneAgent.name}`,
              `Chat with ${paneAgent.name}`,
            )}
            style={{
              position: "fixed",
              top: 0,
              right: 0,
              bottom: 0,
              width: panel.width,
              minHeight: 0,
              display: "flex",
              flexDirection: "column",
              overflow: "hidden",
            }}
          >
            <ResizeHandle
              panel={panel}
              label={L("Cambiar el ancho del chat", "Resize chat panel")}
            />
            <AgentChatPane
              key={paneAgent.name}
              agent={paneAgent}
              project={project}
              go={go}
              onClose={() => setChatAgent(null)}
              onInstallHook={() =>
                setHookModal({ name: paneAgent.name, action: "install" })
              }
            />
          </aside>
        </OverlayPortal>
      )}

      {agentModal && (
        <AgentModal
          agent={agentModal.agent}
          existingNames={configured.map((a) => a.name)}
          onClose={() => setAgentModal(null)}
          onSaved={reload}
          onOpenHook={(n, act) => setHookModal({ name: n, action: act })}
        />
      )}
      {hookModal && (
        <HookPreviewModal
          agentName={hookModal.name}
          action={hookModal.action}
          kind={hookModal.kind}
          onClose={() => setHookModal(null)}
          onApplied={reload}
        />
      )}
    </section>
  );
}

function AgentChatPane({
  agent: a,
  project = "all",
  go,
  onClose,
  onInstallHook,
}) {
  const { lang, en, L } = useT();
  const toast = useToast();
  // S2S-112: la ventana de mensajes solo crece mientras el chat está abierto. El backend la amplía hasta el no leído
  // más antiguo; al leerlos volvería a los últimos 50 y el chat saltaría (desaparecerían los de arriba).
  const [convLimit, setConvLimit] = useState(50);
  const { data: conv } = useData(`/api/messages${qs({ agent: a.name, limit: convLimit })}`, ["message"], { keep: true });
  useEffect(() => {
    if (Array.isArray(conv) && conv.length > convLimit) setConvLimit(conv.length);
  }, [conv, convLimit]);
  const p = PRESENCE_META[a.presence] ?? PRESENCE_META.never;
  const color = a.color || "#8B93A1";
  const isNoInbox = a.delivery === "none";
  const needsHookInstall =
    AUTO_DELIVERY_TYPES.has(a.delivery) && !a.auto_delivery;

  const send = (body, recipient, extra = {}) =>
    api
      .post("/api/messages", {
        body,
        ...extra,
        recipient: recipient || a.name,
        ...(project && project !== "all" ? { project_id: project } : {}),
        ...(extra?.reply_to ? { kind: "answer" } : {}),
      })
      .then(() =>
        toast(
          isNoInbox
            ? L("Nota guardada", "Note saved")
            : L("Mensaje enviado", "Message sent"),
          isNoInbox
            ? L("guardada en el historial local", "saved in local history")
            : a.auto_delivery
              ? L(
                  `${a.name} lo recibirá en su próxima respuesta`,
                  `${a.name} will receive it on its next turn`,
                )
              : L(
                  `${a.name} lo leerá cuando revise su buzón`,
                  `${a.name} will read it when checking its inbox`,
                ),
        ),
      );

  return (
    <>
      <div
        style={{
          flex: "none",
          padding: "14px 18px",
          borderBottom: "1px solid var(--line)",
          display: "flex",
          alignItems: "center",
          gap: 10,
        }}
      >
        <AgentAvatar
          name={a.name}
          color={color}
          presence={a.presence}
          size={32}
        />
        <span
          style={{
            display: "flex",
            flexDirection: "column",
            flex: 1,
            minWidth: 0,
          }}
        >
          <span style={{ display: "flex", alignItems: "center", gap: 7 }}>
            <span style={{ fontWeight: 600, fontSize: 14 }}>{a.name}</span>
            <DeliveryBadge delivery={a.delivery} installed={a.auto_delivery} />
          </span>
          <span
            className="mono trunc"
            style={{
              fontSize: 11,
              color: p.c,
              display: "inline-flex",
              alignItems: "center",
              gap: 5,
            }}
          >
            <span
              className={p.pulse ? "pulse" : ""}
              style={{
                width: 6,
                height: 6,
                borderRadius: "50%",
                background: p.c,
                flex: "none",
              }}
            />
            {a.presence === "thinking"
              ? L("Pensando…", "Thinking…")
              : `${presenceLabel(a.presence, lang)}${a.last_seen_age_s != null ? ` · ${ageLabel(a.last_seen_age_s, en)}` : ""}`}
          </span>
        </span>
        <button
          type="button"
          className="hv"
          onClick={onClose}
          aria-label={L("Cerrar chat", "Close chat")}
          title={L("Cerrar (Esc)", "Close (Esc)")}
          style={{
            width: 28,
            height: 28,
            borderRadius: 7,
            display: "grid",
            placeItems: "center",
          }}
        >
          <Icon name="close" size={14} stroke={2} />
        </button>
      </div>
      {needsHookInstall && (
        <div
          style={{
            flex: "none",
            display: "flex",
            alignItems: "center",
            gap: 10,
            padding: "8px 16px",
            background: "rgba(210,153,34,.09)",
            borderBottom: "1px solid rgba(210,153,34,.35)",
            fontSize: 12,
          }}
        >
          <span style={{ flex: 1, color: "#D29922" }}>
            {L(
              "La entrega automática aún no está instalada en este equipo.",
              "Automatic delivery is not installed on this machine yet.",
            )}
          </span>
          <button
            type="button"
            className="btnp"
            onClick={onInstallHook}
            style={{
              padding: "4px 10px",
              borderRadius: 6,
              background: "var(--acc)",
              color: "var(--accfg)",
              fontSize: 11.5,
              fontWeight: 500,
            }}
          >
            {L("Instalar", "Install")}
          </button>
        </div>
      )}
      <Chat
        fill
        showTask
        messages={conv}
        onSend={send}
        onEdit={(messageId, body, recipient) =>
          api.patch(`/api/messages/${messageId}`, { body, recipient })
        }
        onDelete={(messageId) => api.del(`/api/messages/${messageId}`)}
        onRead={(ids) =>
          api.post("/api/inbox/read", { reader: "Usuario", ids })
        }
        defaultRecipient={a.name}
        projectId={project !== "all" ? project : null}
        onOpenArtifact={(ref) => go("artifacts", ref)}
        onOpenTask={(t) => t?.id && go("tasks", t.id)}
        submitLabel={
          isNoInbox ? L("Guardar nota", "Save note") : L("Enviar", "Send")
        }
        placeholder={
          isNoInbox
            ? L(
                `Escribe una nota sobre ${a.name}…`,
                `Write a note about ${a.name}…`,
              )
            : L(`Escribe a ${a.name}…`, `Message ${a.name}…`)
        }
        emptyText={
          isNoInbox
            ? L(
                `${a.name} no tiene buzón configurado. Puedes guardar notas locales aquí.`,
                `${a.name} has no inbox configured. You can save local notes here.`,
              )
            : L(
                `Aquí verás tu conversación con ${a.name}: tus instrucciones generales y los mensajes de sus tareas.`,
                `Your conversation with ${a.name}: general instructions and messages about its tasks.`,
              )
        }
      />
    </>
  );
}

// S2S-108: estado del agente para la asignación automática de tareas (`state` de /api/agents).
const ASSIGN_STATE = {
  active: {
    c: "#2FB67C",
    es: ["ACTIVO", "Activo en los últimos 30 min: recibe tareas primero."],
    en: ["ASSIGNABLE", "Active in the last 30 min: gets tasks first."],
  },
  inactive: {
    c: "#D29922",
    es: ["INACTIVO", "Sin actividad en 30 min: solo recibe tareas si no hay ningún agente activo."],
    en: ["STANDBY", "No activity in 30 min: only gets tasks when no agent is active."],
  },
  disabled: {
    c: "#8B93A1",
    es: ["DESHABILITADO", "No recibe tareas; las suyas sin terminar pasan a otro agente."],
    en: ["DISABLED", "Gets no tasks; its unfinished ones go to another agent."],
  },
};

function AssignStateBadge({ state }) {
  const { en } = useT();
  const m = ASSIGN_STATE[state];
  if (!m) return null;
  const [label, title] = en ? m.en : m.es;
  return (
    <span
      className="mono"
      title={title}
      style={{
        fontSize: 9.5,
        padding: "1px 6px",
        borderRadius: 4,
        border: `1px solid ${m.c}55`,
        color: m.c,
      }}
    >
      {label}
    </span>
  );
}

function AgentCard({
  a,
  go,
  chatOpen,
  onOpenChat,
  roleCatalog,
  onOpenHook,
  onOpenInstructions,
}) {
  const { lang, en, L } = useT();
  const toast = useToast();
  const p = PRESENCE_META[a.presence] ?? PRESENCE_META.never;
  const color = a.color || "#8B93A1";
  const needsHook = AUTO_DELIVERY_TYPES.has(a.delivery) && !a.auto_delivery;
  const needsInstructions = a.instructions === "missing";
  const outdatedInstructions = a.instructions === "outdated";

  const toggle = async () => {
    try {
      const r = await api.patch(`/api/agents/${encodeURIComponent(a.name)}`, {
        enabled: !a.enabled,
      });
      const moved = r?.reassigned ?? [];
      const movedText = moved
        .map((t) => `${t.code || `#${t.id}`} → ${t.agent || L("sin asignar", "unassigned")}`)
        .join(", ");
      toast(
        `${a.name} ${a.enabled ? L("deshabilitado", "disabled") : L("disponible", "available")}`,
        a.enabled
          ? moved.length
            ? L(`sus tareas sin terminar pasan a otro agente: ${movedText}`, `its unfinished tasks go to another agent: ${movedText}`)
            : L("no recibirá tareas ni relevos", "will not receive tasks or handoffs")
          : L("puede recibir tareas y relevos", "can receive tasks and handoffs"),
      );
    } catch (e) {
      toast(L("No se pudo cambiar", "Could not update"), e.message, true);
    }
  };

  const taskRow = (t, meta) => (
    <button
      key={t.id}
      type="button"
      className="hv"
      onClick={() => go("tasks", String(t.id))}
      style={{
        display: "flex",
        alignItems: "center",
        gap: 8,
        padding: "5px 8px",
        margin: "0 -8px",
        borderRadius: 6,
        textAlign: "left",
        width: "calc(100% + 16px)",
      }}
    >
      <span
        style={{
          width: 7,
          height: 7,
          borderRadius: "50%",
          background: STATUS[t.status]?.color ?? "#8B93A1",
          flex: "none",
        }}
      />
      <span className="trunc" style={{ flex: 1, fontSize: 12.5 }}>
        {t.title}
      </span>
      <span
        className="mono"
        style={{ fontSize: 10.5, color: "var(--muted)", flex: "none" }}
      >
        {meta ?? (t.code || `#${t.id}`)}
      </span>
    </button>
  );

  return (
    <div
      className={`card ${chatOpen ? "is-selected" : ""}`}
      style={{
        background: "var(--card)",
        border: `1px solid ${chatOpen ? color : a.holder ? "var(--acc)" : "var(--line)"}`,
        borderRadius: 12,
        padding: 15,
        display: "flex",
        flexDirection: "column",
        gap: 11,
        opacity: a.enabled ? 1 : 0.68,
      }}
    >
      <div style={{ display: "flex", alignItems: "flex-start", gap: 11 }}>
        <AgentAvatar
          name={a.name}
          color={color}
          presence={a.presence}
          size={38}
        />
        <div style={{ flex: 1, minWidth: 0 }}>
          <div
            style={{
              display: "flex",
              alignItems: "center",
              gap: 7,
              flexWrap: "wrap",
            }}
          >
            <span style={{ fontWeight: 600, fontSize: 14.5 }}>{a.name}</span>
            {a.holder && (
              <span
                className="mono"
                style={{
                  fontSize: 9.5,
                  padding: "1px 6px",
                  borderRadius: 4,
                  background: "rgba(124,124,240,.16)",
                  color: "#A5A5F5",
                }}
              >
                {L("TESTIGO", "ACTIVE")}
              </span>
            )}
            <AssignStateBadge state={a.state} />
          </div>
          {(a.roles ?? []).length > 0 ? (
            <div style={{ display: "flex", flexWrap: "wrap", gap: 4, marginTop: 3 }}>
            {a.roles.map((rid) => {
              const r = Array.isArray(roleCatalog)
                ? roleCatalog.find((c) => c.id === rid)
                : null;
              const label = r
                ? en
                  ? r.name_en || r.name_es
                  : r.name_es || r.name_en
                : rid;
              return (
                <span
                  key={rid}
                  style={{
                    fontSize: 11,
                    padding: "1px 7px",
                    borderRadius: 8,
                    background: "rgba(124,124,240,.10)",
                    color: "#A5A5F5",
                    border: "1px solid rgba(124,124,240,.25)",
                    display: "inline-block",
                    lineHeight: 1.5,
                    whiteSpace: "nowrap",
                  }}
                  title={a.role_legacy || label}
                >
                  {label}
                </span>
              );
            })}
            </div>
          ) : (
            <div
              style={{ fontSize: 12, color: "var(--muted)", marginTop: 1 }}
              title={a.role}
            >
              {a.role || L("Sin rol definido", "No role set")}
            </div>
          )}
        </div>
      </div>

      <div
        style={{
          display: "flex",
          alignItems: "center",
          gap: 8,
          flexWrap: "wrap",
        }}
      >
        <span
          className="mono"
          style={{
            display: "inline-flex",
            alignItems: "center",
            gap: 5,
            fontSize: 11,
            color: p.c,
          }}
        >
          <span
            className={p.pulse ? "pulse" : ""}
            style={{
              width: 6,
              height: 6,
              borderRadius: "50%",
              background: p.c,
            }}
          />
          {a.presence === "thinking"
            ? L("Pensando…", "Thinking…")
            : presenceLabel(a.presence, lang)}
        </span>
        <DeliveryBadge delivery={a.delivery} installed={a.auto_delivery} />
        <span
          className="mono"
          style={{ marginLeft: "auto", fontSize: 10.5, color: "var(--muted)" }}
        >
          {ageLabel(a.last_seen_age_s, en)}
        </span>
      </div>

      {needsHook && (
        <div
          style={{
            display: "flex",
            alignItems: "center",
            gap: 8,
            padding: "6px 9px",
            borderRadius: 7,
            background: "rgba(210,153,34,.08)",
            border: "1px solid rgba(210,153,34,.35)",
            fontSize: 11.5,
          }}
        >
          <span style={{ flex: 1, color: "#D29922" }}>
            {L(
              "Entrega automática sin instalar",
              "Automatic delivery not installed",
            )}
          </span>
          <button
            type="button"
            className="hv"
            onClick={onOpenHook}
            style={{
              padding: "2px 8px",
              borderRadius: 5,
              border: "1px solid rgba(210,153,34,.45)",
              color: "#D29922",
              fontSize: 11,
            }}
          >
            {L("Instalar", "Install")}
          </button>
        </div>
      )}
      {needsInstructions && (
        <div
          style={{
            display: "flex",
            alignItems: "center",
            gap: 8,
            padding: "6px 9px",
            borderRadius: 7,
            background: "rgba(210,153,34,.08)",
            border: "1px solid rgba(210,153,34,.35)",
            fontSize: 11.5,
          }}
        >
          <span
            style={{ flex: 1, color: "#D29922" }}
            title={L(
              "El agente aún no sabe dónde están las reglas de Spec2Ship",
              "The agent does not know yet where the Spec2Ship rules are",
            )}
          >
            {L(
              "Faltan las indicaciones de Spec2Ship",
              "Spec2Ship instructions missing",
            )}
          </span>
          <button
            type="button"
            className="hv"
            onClick={onOpenInstructions}
            style={{
              padding: "2px 8px",
              borderRadius: 5,
              border: "1px solid rgba(210,153,34,.45)",
              color: "#D29922",
              fontSize: 11,
            }}
          >
            {L("Añadir", "Add")}
          </button>
        </div>
      )}
      {outdatedInstructions && (
        <div
          style={{
            display: "flex",
            alignItems: "center",
            gap: 8,
            padding: "6px 9px",
            borderRadius: 7,
            background: "rgba(210,153,34,.08)",
            border: "1px solid rgba(210,153,34,.35)",
            fontSize: 11.5,
          }}
        >
          <span
            style={{ flex: 1, color: "#D29922" }}
            title={L(
              "Su archivo tiene una versión anterior de las indicaciones: no sabe usar la memoria de Spec2Ship por tarea",
              "Its file has an older version of the instructions: it does not know how to use Spec2Ship memory per task",
            )}
          >
            {L(
              "Indicaciones de Spec2Ship desactualizadas",
              "Spec2Ship instructions outdated",
            )}
          </span>
          <button
            type="button"
            className="hv"
            onClick={onOpenInstructions}
            style={{
              padding: "2px 8px",
              borderRadius: 5,
              border: "1px solid rgba(210,153,34,.45)",
              color: "#D29922",
              fontSize: 11,
            }}
          >
            {L("Actualizar", "Update")}
          </button>
        </div>
      )}

      <div
        style={{
          display: "grid",
          gridTemplateColumns: "repeat(4, minmax(0, 1fr))",
          gap: 6,
        }}
      >
        {[
          [L("asign.", "tasks"), a.assigned.length, "#4C8DFF"],
          [L("subt.", "sub."), a.open_subtasks, "#8B93A1"],
          [L("relevos", "handoffs"), a.pending_handoffs.length, "#D29922"],
          [L("sin leer", "unread"), a.unread_for_user ?? 0, "#F05252"],
        ].map(([l, v, c]) => (
          <div
            key={l}
            style={{
              padding: "6px 7px",
              borderRadius: 7,
              background: "var(--bg)",
              border: "1px solid var(--line)",
              minWidth: 0,
            }}
          >
            <div
              style={{
                fontSize: 16,
                fontWeight: 600,
                color:
                  v && (l === "sin leer" || l === "unread") ? c : "var(--fg)",
              }}
            >
              {v}
            </div>
            <div
              className="trunc"
              style={{
                display: "flex",
                alignItems: "center",
                gap: 4,
                fontSize: 10.5,
                color: "var(--muted)",
              }}
            >
              <span
                style={{
                  width: 5,
                  height: 5,
                  borderRadius: "50%",
                  background: c,
                  flex: "none",
                }}
              />
              <span className="trunc">{l}</span>
            </div>
          </div>
        ))}
      </div>

      {a.current ? (
        <div style={{ display: "flex", flexDirection: "column", gap: 2 }}>
          <span
            style={{
              fontSize: 10,
              color: "var(--muted)",
              letterSpacing: ".06em",
              textTransform: "uppercase",
            }}
          >
            {L("Tarea actual", "Current task")}
          </span>
          {taskRow(a.current, `${a.current.code || "#" + a.current.id}`)}
        </div>
      ) : null}

      <div
        style={{
          marginTop: "auto",
          paddingTop: 6,
          borderTop: "1px solid var(--line)",
          display: "flex",
          alignItems: "center",
          gap: 8,
        }}
      >
        {/* S2S-112: el botón no cambia con el chat abierto (el panel lateral tapa la tarjeta y no se podría pulsar) */}
        <button
          type="button"
          className="hv"
          onClick={onOpenChat}
          style={{
            display: "inline-flex",
            alignItems: "center",
            gap: 6,
            padding: "6px 11px",
            borderRadius: 7,
            border: "1px solid var(--line)",
            background: "var(--bg)",
            color: "var(--fg)",
            fontWeight: 500,
            fontSize: 12,
          }}
          title={
            a.unread_for_user > 0
              ? L(
                  `${a.unread_for_user} mensaje(s) de ${a.name} sin leer`,
                  `${a.unread_for_user} unread message(s) from ${a.name}`,
                )
              : undefined
          }
        >
          <span>
            {a.delivery === "none" ? L("Notas", "Notes") : L("Chat", "Chat")}
          </span>
          {a.unread_for_user > 0 && (
            <span
              className="mono"
              style={{
                fontSize: 10,
                padding: "0 5px",
                borderRadius: 999,
                background: "#F05252",
                color: "#0B0D11",
                fontWeight: 600,
              }}
            >
              {a.unread_for_user}
            </span>
          )}
        </button>
        <span
          style={{
            marginLeft: "auto",
            display: "inline-flex",
            alignItems: "center",
            gap: 6,
            fontSize: 11,
            color: "var(--muted)",
          }}
        >
          {a.enabled
            ? L("disponible", "available")
            : L("desactivado", "disabled")}
          <Switch
            on={a.enabled}
            label={L(
              `${a.name} disponible para relevos`,
              `${a.name} available for handoffs`,
            )}
            onToggle={toggle}
          />
        </span>
      </div>
    </div>
  );
}
