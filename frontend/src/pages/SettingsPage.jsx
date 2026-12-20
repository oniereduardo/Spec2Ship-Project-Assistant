import { useEffect, useMemo, useState } from "react";
import { api, setBaseUrl } from "@/core/api";
import { useData, useLive, useToast } from "@/core/live";
import { useSettings } from "@/core/settings";
import { ago } from "@/shared/utils/util";
import { useT } from "@/core/i18n";
import { useFlashSuccess } from "@/shared/utils/motion";
import AnalyzersSection from "@/features/projects/components/AnalyzersSection";
import { useConfirm } from "@/shared/components/Confirm";
import { PairBrowser, usePanelSession } from "@/shared/components/PairBrowser";
import { Isotype } from "@/shared/components/Brand";
import Icon, { PlayIcon } from "@/shared/components/Icons";
import PathBrowseButton from "@/shared/components/PathBrowseButton";
import InfoNote from "@/shared/components/InfoNote";
import ConnectorModal from "@/features/integrations/components/ConnectorModal";
import EgressFields, { TokenHint } from "@/features/integrations/components/EgressFields";
import {
  apiFieldErrors,
  routeForm,
  routePayload,
  routeSummary,
  validateRoute,
} from "@/features/integrations/utils/egress";
import ApiManagersPanel from "@/features/integrations/components/ApiManagersPanel";
import OutboundRulesPanel from "@/features/integrations/components/OutboundRulesPanel";
import AddProjectModal from "@/features/projects/components/AddProjectModal";
import DeleteProjectModal from "@/features/projects/components/DeleteProjectModal";
import TeamRolesPanel from "@/features/projects/components/TeamRolesPanel";
import ProjectInfoModal from "@/features/projects/components/ProjectInfoModal";
import { UpdateCard } from "@/features/settings/components/UpdateManager";
import { DatabaseCard } from "@/features/settings/components/DatabaseCard";
import { AgentModal, HookPreviewModal } from "@/features/agents/components/AgentModals";
import { Btn, Seg, inputStyle } from "@/shared/components/Form";
import {
  AGENT_COLORS,
  AUTO_DELIVERY_TYPES,
  AgentAvatar,
  Card,
  CardHead,
  CardRow,
  ChipInput,
  DeliveryBadge,
  IntegrationItem,
  IntegrationLogo,
  ProjectIcon,
  ResultConsole,
  StackBadges,
  Switch,
} from "@/shared/components/Shared";

const LOCAL_URL = /^https?:\/\/(localhost|127\.0\.0\.1|\[::1\])(:\d+)?$/;

const TABS = [
  ["general", "General", "General", "gear"],
  ["agents", "Conectar agente", "Connect agent", "robot"],
  ["configure-agents", "Configurar agentes", "Configure agents", "code"],
  ["integrations", "Integraciones", "Integrations", "plug"],
  [
    "configure-integrations",
    "Configurar integraciones",
    "Configure integrations",
    "code",
  ],
  ["report-design", "Diseño de artefactos", "Artifacts design", "fileText"],
  ["analyzers", "Analizadores", "Analyzers", "network"],
  ["system", "Sistema", "System", "monitor"],
  ["trash", "Papelera", "Trash", "trash"],
  ["backup", "Copias de seguridad", "Backups", "archive"],
];

const ARG_TO_TAB = {
  general: "general",
  notifications: "general",
  agents: "agents",
  "configure-agents": "configure-agents",
  integrations: "integrations",
  "configure-integrations": "configure-integrations",
  gitlab: "integrations",
  github: "integrations",
  basecamp: "configure-integrations",
  report: "report-design",
  "report-design": "report-design",
  analyzers: "analyzers",
  system: "system",
  trash: "trash",
  backup: "backup",
};

const CHECK_LABELS_EN = {
  notifications: "System notifications",
  credentials: "Secure credential storage",
  pdf: "Export to PDF",
  git: "Git",
  node: "Node.js (dashboard & connectors)",
};

const MESES_ES = [
  "enero",
  "febrero",
  "marzo",
  "abril",
  "mayo",
  "junio",
  "julio",
  "agosto",
  "septiembre",
  "octubre",
  "noviembre",
  "diciembre",
];
const MESES_EN = [
  "January",
  "February",
  "March",
  "April",
  "May",
  "June",
  "July",
  "August",
  "September",
  "October",
  "November",
  "December",
];

export default function Settings({
  allProjects,
  setCrumb,
  openOnboarding,
  theme,
  setTheme,
  arg,
  go,
}) {
  const { en, L } = useT();
  const [tab, setTab] = useState(() => ARG_TO_TAB[arg] ?? "general");
  useEffect(() => {
    if (arg && ARG_TO_TAB[arg]) setTab(ARG_TO_TAB[arg]);
    if (arg === "notifications") {
      setTimeout(
        () =>
          document
            .getElementById("set-notifications")
            ?.scrollIntoView({ block: "start", behavior: "smooth" }),
        150,
      );
    }
  }, [arg]);
  useEffect(() => {
    const hit = TABS.find((x) => x[0] === tab);
    setCrumb(
      `${L("ajustes", "settings")} / ${(hit ? (en ? hit[2] : hit[1]) : tab).toLowerCase()}`,
    );
  }, [tab, setCrumb, en]); // eslint-disable-line react-hooks/exhaustive-deps

  const { data: trash } = useData("/api/trash", ["task", "artifact", "trash"]);
  const { data: ints, reload: reloadInts } = useData("/api/integrations", [
    "integration",
  ]);
  const trashCount =
    (trash?.tasks?.length ?? 0) + (trash?.artifacts?.length ?? 0);
  const intErrorCount = (ints?.integrations ?? []).filter(
    (i) => i.status === "error",
  ).length;

  const pickTab = (id) => {
    setTab(id);
    go?.("settings", id === "general" ? "" : id);
  };

  return (
    <section
      style={{
        padding: "20px 20px 56px",
        display: "flex",
        justifyContent: "center",
      }}
    >
      <div
        style={{
          width: "100%",
          maxWidth: 1080,
          display: "flex",
          gap: 22,
          alignItems: "flex-start",
          flexWrap: "wrap",
        }}
      >
        <nav
          aria-label={L("Secciones de ajustes", "Settings sections")}
          style={{
            flex: "0 0 216px",
            width: 216,
            display: "flex",
            flexDirection: "column",
            gap: 3,
            position: "sticky",
            top: 18,
          }}
        >
          {TABS.map(([id, esL, enL, icon]) => {
            const on = tab === id;
            return (
              <button
                key={id}
                type="button"
                className={`nav hv ${on ? "on" : ""}`}
                onClick={() => pickTab(id)}
                aria-current={on ? "page" : undefined}
                style={{
                  display: "flex",
                  alignItems: "center",
                  gap: 9,
                  padding: "8px 11px",
                  borderRadius: 7,
                  color: on ? "var(--fg)" : "var(--muted)",
                  textAlign: "left",
                  fontSize: 13,
                }}
              >
                <Icon name={icon} size={15} />
                <span style={{ flex: 1 }}>{en ? enL : esL}</span>
                {id === "integrations" && intErrorCount > 0 && (
                  <span
                    className="mono"
                    style={{
                      fontSize: 10,
                      padding: "1px 6px",
                      borderRadius: 999,
                      background: "rgba(240,82,82,.16)",
                      color: "#F05252",
                    }}
                  >
                    {intErrorCount}
                  </span>
                )}
                {id === "trash" && trashCount > 0 && (
                  <span
                    className="mono"
                    style={{ fontSize: 10.5, color: "var(--muted)" }}
                  >
                    {trashCount}
                  </span>
                )}
              </button>
            );
          })}
        </nav>

        <div
          style={{
            flex: "1 1 540px",
            minWidth: 0,
            display: "flex",
            flexDirection: "column",
            gap: 18,
          }}
        >
          {tab === "general" && (
            <GeneralSection
              allProjects={allProjects}
              openOnboarding={openOnboarding}
              theme={theme}
              setTheme={setTheme}
            />
          )}
          {tab === "agents" && <AgentsSection />}
          {tab === "configure-agents" && (
            <ConfigureAgentsSection goTab={pickTab} />
          )}
          {tab === "integrations" && <IntegrationsSection />}
          {tab === "configure-integrations" && (
            <ConfigureIntegrationsSection
              goTab={pickTab}
              allProjects={allProjects}
            />
          )}
          {tab === "report-design" && <ReportDesignSection />}
          {tab === "analyzers" && <AnalyzersSection />}
          {tab === "system" && <SystemSection />}
          {tab === "trash" && <TrashCard allProjects={allProjects} />}
          {tab === "backup" && <BackupCard />}
        </div>
      </div>
    </section>
  );
}

// ── 1. General ──────────────────────────────────────────────────────────────

// S2S-108: hook pre-commit opcional para todos los proyectos: un agente no puede commitear archivos reservados por otro
function GitGuardRow() {
  const { L } = useT();
  const toast = useToast();
  const [g, setG] = useState(null);
  const [busy, setBusy] = useState(false);
  useEffect(() => {
    let alive = true;
    api.get("/api/git-guard").then((r) => alive && setG(r)).catch(() => {});
    return () => {
      alive = false;
    };
  }, []);
  const toggle = async () => {
    if (!g || busy) return;
    setBusy(true);
    try {
      const r = await api.put("/api/git-guard", { enabled: !g.enabled });
      setG(r);
      const n = r.projects.filter((p) => p.enabled).length;
      toast(
        r.enabled ? L("Protección activada", "Protection enabled") : L("Protección desactivada", "Protection disabled"),
        r.enabled ? L(`${n} proyecto${n === 1 ? "" : "s"}`, `${n} project${n === 1 ? "" : "s"}`) : undefined,
      );
    } catch (e) {
      toast(L("No se pudo cambiar", "Could not change"), e.message, true);
    } finally {
      setBusy(false);
    }
  };
  const foreign = g?.foreign_hooks ?? [];
  const foreignMsg = g?.foreign_commit_msg_hooks ?? []; // S2S-099
  return (
    <CardRow
      title={L("Proteger archivos reservados en los commits", "Protect reserved files on commit")}
      sub={
        <>
          {L(
            "Un agente no puede commitear archivos reservados por la tarea en implementación de otro agente, ni hacer commits de una tarea cuyo contexto de la memoria nunca recibió (se le entrega y vuelve a intentarlo). Los commits hechos por un usuario solo reciben un aviso.",
            "An agent cannot commit files reserved by another agent's task in progress, nor commit to a task whose memory context it never received (it gets the context and tries again). The user's commits only receive a warning.",
          )}
          {g?.enabled && foreign.length > 0 && (
            <span style={{ display: "block", marginTop: 6, color: "#F0B429" }}>
              {L(
                `Sin proteger por tener un hook pre-commit propio (no se sobrescribe): ${foreign.join(", ")}. Añádele esta línea:`,
                `Not protected because it has its own pre-commit hook (not overwritten): ${foreign.join(", ")}. Add this line to it:`,
              )}{" "}
              <code className="mono" style={{ fontSize: 11 }}>{g.manual_line}</code>
            </span>
          )}
          {g?.enabled && foreignMsg.length > 0 && (
            <span style={{ display: "block", marginTop: 6, color: "#F0B429" }}>
              {L(
                `Sin Memory-First en los commits por tener un hook commit-msg propio (no se sobrescribe): ${foreignMsg.join(", ")}. Añádele esta línea:`,
                `No Memory-First check on commits because it has its own commit-msg hook (not overwritten): ${foreignMsg.join(", ")}. Add this line to it:`,
              )}{" "}
              <code className="mono" style={{ fontSize: 11 }}>{g.commit_msg_manual_line}</code>
            </span>
          )}
        </>
      }
    >
      <Switch
        on={!!g?.enabled}
        locked={!g || busy}
        label={L("Proteger archivos reservados en los commits", "Protect reserved files on commit")}
        onToggle={toggle}
      />
    </CardRow>
  );
}

function GeneralSection({ allProjects, openOnboarding, theme, setTheme }) {
  const { L } = useT();
  const { settings: s, update, regenToken, reload } = useSettings();
  const session = usePanelSession();
  const live = useLive();
  const toast = useToast();
  const confirm = useConfirm();
  const [url, setUrl] = useState(s.backend_url ?? "");
  const [showToken, setShowToken] = useState(false);
  useEffect(() => {
    setUrl(s.backend_url ?? "");
  }, [s.backend_url]);

  const notif = {
    enabled: false,
    questions: true,
    reviews: true,
    tests: true,
    done: false,
    ...(s.notifications ?? {}),
  };
  const [perm, setPerm] = useState(() =>
    typeof Notification === "undefined"
      ? "unsupported"
      : Notification.permission,
  );
  const [testingNotif, setTestingNotif] = useState(false);
  const [inspectProject, setInspectProject] = useState(null);
  const [addProjectOpen, setAddProjectOpen] = useState(false);
  const [deleteProjectTarget, setDeleteProjectTarget] = useState(null);
  const toggleNotif = async () => {
    if (!notif.enabled && perm !== "granted" && perm !== "unsupported") {
      const r = await Notification.requestPermission();
      setPerm(r);
    }
    save(
      { notifications: { enabled: !notif.enabled } },
      notif.enabled
        ? L("Avisos desactivados", "Notifications disabled")
        : L("Avisos activados", "Notifications enabled"),
    );
  };
  const sendTestNotif = async () => {
    setTestingNotif(true);
    const body = L(
      "Así se verán los avisos.",
      "This is how notifications will appear.",
    );
    let browserSent = false;
    if (
      typeof Notification !== "undefined" &&
      Notification.permission === "granted"
    ) {
      try {
        new Notification("Spec2Ship Project Assistant", {
          body,
          tag: `s2s-test-${Date.now()}`,
        });
        browserSent = true;
      } catch {
        /* ignorar si el navegador requiere service worker */
      }
    }
    try {
      await api.post("/api/actions/notify", {
        title: "Spec2Ship Project Assistant",
        message: body,
      });
      toast(
        L("Aviso de prueba enviado", "Test notification sent"),
        browserSent
          ? L("sistema y navegador", "OS and browser")
          : L("aviso nativo del sistema", "native OS notification"),
      );
    } catch (e) {
      if (browserSent)
        toast(
          L("Aviso de prueba enviado", "Test notification sent"),
          L("solo en el navegador", "browser only"),
        );
      else
        toast(
          L("No se pudo enviar el aviso", "Could not send notification"),
          e.message,
          true,
        );
    } finally {
      setTestingNotif(false);
    }
  };

  const save = async (patch, msg) => {
    try {
      await update(patch);
      toast(msg || L("Ajuste guardado", "Setting saved"));
    } catch (e) {
      toast(L("No se pudo guardar", "Could not save"), e.message, true);
    }
  };
  const saveUrl = async () => {
    const v = url.trim().replace(/\/$/, "");
    if (v === s.backend_url) return;
    if (!LOCAL_URL.test(v)) {
      toast(
        L("Solo direcciones locales", "Local addresses only"),
        "localhost / 127.0.0.1",
        true,
      );
      setUrl(s.backend_url);
      return;
    }
    await save(
      { backend_url: v },
      L("URL del backend guardada", "Backend URL saved"),
    );
    setBaseUrl(v);
  };
  const onRegen = async () => {
    const ok = await confirm({
      always: true,
      danger: true,
      ok: L("Regenerar clave", "Regenerate key"),
      title: L("¿Regenerar la clave de acceso?", "Regenerate access key?"),
      detail: L(
        "Los agentes que usen una clave fijada a mano deberán actualizarla. Los demás se actualizan solos.",
        "Agents using a hardcoded key will need to update it. Others update automatically.",
      ),
      prefix: "POST",
      command: "/api/settings/token",
    });
    if (!ok) return;
    try {
      await regenToken();
      setShowToken(true);
      toast(
        L("Clave regenerada", "Access key regenerated"),
        L("configuración local actualizada", "local settings updated"),
      );
    } catch (e) {
      toast(L("No se pudo regenerar", "Could not regenerate"), e.message, true);
    }
  };

  const token = s.token ?? "";
  const tokenShown = showToken
    ? token
    : token
      ? `${token.slice(0, 9)}••••••••••••${token.slice(-4)}`
      : session.sessions
        ? L(
            "oculta · empareja este navegador para verla",
            "hidden · pair this browser to view it",
          )
        : "—";
  const unpair = async () => {
    try {
      await api.del("/api/panel/session");
      session.reload();
      reload?.();
      toast(
        L("Navegador desemparejado", "Browser unpaired"),
        L("ya no puede confirmar acciones", "it can no longer confirm actions"),
      );
    } catch (e) {
      toast(L("No se pudo desemparejar", "Could not unpair"), e.message, true);
    }
  };
  const revokeAll = async () => {
    const ok = await confirm({
      always: true,
      danger: true,
      ok: L("Cerrar sesiones", "Revoke sessions"),
      title: L(
        "¿Cerrar todas las sesiones del panel?",
        "Revoke all panel sessions?",
      ),
      detail: L(
        "Todos los navegadores, también este, tendrán que emparejarse otra vez para confirmar acciones.",
        "Every browser, this one included, will have to pair again to confirm actions.",
      ),
      prefix: "POST",
      command: "/api/panel/sessions/revoke",
    });
    if (!ok) return;
    try {
      const r = await api.post("/api/panel/sessions/revoke");
      session.reload();
      reload?.();
      toast(L("Sesiones cerradas", "Sessions revoked"), String(r.revoked));
    } catch (e) {
      toast(L("No se pudieron cerrar", "Could not revoke"), e.message, true);
    }
  };
  const hidden = new Set(s.hidden_projects ?? []);
  const offline = !!live.offline;
  const transportLabel =
    live.transport === "sse" ? "SSE" : `polling ${live.pollS} s`;
  const permLabels = {
    granted: L("Permitido", "Allowed"),
    denied: L(
      "solo sistema (bloqueado en navegador)",
      "OS only (blocked in browser)",
    ),
    default: L("sin permiso en navegador", "browser permission not set"),
    unsupported: L("solo sistema", "OS only"),
  };

  return (
    <>
      <Card>
        <CardHead
          title={L("Conexión", "Connection")}
          sub={L(
            "Cómo habla el panel con el backend local de Spec2Ship.",
            "How the dashboard connects to the local Spec2Ship backend.",
          )}
          right={
            <span
              className="mono"
              style={{
                display: "inline-flex",
                alignItems: "center",
                gap: 7,
                fontSize: 11,
                padding: "4px 9px",
                borderRadius: 999,
                border: "1px solid var(--line)",
                background: "var(--bg)",
              }}
            >
              <span
                style={{
                  width: 7,
                  height: 7,
                  borderRadius: "50%",
                  background: offline ? "#F05252" : "#2FB67C",
                }}
              />
              {offline
                ? L("Sin conexión · ECONNREFUSED", "Offline · ECONNREFUSED")
                : `${L("Conectado", "Connected")} · ${live.latency ?? "–"} ms · ${transportLabel}`}
            </span>
          }
        />
        <CardRow
          title={
            <label htmlFor="set-url">
              {L("URL del backend", "Backend URL")}
            </label>
          }
          sub={L(
            "Solo direcciones locales. El panel no acepta hosts remotos.",
            "Local addresses only. Remote hosts are rejected.",
          )}
        >
          <input
            id="set-url"
            className="mono"
            value={url}
            onChange={(e) => setUrl(e.target.value)}
            onBlur={saveUrl}
            onKeyDown={(e) => e.key === "Enter" && e.currentTarget.blur()}
            style={{
              width: 280,
              maxWidth: "100%",
              padding: "7px 10px",
              borderRadius: 7,
              border: "1px solid var(--line)",
              background: "var(--bg)",
              fontSize: 12,
              outline: "none",
            }}
          />
        </CardRow>
        <CardRow
          title={L("Clave de acceso", "Access key")}
          sub={L(
            "Se utiliza para autenticar cada operación de escritura desde los agentes locales.",
            "Used to authenticate every write operation from local agents.",
          )}
        >
          <div
            style={{
              display: "flex",
              alignItems: "center",
              gap: 6,
              flexWrap: "wrap",
            }}
          >
            <span
              className="mono"
              style={{
                fontSize: 12,
                padding: "7px 10px",
                borderRadius: 7,
                border: "1px solid var(--line)",
                background: "var(--bg)",
                minWidth: 220,
              }}
            >
              {tokenShown}
            </span>
            <button
              type="button"
              className="hv"
              onClick={() => setShowToken((v) => !v)}
              style={{
                padding: "6px 10px",
                borderRadius: 7,
                border: "1px solid var(--line)",
                fontSize: 12,
              }}
            >
              {showToken ? L("Ocultar", "Hide") : L("Mostrar", "Show")}
            </button>
            <button
              type="button"
              className="hv"
              onClick={() => {
                try {
                  navigator.clipboard.writeText(token);
                } catch {
                  /* */
                }
                toast(
                  L("Clave copiada", "Key copied"),
                  L("portapapeles", "clipboard"),
                );
              }}
              style={{
                padding: "6px 10px",
                borderRadius: 7,
                border: "1px solid var(--line)",
                fontSize: 12,
              }}
            >
              {L("Copiar", "Copy")}
            </button>
            <button
              type="button"
              className="hv"
              onClick={onRegen}
              style={{
                padding: "6px 10px",
                borderRadius: 7,
                border: "1px solid rgba(240,82,82,.4)",
                color: "#F05252",
                fontSize: 12,
              }}
            >
              {L("Regenerar", "Regenerate")}
            </button>
          </div>
        </CardRow>
        <CardRow
          title={L("Este navegador", "This browser")}
          sub={
            session.paired
              ? L(
                  `Emparejado: puede confirmar acciones externas y del repositorio. La sesión dura ${session.days} días.`,
                  `Paired: it can confirm external and repository actions. The session lasts ${session.days} days.`,
                )
              : L(
                  "Sin emparejar: no puede confirmar acciones externas ni del repositorio. Los agentes nunca pueden.",
                  "Not paired: it cannot confirm external or repository actions. Agents never can.",
                )
          }
        >
          <div
            style={{
              display: "flex",
              alignItems: "center",
              gap: 6,
              flexWrap: "wrap",
              justifyContent: "flex-end",
            }}
          >
            {session.paired ? (
              <>
                <span
                  className="mono"
                  style={{
                    fontSize: 11,
                    padding: "4px 9px",
                    borderRadius: 999,
                    border: "1px solid rgba(47,182,124,.4)",
                    color: "#2FB67C",
                  }}
                >
                  ✓ {L("Emparejado", "Paired")}
                </span>
                <button
                  type="button"
                  className="hv"
                  onClick={unpair}
                  style={{
                    padding: "6px 10px",
                    borderRadius: 7,
                    border: "1px solid var(--line)",
                    fontSize: 12,
                  }}
                >
                  {L("Desemparejar", "Unpair")}
                </button>
              </>
            ) : (
              <PairBrowser intro={false} onPaired={session.reload} />
            )}
            {session.sessions > 0 && (
              <button
                type="button"
                className="hv"
                onClick={revokeAll}
                style={{
                  padding: "6px 10px",
                  borderRadius: 7,
                  border: "1px solid rgba(240,82,82,.4)",
                  color: "#F05252",
                  fontSize: 12,
                }}
              >
                {L(
                  `Cerrar todas (${session.sessions})`,
                  `Revoke all (${session.sessions})`,
                )}
              </button>
            )}
          </div>
        </CardRow>
        <CardRow
          title={L("Actualización en vivo", "Live updates")}
          sub={L(
            "Al instante (SSE) recibe los cambios sin esperar; periódico es el respaldo.",
            "Instant (SSE) receives changes immediately; periodic polling is the fallback.",
          )}
        >
          <Seg
            label={L("Transporte", "Transport")}
            value={s.transport ?? "sse"}
            options={[
              ["sse", L("Al instante (SSE)", "Instant (SSE)")],
              ["poll", L("Periódica", "Periodic")],
            ]}
            onChange={(v) =>
              save(
                { transport: v },
                `${L("Transporte", "Transport")}: ${v === "sse" ? "SSE" : "polling"}`,
              )
            }
          />
        </CardRow>
        <CardRow
          title={L("Intervalo periódico", "Polling interval")}
          sub={
            s.transport === "poll"
              ? L("Activo", "Active")
              : L("Solo se usa si SSE falla", "Used only if SSE falls back")
          }
          last
        >
          <Seg
            label={L("Intervalo", "Interval")}
            value={String(s.poll_s ?? 3)}
            options={[
              ["2", "2 s"],
              ["3", "3 s"],
              ["5", "5 s"],
            ]}
            onChange={(v) =>
              save(
                { poll_s: Number(v) },
                `${L("Intervalo", "Interval")}: ${v} s`,
              )
            }
          />
        </CardRow>
      </Card>

      <Card>
        <CardHead
          title={L("Proyectos", "Projects")}
          sub={L(
            "Ocultar un proyecto lo saca del tablero y de los filtros, no lo borra.",
            "Hiding a project removes it from the board and filters without deleting it.",
          )}
          right={
            <button
              type="button"
              className="hv"
              onClick={() => setAddProjectOpen(true)}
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
              <Icon name="plus" size={12} stroke={2.2} />
              {L("Añadir proyecto", "Add project")}
            </button>
          }
        />
        {allProjects.map((p, i) => {
          const visible = !hidden.has(p.id);
          return (
            <div
              key={p.id}
              style={{
                display: "flex",
                alignItems: "center",
                gap: 12,
                padding: "11px 18px",
                borderBottom:
                  i === allProjects.length - 1 ? 0 : "1px solid var(--line)",
                flexWrap: "wrap",
              }}
            >
              <button
                type="button"
                className="hv"
                onClick={() => setInspectProject(p)}
                title={L(
                  "Ver información y editar imagen del proyecto",
                  "View project information and edit image",
                )}
                style={{
                  display: "flex",
                  alignItems: "center",
                  gap: 10,
                  flex: 1,
                  minWidth: 160,
                  padding: "4px 6px",
                  margin: "-4px -6px",
                  borderRadius: 8,
                  textAlign: "left",
                }}
              >
                <ProjectIcon project={p} size={24} />
                <span style={{ fontWeight: 500 }} className="trunc">
                  {p.name}
                </span>
              </button>
              <StackBadges stack={p.stack} size={17} align="right" />
              <button
                type="button"
                className="hv"
                onClick={() => setInspectProject(p)}
                style={{
                  padding: "5px 9px",
                  borderRadius: 6,
                  border: "1px solid var(--line)",
                  fontSize: 11.5,
                  color: "var(--muted)",
                }}
              >
                {L("Detalles", "Details")}
              </button>
              <button
                type="button"
                className="hv"
                onClick={() => setDeleteProjectTarget(p)}
                title={L(
                  `Eliminar ${p.name} de Spec2Ship`,
                  `Delete ${p.name} from Spec2Ship`,
                )}
                aria-label={L(
                  `Eliminar ${p.name}`,
                  `Delete ${p.name}`,
                )}
                style={{
                  display: "inline-flex",
                  alignItems: "center",
                  justifyContent: "center",
                  width: 28,
                  height: 28,
                  borderRadius: 6,
                  border: "1px solid rgba(240, 82, 82, 0.35)",
                  color: "#F05252",
                }}
              >
                <Icon name="trash" size={13} stroke={2} />
              </button>
              <Switch
                on={visible}
                label={L(
                  `Mostrar ${p.name} en el panel`,
                  `Show ${p.name} in dashboard`,
                )}
                onToggle={() => {
                  const next = visible
                    ? [...hidden, p.id]
                    : [...hidden].filter((x) => x !== p.id);
                  save(
                    { hidden_projects: next },
                    visible
                      ? L(
                          `${p.short} oculto del panel`,
                          `${p.short} hidden from dashboard`,
                        )
                      : L(
                          `${p.short} visible en el panel`,
                          `${p.short} visible in dashboard`,
                        ),
                  );
                }}
              />
            </div>
          );
        })}
        {!allProjects.length && (
          <div style={{ padding: 18, color: "var(--muted)" }}>
            {L(
              "Aún no hay proyectos registrados.",
              "No projects registered yet.",
            )}
          </div>
        )}
      </Card>

      {inspectProject && (
        <ProjectInfoModal
          project={inspectProject}
          onClose={() => setInspectProject(null)}
        />
      )}
      {addProjectOpen && (
        <AddProjectModal
          projects={allProjects}
          onClose={() => setAddProjectOpen(false)}
        />
      )}
      {deleteProjectTarget && (
        <DeleteProjectModal
          project={deleteProjectTarget}
          onClose={() => setDeleteProjectTarget(null)}
          onDeleted={() => reload?.()}
        />
      )}

      <Card>
        <CardHead
          title={L("Equipo y roles por proyecto", "Team & project roles")}
          sub={L(
            "Asigna roles (arquitecto, backend, frontend, QA, PM…) para adaptar el contexto de ContextBuilder.",
            "Assign roles (architect, backend, frontend, QA, PM…) to tailor ContextBuilder context.",
          )}
        />
        <TeamRolesPanel projects={allProjects} />
      </Card>

      <Card>
        <CardHead
          title={L("Flujo con los agentes", "Agent workflow")}
          sub={L(
            "Cuándo debe esperar el agente tu visto bueno antes de implementar.",
            "When an agent must wait for your plan approval before implementing.",
          )}
        />
        <CardRow
          title={L("Asignar tareas automáticamente", "Assign tasks automatically")}
          sub={L(
            "Las tareas sin agente van al agente activo con el rol que necesitan; si está inactivo, al activo disponible. Nunca a un agente deshabilitado.",
            "Tasks without an agent go to the active agent with the role they need; if inactive, to the available active agent. Never to a disabled agent.",
          )}
        >
          <Switch
            on={s.auto_assign ?? true}
            label={L("Asignar tareas automáticamente", "Assign tasks automatically")}
            onToggle={() =>
              save(
                { auto_assign: !(s.auto_assign ?? true) },
                L("Asignación automática actualizada", "Automatic assignment updated"),
              )
            }
          />
        </CardRow>
        <GitGuardRow />
        <CardRow
          title={L("Requerir aprobación del plan", "Require plan approval")}
          last
          sub={
            s.plan_review === "never"
              ? L(
                  "Los agentes implementan sin esperar.",
                  "Agents implement without waiting.",
                )
              : s.plan_review === "always"
                ? L(
                    "Todas las tareas esperan tu aprobación (orch claim queda bloqueado hasta entonces).",
                    "All tasks wait for your approval (orch claim is blocked until approved).",
                  )
                : L(
                    "Solo las tareas de complejidad alta y crítica esperan tu aprobación.",
                    "Only high and critical complexity tasks wait for approval.",
                  )
          }
        >
          <Seg
            label={L("Aprobación", "Approval")}
            value={s.plan_review ?? "high"}
            options={[
              ["never", L("Nunca", "Never")],
              ["high", L("Alta y crítica", "High & critical")],
              ["always", L("Siempre", "Always")],
            ]}
            onChange={(v) =>
              save(
                { plan_review: v },
                L("Aprobación del plan actualizada", "Plan approval updated"),
              )
            }
          />
        </CardRow>
      </Card>

      <div id="set-notifications" style={{ scrollMarginTop: 16 }}>
        <Card>
          <CardHead
            title={L("Notificaciones", "Notifications")}
            sub={L(
              "En el navegador si el panel está en otra pestaña, y en el sistema cuando el panel está cerrado.",
              "In the browser when the dashboard is in another tab, and via OS when closed.",
            )}
            right={
              <span
                className="mono"
                style={{
                  fontSize: 11,
                  color:
                    perm === "granted"
                      ? "#2FB67C"
                      : perm === "denied"
                        ? "#F05252"
                        : "var(--muted)",
                }}
              >
                {permLabels[perm]}
              </span>
            }
          />
          <CardRow
            title={L("Activar notificaciones", "Enable notifications")}
            sub={
              perm === "denied"
                ? L(
                    "El navegador bloqueó los suyos, pero seguirás recibiendo avisos del sistema con el panel cerrado.",
                    "Browser notifications are blocked, but OS notifications still work when closed.",
                  )
                : L(
                    "Se envían en el navegador con el panel abierto y en el sistema cuando está cerrado.",
                    "Sent in the browser while open and via OS when closed.",
                  )
            }
          >
            <Switch
              on={notif.enabled}
              label={L("Activar notificaciones", "Enable notifications")}
              onToggle={toggleNotif}
            />
          </CardRow>
          {[
            [
              "questions",
              L(
                "Un agente te escribe o te pregunta algo",
                "An agent messages or asks you a question",
              ),
            ],
            [
              "reviews",
              L(
                "Un plan espera tu aprobación",
                "A plan is waiting for your approval",
              ),
            ],
            ["tests", L("Fallan los tests de una tarea", "Task tests fail")],
            ["done", L("Una tarea se completa", "A task is completed")],
          ].map(([k, l]) => (
            <CardRow key={k} title={l}>
              <Switch
                on={notif[k]}
                locked={!notif.enabled}
                label={l}
                onToggle={() =>
                  notif.enabled && save({ notifications: { [k]: !notif[k] } })
                }
              />
            </CardRow>
          ))}
          <CardRow
            title={L("Probar", "Test")}
            last
            sub={L(
              "Envía una notificación nativa del sistema (y del navegador si tiene permiso).",
              "Sends a native OS notification (and a browser one if permitted).",
            )}
          >
            <Btn
              type="button"
              loading={testingNotif}
              onClick={sendTestNotif}
              style={{ padding: "6px 10px", fontSize: 12 }}
            >
              {L("Enviar aviso de prueba", "Send test notification")}
            </Btn>
          </CardRow>
        </Card>
      </div>

      <Card>
        <CardHead
          title={L("Seguridad de ejecución", "Run safety")}
          sub={L(
            "El panel puede lanzar comandos en tu máquina. Estos límites evitan que otra web los dispare.",
            "The dashboard can run local commands. These guardrails prevent other websites from triggering them.",
          )}
        />
        <CardRow
          title={L(
            "Confirmar antes de ejecutar conectores y acciones",
            "Confirm before running connectors and actions",
          )}
          sub={L(
            "Muestra el comando exacto y pide confirmación antes de lanzarlo.",
            "Shows the exact command and asks for confirmation before running.",
          )}
        >
          <Switch
            on={s.confirm_run !== false}
            label={L("Confirmar antes de ejecutar", "Confirm before running")}
            onToggle={() =>
              save(
                { confirm_run: s.confirm_run === false },
                s.confirm_run === false
                  ? L("Confirmación activada", "Confirmation enabled")
                  : L("Confirmación desactivada", "Confirmation disabled"),
              )
            }
          />
        </CardRow>
        <CardRow
          title={L("Escuchar solo en 127.0.0.1", "Listen on 127.0.0.1 only")}
          badge={L("BLOQUEADO", "LOCKED")}
          sub={L(
            "Exponer el backend a la red permitiría ejecutar comandos desde otros equipos.",
            "Exposing the backend to the network would allow remote command execution.",
          )}
        >
          <Switch
            on
            locked
            label={L("Escuchar solo en localhost", "Listen on localhost only")}
            onToggle={() =>
              toast(
                L("Este ajuste está bloqueado", "This setting is locked"),
                L("protege la ejecución local", "protects local execution"),
              )
            }
          />
        </CardRow>
        <CardRow
          title={L(
            "Rechazar peticiones de otros orígenes",
            "Block requests from other origins",
          )}
          badge={L("BLOQUEADO", "LOCKED")}
          last
          sub={
            <>
              {L("Valida ", "Validates ")}
              <span className="mono">Origin</span>
              {L(" y ", " and ")}
              <span className="mono">Host</span>
              {L(", y exige la cabecera ", ", and requires the ")}
              <span className="mono">X-Orchestrator-Client</span>
              {L(".", " header.")}
            </>
          }
        >
          <Switch
            on
            locked
            label={L("Rechazar otros orígenes", "Block other origins")}
            onToggle={() =>
              toast(
                L("Este ajuste está bloqueado", "This setting is locked"),
                L("protege la ejecución local", "protects local execution"),
              )
            }
          />
        </CardRow>
      </Card>

      <div
        style={{
          display: "grid",
          gridTemplateColumns: "repeat(auto-fit, minmax(290px, 1fr))",
          gap: 18,
        }}
      >
        <Card>
          <CardHead title={L("Idioma y apariencia", "Language & appearance")} />
          <CardRow title={L("Idioma", "Language")}>
            <Seg
              label={L("Idioma", "Language")}
              value={s.language === "en" ? "en" : "es"}
              options={[
                ["es", "Español"],
                ["en", "English"],
              ]}
              onChange={(v) =>
                save(
                  { language: v },
                  v === "en"
                    ? "Language set to English"
                    : "Idioma cambiado a Español",
                )
              }
            />
          </CardRow>
          <CardRow title={L("Tema", "Theme")}>
            <Seg
              label={L("Tema", "Theme")}
              value={theme}
              options={[
                ["dark", L("Oscuro", "Dark")],
                ["light", L("Claro", "Light")],
              ]}
              onChange={(v) => {
                setTheme(v);
                update({ theme: v }).catch(() => {});
              }}
            />
          </CardRow>
          <CardRow
            title={L("Densidad", "Density")}
            sub={L("Afecta a tarjetas y tablas", "Applies to cards and tables")}
            last
          >
            <Seg
              label={L("Densidad", "Density")}
              value={s.density ?? "comfy"}
              options={[
                ["comfy", L("Cómoda", "Comfortable")],
                ["compact", L("Compacta", "Compact")],
              ]}
              onChange={(v) =>
                save(
                  { density: v },
                  v === "compact"
                    ? L("Densidad compacta", "Compact density")
                    : L("Densidad cómoda", "Comfortable density"),
                )
              }
            />
          </CardRow>
        </Card>
        <Card>
          <CardHead title={L("Atajos de teclado", "Keyboard shortcuts")} />
          <div
            style={{
              padding: "8px 18px 12px",
              display: "flex",
              flexDirection: "column",
            }}
          >
            {[
              [L("Paleta de comandos", "Command palette"), "⌘K"],
              [L("Nueva tarea (en el tablero)", "New task (on board)"), "n"],
              [L("Guardar documento", "Save document"), "⌘S"],
              [L("Cerrar panel o modal", "Close panel or modal"), "esc"],
              [L("Navegar resultados", "Navigate results"), "↑ ↓ ↵"],
            ].map(([l, k], i, a) => (
              <div
                key={l}
                style={{
                  display: "flex",
                  alignItems: "center",
                  padding: "7px 0",
                  borderBottom: i < a.length - 1 ? "1px solid var(--line)" : 0,
                }}
              >
                <span style={{ flex: 1 }}>{l}</span>
                <span
                  className="mono"
                  style={{
                    fontSize: 11,
                    padding: "1px 7px",
                    borderRadius: 4,
                    border: "1px solid var(--line)",
                  }}
                >
                  {k}
                </span>
              </div>
            ))}
          </div>
        </Card>
      </div>

      
    </>
  );
}

// ── 2. Agentes ──────────────────────────────────────────────────────────────

function AgentsSection() {
  const { en, L } = useT();
  const { data, reload } = useData("/api/agents", ["agent", "settings"]);
  const { data: roleData } = useData("/api/agents/roles", ["agent"]);
  const roleCatalog = roleData?.roles ?? [];
  const toast = useToast();
  const confirm = useConfirm();
  const [modal, setModal] = useState(null);
  const [hookModal, setHookModal] = useState(null);

  const configured = (data?.agents ?? []).filter((a) => a.configured !== false);

  const toggle = async (a) => {
    try {
      await api.patch(`/api/agents/${encodeURIComponent(a.name)}`, {
        enabled: !a.enabled,
      });
      toast(
        `${a.name} ${a.enabled ? L("desactivado", "disabled") : L("activado", "enabled")}`,
      );
      reload();
    } catch (e) {
      toast(L("No se pudo cambiar", "Could not update"), e.message, true);
    }
  };

  const remove = async (a) => {
    const ok = await confirm({
      always: true,
      danger: true,
      ok: L("Quitar agente", "Remove agent"),
      title: L(`¿Quitar a ${a.name}?`, `Remove ${a.name}?`),
      detail: L(
        "Su historial de tareas y mensajes se conserva, pero dejará de aparecer en tus agentes configurados.",
        "Its task and message history is kept, but it will no longer appear in your configured agents.",
      ),
      prefix: "DELETE",
      command: `/api/agents/config/${a.name}`,
    });
    if (!ok) return;
    try {
      await api.del(`/api/agents/config/${encodeURIComponent(a.name)}`);
      toast(
        L(`${a.name} quitado`, `${a.name} removed`),
        L("su historial se conserva", "history preserved"),
      );
      reload();
    } catch (e) {
      toast(L("No se pudo quitar", "Could not remove"), e.message, true);
    }
  };

  return (
    <>
      <Card>
        <CardHead
          title={L("Tus agentes", "Your agents")}
          sub={L(
            "Añade, activa o quita agentes aquí. Edita su rol, entrega automática, indicaciones y perfiles en Configurar agentes.",
            "Add, enable, or remove agents here. Edit their role, automatic delivery, instructions, and profiles in Configure agents.",
          )}
          right={
            <button
              type="button"
              className="btnp"
              onClick={() => setModal({})}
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
          }
        />
        {!data && (
          <div style={{ padding: 18 }}>
            <div className="skel" style={{ height: 54 }} />
          </div>
        )}
        {data && !configured.length && (
          <div style={{ padding: 18, color: "var(--muted)", fontSize: 12.5 }}>
            {L("Aún no has configurado agentes.", "No agents configured yet.")}
          </div>
        )}
        {configured.map((a, i) => (
          <div
            key={a.name}
            style={{
              display: "flex",
              alignItems: "center",
              gap: 12,
              padding: "13px 18px",
              borderBottom:
                i === configured.length - 1 ? 0 : "1px solid var(--line)",
              flexWrap: "wrap",
              opacity: a.enabled ? 1 : 0.65,
            }}
          >
            <AgentAvatar
              name={a.name}
              color={a.color || "#8B93A1"}
              presence={a.presence}
              size={34}
            />
            <div style={{ flex: 1, minWidth: 180 }}>
              <div
                style={{
                  display: "flex",
                  alignItems: "center",
                  gap: 8,
                  flexWrap: "wrap",
                }}
              >
                <span style={{ fontWeight: 600 }}>{a.name}</span>
                <DeliveryBadge
                  delivery={a.delivery}
                  installed={a.auto_delivery}
                />
              </div>
              <div
                className="trunc"
                style={{ fontSize: 12, color: "var(--muted)", marginTop: 2 }}
              >
                {(a.roles ?? []).map((rid) => {
                  const r = roleCatalog.find((c) => c.id === rid);
                  const label = r ? (en ? r.name_en || r.name_es : r.name_es || r.name_en) : rid;
                  return (
                    <span
                      key={rid}
                      style={{ fontSize: 10.5, padding: '1px 6px', borderRadius: 6, background: 'rgba(124,124,240,.10)', color: '#A5A5F5', border: '1px solid rgba(124,124,240,.25)', display: 'inline-block', marginRight: 4 }}
                      title={a.role_legacy || label}
                    >
                      {label}
                    </span>
                  );
                })}
                {(a.roles ?? []).length === 0 && L("Sin rol definido", "No role set")}
              </div>
            </div>
            <div
              style={{
                display: "flex",
                alignItems: "center",
                gap: 6,
                flexWrap: "wrap",
              }}
            >
              <button
                type="button"
                className="hv"
                onClick={() => toggle(a)}
                style={{
                  padding: "5px 9px",
                  borderRadius: 6,
                  border: "1px solid var(--line)",
                  fontSize: 12,
                  color: "var(--muted)",
                }}
              >
                {a.enabled
                  ? L("Desactivar", "Disable")
                  : L("Activar", "Enable")}
              </button>
              <button
                type="button"
                className="hv"
                onClick={() => remove(a)}
                style={{
                  padding: "5px 9px",
                  borderRadius: 6,
                  border: "1px solid rgba(240,82,82,.4)",
                  color: "#F05252",
                  fontSize: 12,
                }}
              >
                {L("Quitar", "Remove")}
              </button>
            </div>
          </div>
        ))}
      </Card>

      {modal && (
        <AgentModal
          agent={modal.agent}
          existingNames={configured.map((a) => a.name)}
          onClose={() => setModal(null)}
          onSaved={reload}
          onOpenHook={(n, act) => setHookModal({ name: n, action: act })}
        />
      )}
      {hookModal && (
        <HookPreviewModal
          agentName={hookModal.name}
          action={hookModal.action}
          onClose={() => setHookModal(null)}
          onApplied={reload}
        />
      )}
    </>
  );
}

// ── 2b. Configurar agentes (tarjetas colapsables por agente configurado) ────

function ConfigureAgentsSection({ goTab }) {
  const { en, L } = useT();
  const { data, reload } = useData("/api/agents", ["agent", "settings"]);
  const { data: profData, reload: reloadProfiles } = useData(
    "/api/agents/profiles",
    ["agent"],
  );
  const { data: roleData } = useData("/api/agents/roles", ["agent"]);
  const [hookModal, setHookModal] = useState(null);
  const toast = useToast();
  const confirm = useConfirm();

  const configured = (data?.agents ?? []).filter((a) => a.configured !== false);
  const profiles = profData?.profiles ?? [];
  const strategies = profData?.strategies ?? [
    "claude-json",
    "antigravity-json",
    "cursor-json",
    "opencode-plugin",
    "shell-hook",
    "none",
  ];
  const roleCatalog = roleData?.roles ?? [];

  const remove = async (a) => {
    const ok = await confirm({
      always: true,
      danger: true,
      ok: L("Quitar agente", "Remove agent"),
      title: L(`¿Quitar a ${a.name}?`, `Remove ${a.name}?`),
      detail: L(
        "Su historial de tareas y mensajes se conserva, pero dejará de aparecer en tus agentes configurados.",
        "Its task and message history is kept, but it will no longer appear in your configured agents.",
      ),
      prefix: "DELETE",
      command: `/api/agents/config/${a.name}`,
    });
    if (!ok) return;
    try {
      await api.del(`/api/agents/config/${encodeURIComponent(a.name)}`);
      toast(
        L(`${a.name} quitado`, `${a.name} removed`),
        L("su historial se conserva", "history preserved"),
      );
      reload();
    } catch (e) {
      toast(L("No se pudo quitar", "Could not remove"), e.message, true);
    }
  };

  if (!data) {
    return (
      <Card>
        <div style={{ padding: 18 }}>
          <div className="skel" style={{ height: 140 }} />
        </div>
      </Card>
    );
  }

  if (configured.length === 0) {
    return (
      <Card>
        <div
          style={{
            padding: "44px 24px",
            display: "flex",
            flexDirection: "column",
            alignItems: "center",
            gap: 12,
            textAlign: "center",
          }}
        >
          <span
            style={{
              width: 46,
              height: 46,
              borderRadius: 12,
              display: "grid",
              placeItems: "center",
              background: "var(--elev)",
              color: "var(--muted)",
            }}
          >
            <Icon name="robot" size={20} />
          </span>
          <div style={{ fontWeight: 600, fontSize: 15 }}>
            {L("No hay agentes configurados", "No agents configured")}
          </div>
          <p
            style={{
              margin: 0,
              maxWidth: 440,
              fontSize: 12.5,
              color: "var(--muted)",
              lineHeight: 1.55,
            }}
          >
            {L(
              "Añade primero un agente en Ajustes › Conectar agente para editar aquí su rol, entrega automática, indicaciones y perfil declarativo.",
              "Add an agent first in Settings › Connect agent to edit its role, automatic delivery, instructions, and declarative profile here.",
            )}
          </p>
          <Btn
            primary
            type="button"
            onClick={() => goTab("agents")}
            style={{ marginTop: 4, padding: "7px 14px", fontSize: 12.5 }}
          >
            <Icon name="robot" size={13} />
            {L("Ir a Conectar agente", "Go to Connect agent")}
          </Btn>
        </div>
      </Card>
    );
  }

  return (
    <>
      {configured.map((a, idx) => (
        <AgentConfigCard
          key={a.name}
          agent={a}
          profiles={profiles}
          strategies={strategies}
          roleCatalog={roleCatalog}
          defaultOpen={idx === 0}
          onReload={() => {
            reload();
            reloadProfiles();
          }}
          onOpenHook={(name, action) => setHookModal({ name, action })}
          onRemove={remove}
        />
      ))}
      {hookModal && (
        <HookPreviewModal
          agentName={hookModal.name}
          action={hookModal.action}
          onClose={() => setHookModal(null)}
          onApplied={reload}
        />
      )}
    </>
  );
}

function AgentConfigCard({
  agent,
  profiles,
  strategies,
  roleCatalog,
  defaultOpen,
  onReload,
  onOpenHook,
  onRemove,
}) {
  const { en, L } = useT();
  const toast = useToast();
  const confirm = useConfirm();
  const [open, setOpen] = useState(defaultOpen);
  const [roles, setRoles] = useState(agent.roles ?? []);
  const [color, setColor] = useState(agent.color || "#8B93A1");
  const [enabled, setEnabled] = useState(agent.enabled !== false);

  const isAutoDelivery = (d) => d && d !== "manual" && d !== "none";
  const [mode, setMode] = useState(() =>
    agent.delivery === "none"
      ? "none"
      : isAutoDelivery(agent.delivery)
        ? "auto"
        : "manual",
  );
  const [profileId, setProfileId] = useState(() =>
    isAutoDelivery(agent.delivery)
      ? agent.delivery
      : (profiles[0]?.id ?? "claude-hook"),
  );

  const [saving, setSaving] = useState(false);
  const [saved, flash] = useFlashSuccess();
  const [busyInst, setBusyInst] = useState(false);

  // Custom declarative profile editor
  const curProfile = profiles.find((p) => p.id === profileId);
  const [showCustomProf, setShowCustomProf] = useState(false);
  const [cpId, setCpId] = useState("");
  const [cpName, setCpName] = useState(agent.name);
  const [cpHookFile, setCpHookFile] = useState("");
  const [cpStrategy, setCpStrategy] = useState("shell-hook");
  const [cpHookFlag, setCpHookFlag] = useState("=plain");
  const [cpInstFile, setCpInstFile] = useState("");
  const [savingProf, setSavingProf] = useState(false);

  useEffect(() => {
    setRoles(agent.roles ?? []);
    setColor(agent.color || "#8B93A1");
    setEnabled(agent.enabled !== false);
    setMode(
      agent.delivery === "none"
        ? "none"
        : isAutoDelivery(agent.delivery)
          ? "auto"
          : "manual",
    );
    if (isAutoDelivery(agent.delivery)) setProfileId(agent.delivery);
  }, [agent.roles, agent.color, agent.enabled, agent.delivery]);

  useEffect(() => {
    if (curProfile && !curProfile.builtin) {
      setCpId(curProfile.id);
      setCpName(curProfile.name);
      setCpHookFile(curProfile.hook_file ?? "");
      setCpStrategy(curProfile.hook_strategy ?? "shell-hook");
      setCpHookFlag(curProfile.hook_flag ?? "=plain");
      setCpInstFile(curProfile.instructions_file ?? "");
    }
  }, [curProfile]);

  const finalDelivery = mode === "auto" ? profileId || "manual" : mode;
  const hasAuto = isAutoDelivery(finalDelivery);

  const saveAgent = async () => {
    setSaving(true);
    try {
      await api.put(`/api/agents/config/${encodeURIComponent(agent.name)}`, {
        roles,
        color,
        delivery: finalDelivery,
      });
      if (enabled !== (agent.enabled !== false)) {
        await api.patch(`/api/agents/${encodeURIComponent(agent.name)}`, {
          enabled,
        });
      }
      flash();
      toast(
        L(
          `Configuración de ${agent.name} guardada`,
          `${agent.name} settings saved`,
        ),
      );
      onReload?.();
    } catch (e) {
      toast(L("No se pudo guardar", "Could not save"), e.message, true);
    } finally {
      setSaving(false);
    }
  };

  const toggleEnabled = async () => {
    const next = !enabled;
    setEnabled(next);
    try {
      await api.patch(`/api/agents/${encodeURIComponent(agent.name)}`, {
        enabled: next,
      });
      toast(
        `${agent.name} ${next ? L("activado", "enabled") : L("desactivado", "disabled")}`,
      );
      onReload?.();
    } catch (e) {
      setEnabled(!next);
      toast(L("No se pudo cambiar", "Could not update"), e.message, true);
    }
  };

  const applyInstructions = async (action) => {
    const ok = await confirm({
      always: true,
      danger: action === "uninstall",
      ok:
        action === "install"
          ? L("Añadir indicaciones", "Add instructions")
          : L("Retirar indicaciones", "Remove instructions"),
      title:
        action === "install"
          ? L(
              `¿Añadir indicaciones de Spec2Ship a ${agent.name}?`,
              `Add Spec2Ship instructions to ${agent.name}?`,
            )
          : L(
              `¿Retirar indicaciones de Spec2Ship de ${agent.name}?`,
              `Remove Spec2Ship instructions from ${agent.name}?`,
            ),
      detail: L(
        "Se actualiza el archivo global de instrucciones del agente y se guarda copia de respaldo.",
        "Updates the agent global instructions file and saves a backup copy.",
      ),
      prefix: "POST",
      command: `/api/agents/config/${agent.name}/instructions`,
    });
    if (!ok) return;
    setBusyInst(true);
    try {
      await api.post(
        `/api/agents/config/${encodeURIComponent(agent.name)}/instructions`,
        { action, confirm: true },
      );
      toast(
        action === "install"
          ? L("Indicaciones añadidas", "Instructions added")
          : L("Indicaciones retiradas", "Instructions removed"),
      );
      onReload?.();
    } catch (e) {
      toast(L("No se pudo aplicar", "Could not apply"), e.message, true);
    } finally {
      setBusyInst(false);
    }
  };

  const saveCustomProfile = async () => {
    const pid = cpId.trim().toLowerCase();
    if (!pid || !cpName.trim()) {
      toast(
        L("Faltan datos del perfil", "Missing profile fields"),
        L("Indica un identificador y nombre.", "Provide an id and name."),
        true,
      );
      return;
    }
    setSavingProf(true);
    try {
      const savedProf = await api.post("/api/agents/profiles", {
        id: pid,
        name: cpName.trim(),
        role: agent.role || "",
        color,
        hook_file: cpHookFile.trim() || null,
        hook_strategy: cpStrategy,
        hook_flag: cpHookFlag.trim(),
        instructions_file: cpInstFile.trim() || null,
      });
      setProfileId(savedProf.id);
      setMode("auto");
      await api.put(`/api/agents/config/${encodeURIComponent(agent.name)}`, {
        delivery: savedProf.id,
      });
      toast(
        L(
          `Perfil «${savedProf.id}» guardado y asignado`,
          `Profile “${savedProf.id}” saved and assigned`,
        ),
      );
      setShowCustomProf(false);
      onReload?.();
    } catch (e) {
      toast(
        L("No se pudo guardar el perfil", "Could not save profile"),
        e.message,
        true,
      );
    } finally {
      setSavingProf(false);
    }
  };

  const deleteCustomProfile = async (pid) => {
    const ok = await confirm({
      always: true,
      danger: true,
      ok: L("Eliminar perfil", "Delete profile"),
      title: L(
        `¿Eliminar perfil personalizado «${pid}»?`,
        `Delete custom profile “${pid}”?`,
      ),
      detail: L(
        "El agente pasará a entrega manual.",
        "The agent will switch to manual delivery.",
      ),
      prefix: "DELETE",
      command: `/api/agents/profiles/${pid}`,
    });
    if (!ok) return;
    try {
      await api.put(`/api/agents/config/${encodeURIComponent(agent.name)}`, {
        delivery: "manual",
      });
      await api.del(`/api/agents/profiles/${encodeURIComponent(pid)}`);
      setMode("manual");
      toast(L(`Perfil «${pid}» eliminado`, `Profile “${pid}” deleted`));
      onReload?.();
    } catch (e) {
      toast(L("No se pudo eliminar", "Could not delete"), e.message, true);
    }
  };

  const instLabel = {
    installed: [L("Añadidas", "Added"), "#2FB67C"],
    outdated: [L("Desactualizadas", "Outdated"), "#D29922"],
    manual: [L("Manuales", "Manual"), "#D29922"],
    missing: [L("Sin añadir", "Not added"), "var(--muted)"],
    unsupported: [L("No disponible", "Unavailable"), "var(--muted)"],
  }[agent.instructions || "unsupported"] ?? [
    L("No disponible", "Unavailable"),
    "var(--muted)",
  ];

  return (
    <Card>
      <div
        style={{
          display: "flex",
          alignItems: "center",
          gap: 10,
          padding: "13px 18px",
          borderBottom: open ? "1px solid var(--line)" : 0,
          opacity: enabled ? 1 : 0.72,
        }}
      >
        <button
          type="button"
          onClick={() => setOpen((v) => !v)}
          aria-expanded={open}
          style={{
            flex: 1,
            minWidth: 0,
            display: "flex",
            alignItems: "center",
            gap: 11,
            textAlign: "left",
            background: "transparent",
          }}
        >
          <AgentAvatar
            name={agent.name}
            color={color}
            presence={agent.presence}
            size={30}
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
              <span style={{ fontWeight: 600, fontSize: 14 }}>
                {agent.name}
              </span>
              <DeliveryBadge
                delivery={agent.delivery}
                installed={agent.auto_delivery}
              />
              {!enabled && (
                <span
                  className="mono"
                  style={{
                    fontSize: 10.5,
                    padding: "1px 7px",
                    borderRadius: 999,
                    background: "var(--elev)",
                    color: "var(--muted)",
                  }}
                >
                  {L("Desactivado", "Disabled")}
                </span>
              )}
            </div>
            <div
              className="trunc"
              style={{ fontSize: 12, color: "var(--muted)", marginTop: 2 }}
            >
              {(agent.roles ?? []).map((rid) => {
                const r = roleCatalog.find((c) => c.id === rid);
                const label = r ? (en ? r.name_en || r.name_es : r.name_es || r.name_en) : rid;
                return (
                  <span
                    key={rid}
                    style={{ fontSize: 10.5, padding: '1px 6px', borderRadius: 6, background: 'rgba(124,124,240,.10)', color: '#A5A5F5', border: '1px solid rgba(124,124,240,.25)', display: 'inline-block', marginRight: 4 }}
                    title={agent.role_legacy || label}
                  >
                    {label}
                  </span>
                );
              })}
              {(agent.roles ?? []).length === 0 && L("Sin rol definido", "No role set")}
            </div>
          </div>
          <Icon
            name="chevron"
            size={15}
            stroke={2}
            style={{
              color: "var(--muted)",
              transform: open ? "rotate(180deg)" : "rotate(0deg)",
              transition: "transform .18s ease",
              flex: "none",
            }}
          />
        </button>
        {open && (
          <Btn
            primary
            type="button"
            loading={saving}
            success={saved}
            onClick={saveAgent}
            style={{ padding: "5px 12px", fontSize: 12, flex: "none" }}
          >
            {L("Guardar", "Save")}
          </Btn>
        )}
      </div>

      {open && (
        <div
          style={{
            padding: 18,
            display: "flex",
            flexDirection: "column",
            gap: 16,
          }}
        >
          <div
            style={{
              display: "grid",
              gridTemplateColumns: "repeat(auto-fit, minmax(220px, 1fr))",
              gap: 14,
            }}
          >
            <label style={{ display: "flex", flexDirection: "column", gap: 5 }}>
              <span style={{ fontSize: 12, fontWeight: 500 }}>
                {L("Roles del agente", "Agent roles")}
              </span>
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
            </label>
            <div style={{ display: "flex", flexDirection: "column", gap: 6 }}>
              <span style={{ fontSize: 12, fontWeight: 500 }}>
                {L("Color", "Color")}
              </span>
              <div
                style={{
                  display: "flex",
                  alignItems: "center",
                  gap: 7,
                  flexWrap: "wrap",
                  paddingTop: 4,
                }}
              >
                {AGENT_COLORS.map((c) => (
                  <button
                    key={c}
                    type="button"
                    onClick={() => setColor(c)}
                    aria-label={c}
                    style={{
                      width: 22,
                      height: 22,
                      borderRadius: 999,
                      background: c,
                      border:
                        color.toLowerCase() === c.toLowerCase()
                          ? "2px solid var(--fg)"
                          : "1px solid rgba(128,128,128,.35)",
                      boxShadow:
                        color.toLowerCase() === c.toLowerCase()
                          ? "0 0 0 2px var(--bg)"
                          : "none",
                    }}
                  />
                ))}
              </div>
            </div>
          </div>

          <div
            style={{
              display: "flex",
              flexDirection: "column",
              gap: 10,
              paddingTop: 12,
              borderTop: "1px solid var(--line)",
            }}
          >
            <span style={{ fontWeight: 600, fontSize: 13 }}>
              {L("Entrega de mensajes", "Message delivery")}
            </span>
            <div
              style={{
                display: "flex",
                alignItems: "center",
                gap: 12,
                flexWrap: "wrap",
              }}
            >
              <Seg
                label={L("Modo de entrega", "Delivery mode")}
                value={mode}
                options={[
                  ["auto", L("Automático", "Automatic")],
                  ["manual", "Manual"],
                  ["none", L("Sin buzón", "No inbox")],
                ]}
                onChange={setMode}
              />
              {mode === "auto" && profiles.length > 0 && (
                <select
                  value={profileId}
                  onChange={(e) => setProfileId(e.target.value)}
                  style={{
                    ...inputStyle,
                    maxWidth: 240,
                    padding: "6px 9px",
                    fontSize: 12.5,
                  }}
                >
                  {profiles.map((p) => (
                    <option key={p.id} value={p.id}>
                      {p.name} ({p.id})
                      {!p.builtin ? ` · ${L("custom", "custom")}` : ""}
                    </option>
                  ))}
                </select>
              )}
            </div>
          </div>

          {hasAuto && (
            <div
              style={{
                display: "flex",
                flexDirection: "column",
                gap: 10,
                paddingTop: 12,
                borderTop: "1px solid var(--line)",
              }}
            >
              <span style={{ fontWeight: 600, fontSize: 13 }}>
                {L(
                  "Enlace automático e indicaciones",
                  "Automatic hook & instructions",
                )}
              </span>
              <div
                style={{
                  display: "flex",
                  alignItems: "center",
                  justifyContent: "space-between",
                  gap: 10,
                  flexWrap: "wrap",
                  padding: "10px 12px",
                  borderRadius: 9,
                  background: "var(--bg)",
                  border: "1px solid var(--line)",
                }}
              >
                <div
                  style={{ display: "flex", flexDirection: "column", gap: 2 }}
                >
                  <span style={{ fontSize: 12.5, fontWeight: 500 }}>
                    {L(
                      "Entrega automática (hook/plugin)",
                      "Automatic delivery (hook/plugin)",
                    )}
                  </span>
                  <span
                    className="mono"
                    style={{
                      fontSize: 11,
                      color: agent.auto_delivery ? "#2FB67C" : "#D29922",
                    }}
                  >
                    {agent.auto_delivery
                      ? L("Instalada", "Installed")
                      : L("Sin instalar", "Not installed")}
                  </span>
                </div>
                <div style={{ display: "flex", gap: 6, flexWrap: "wrap" }}>
                  <button
                    type="button"
                    className="hv"
                    onClick={() => onOpenHook(agent.name, "install")}
                    style={{
                      padding: "5px 10px",
                      borderRadius: 7,
                      border: "1px solid var(--line)",
                      fontSize: 12,
                    }}
                  >
                    {agent.auto_delivery
                      ? L("Reparar enlace", "Repair hook")
                      : L("Instalar enlace", "Install hook")}
                  </button>
                  {agent.auto_delivery && (
                    <button
                      type="button"
                      className="hv"
                      onClick={() => onOpenHook(agent.name, "uninstall")}
                      style={{
                        padding: "5px 10px",
                        borderRadius: 7,
                        border: "1px solid rgba(240,82,82,.35)",
                        color: "#F05252",
                        fontSize: 12,
                      }}
                    >
                      {L("Retirar enlace", "Remove hook")}
                    </button>
                  )}
                </div>
              </div>

              <div
                style={{
                  display: "flex",
                  alignItems: "center",
                  justifyContent: "space-between",
                  gap: 10,
                  flexWrap: "wrap",
                  padding: "10px 12px",
                  borderRadius: 9,
                  background: "var(--bg)",
                  border: "1px solid var(--line)",
                }}
              >
                <div
                  style={{ display: "flex", flexDirection: "column", gap: 2 }}
                >
                  <span style={{ fontSize: 12.5, fontWeight: 500 }}>
                    {L(
                      "Indicaciones de Spec2Ship",
                      "Spec2Ship instructions",
                    )}
                  </span>
                  <span
                    className="mono"
                    style={{ fontSize: 11, color: instLabel[1] }}
                  >
                    {instLabel[0]}
                  </span>
                </div>
                <div style={{ display: "flex", gap: 6, flexWrap: "wrap" }}>
                  {agent.instructions !== "unsupported" && (
                    <Btn
                      type="button"
                      loading={busyInst}
                      onClick={() => applyInstructions("install")}
                      style={{ padding: "5px 10px", fontSize: 12 }}
                    >
                      {agent.instructions === "installed" || agent.instructions === "outdated"
                        ? L("Actualizar indicaciones", "Update instructions")
                        : L("Añadir indicaciones", "Add instructions")}
                    </Btn>
                  )}
                  {(agent.instructions === "installed" || agent.instructions === "outdated") && (
                    <button
                      type="button"
                      className="hv"
                      disabled={busyInst}
                      onClick={() => applyInstructions("uninstall")}
                      style={{
                        padding: "5px 10px",
                        borderRadius: 7,
                        border: "1px solid rgba(240,82,82,.35)",
                        color: "#F05252",
                        fontSize: 12,
                      }}
                    >
                      {L("Retirar", "Remove")}
                    </button>
                  )}
                </div>
              </div>
            </div>
          )}

          <div style={{ paddingTop: 10, borderTop: "1px solid var(--line)" }}>
            <button
              type="button"
              className="hv"
              onClick={() => setShowCustomProf((v) => !v)}
              style={{
                padding: "4px 8px",
                borderRadius: 6,
                fontSize: 12,
                color: "var(--muted)",
              }}
            >
              {showCustomProf ? "▾" : "▸"}{" "}
              {L(
                "Perfil declarativo personalizado",
                "Custom declarative profile",
              )}
            </button>
            {showCustomProf && (
              <div
                style={{
                  marginTop: 10,
                  padding: 14,
                  borderRadius: 9,
                  background: "var(--bg)",
                  border: "1px solid var(--line)",
                  display: "flex",
                  flexDirection: "column",
                  gap: 12,
                }}
              >
                <span
                  style={{
                    fontSize: 11.5,
                    color: "var(--muted)",
                    lineHeight: 1.5,
                  }}
                >
                  {L(
                    "Define un perfil propio para cualquier agente sin tocar el backend. Se guarda y queda disponible para entrega automática e indicaciones.",
                    "Define a custom profile for any agent without changing backend code. Once saved, it becomes available for automatic delivery and instructions.",
                  )}
                </span>
                <div
                  style={{
                    display: "grid",
                    gridTemplateColumns: "repeat(auto-fit, minmax(190px, 1fr))",
                    gap: 10,
                  }}
                >
                  <label
                    style={{ display: "flex", flexDirection: "column", gap: 4 }}
                  >
                    <span style={{ fontSize: 11.5, fontWeight: 500 }}>
                      {L("ID del perfil", "Profile ID")}
                    </span>
                    <input
                      className="mono"
                      value={cpId}
                      onChange={(e) => setCpId(e.target.value)}
                      placeholder="aider-hook"
                      style={inputStyle}
                    />
                  </label>
                  <label
                    style={{ display: "flex", flexDirection: "column", gap: 4 }}
                  >
                    <span style={{ fontSize: 11.5, fontWeight: 500 }}>
                      {L("Nombre del perfil", "Profile name")}
                    </span>
                    <input
                      value={cpName}
                      onChange={(e) => setCpName(e.target.value)}
                      placeholder="Aider"
                      style={inputStyle}
                    />
                  </label>
                  <label
                    style={{ display: "flex", flexDirection: "column", gap: 4 }}
                  >
                    <span style={{ fontSize: 11.5, fontWeight: 500 }}>
                      {L("Estrategia de enlace", "Hook strategy")}
                    </span>
                    <select
                      value={cpStrategy}
                      onChange={(e) => setCpStrategy(e.target.value)}
                      style={inputStyle}
                    >
                      {strategies.map((st) => (
                        <option key={st} value={st}>
                          {st}
                        </option>
                      ))}
                    </select>
                  </label>
                  <label
                    style={{ display: "flex", flexDirection: "column", gap: 4 }}
                  >
                    <span style={{ fontSize: 11.5, fontWeight: 500 }}>
                      {L("Formato de salida", "Output flag")}
                    </span>
                    <input
                      className="mono"
                      value={cpHookFlag}
                      onChange={(e) => setCpHookFlag(e.target.value)}
                      placeholder="=plain"
                      style={inputStyle}
                    />
                  </label>
                  <label
                    style={{ display: "flex", flexDirection: "column", gap: 4 }}
                  >
                    <span style={{ fontSize: 11.5, fontWeight: 500 }}>
                      {L("Destino de entrega automática", "Hook destination")}
                    </span>
                    <div style={{ display: "flex", gap: 6 }}>
                      <input
                        className="mono"
                        value={cpHookFile}
                        onChange={(e) => setCpHookFile(e.target.value)}
                        placeholder="~/.aider/hooks/orch-inbox.sh"
                        style={{ ...inputStyle, flex: 1 }}
                      />
                      <PathBrowseButton
                        mode="file"
                        value={cpHookFile}
                        onSelect={(selected) => setCpHookFile(selected)}
                        title={L("Selecciona el archivo de entrega automática", "Select hook file")}
                      />
                    </div>
                  </label>
                  <label
                    style={{ display: "flex", flexDirection: "column", gap: 4 }}
                  >
                    <span style={{ fontSize: 11.5, fontWeight: 500 }}>
                      {L("Destino de indicaciones", "Instructions destination")}
                    </span>
                    <div style={{ display: "flex", gap: 6 }}>
                      <input
                        className="mono"
                        value={cpInstFile}
                        onChange={(e) => setCpInstFile(e.target.value)}
                        placeholder="~/.aider/CONVENTIONS.md"
                        style={{ ...inputStyle, flex: 1 }}
                      />
                      <PathBrowseButton
                        mode="file"
                        value={cpInstFile}
                        onSelect={(selected) => setCpInstFile(selected)}
                        title={L("Selecciona el archivo de indicaciones", "Select instructions file")}
                      />
                    </div>
                  </label>
                </div>
                <div
                  style={{
                    display: "flex",
                    alignItems: "center",
                    justifyContent: "flex-end",
                    gap: 8,
                  }}
                >
                  {curProfile && !curProfile.builtin && (
                    <button
                      type="button"
                      className="hv"
                      onClick={() => deleteCustomProfile(curProfile.id)}
                      style={{
                        marginRight: "auto",
                        padding: "5px 10px",
                        borderRadius: 7,
                        border: "1px solid rgba(240,82,82,.4)",
                        color: "#F05252",
                        fontSize: 12,
                      }}
                    >
                      {L("Eliminar perfil", "Delete profile")}
                    </button>
                  )}
                  <Btn
                    primary
                    type="button"
                    loading={savingProf}
                    onClick={saveCustomProfile}
                    style={{ padding: "6px 12px", fontSize: 12 }}
                  >
                    {L("Guardar y usar perfil", "Save & use profile")}
                  </Btn>
                </div>
              </div>
            )}
          </div>

          <div
            style={{
              display: "flex",
              alignItems: "center",
              justifyContent: "space-between",
              gap: 12,
              paddingTop: 12,
              borderTop: "1px solid var(--line)",
              flexWrap: "wrap",
            }}
          >
            <div style={{ display: "flex", alignItems: "center", gap: 10 }}>
              <Switch
                on={enabled}
                onToggle={toggleEnabled}
                label={L("Activar agente", "Enable agent")}
              />
              <span style={{ fontSize: 12.5 }}>
                {enabled
                  ? L(
                      "Agente activo (disponible para relevos)",
                      "Agent enabled (available for handoffs)",
                    )
                  : L("Agente desactivado", "Agent disabled")}
              </span>
            </div>
            <button
              type="button"
              className="hv"
              onClick={() => onRemove(agent)}
              style={{
                padding: "5px 10px",
                borderRadius: 7,
                border: "1px solid rgba(240,82,82,.4)",
                color: "#F05252",
                fontSize: 12,
              }}
            >
              {L("Quitar agente", "Remove agent")}
            </button>
          </div>
        </div>
      )}
    </Card>
  );
}

// ── 3. Integraciones ────────────────────────────────────────────────────────

function IntegrationsSection() {
  const { L } = useT();
  const { data, reload } = useData("/api/integrations", ["integration"]);
  const toast = useToast();
  const confirm = useConfirm();
  const [modal, setModal] = useState(null);
  const [testing, setTesting] = useState("");

  const list = data?.integrations ?? [];
  const broken = list.filter((i) => i.status === "error");

  const testOne = async (item) => {
    setTesting(item.id);
    try {
      const r = await api.post(`/api/integrations/${item.id}/test`, {});
      toast(
        r.last_test?.ok
          ? L(`${item.name} conectada`, `${item.name} connected`)
          : L(`${item.name} falló`, `${item.name} failed`),
        r.last_test?.detail,
        !r.last_test?.ok,
      );
      reload();
    } catch (e) {
      toast(L("No se pudo probar", "Test failed"), e.message, true);
    } finally {
      setTesting("");
    }
  };

  const removeOne = async (item) => {
    const ok = await confirm({
      always: true,
      danger: true,
      ok: L("Quitar integración", "Remove integration"),
      title: L(`¿Quitar ${item.name}?`, `Remove ${item.name}?`),
      detail: L(
        "Las claves se borrarán de este equipo.",
        "Keys will be deleted from this machine.",
      ),
      prefix: "DELETE",
      command: `/api/integrations/${item.id}`,
    });
    if (!ok) return;
    try {
      await api.del(`/api/integrations/${item.id}`);
      toast(
        L(`${item.name} quitada`, `${item.name} removed`),
        L("claves eliminadas de este equipo", "keys deleted from this machine"),
      );
      reload();
    } catch (e) {
      toast(L("No se pudo quitar", "Could not remove"), e.message, true);
    }
  };

  const storeTxt =
    data?.store === "keyring"
      ? L("el llavero del sistema", "the system keychain")
      : L(
          "almacenamiento local (solo este equipo)",
          "local storage (this machine only)",
        );

  return (
    <>
      {broken.map((b) => (
        <div
          key={b.id}
          role="alert"
          style={{
            display: "flex",
            alignItems: "center",
            gap: 10,
            padding: "10px 14px",
            borderRadius: 10,
            border: "1px solid rgba(210,153,34,.45)",
            background: "rgba(210,153,34,.09)",
            flexWrap: "wrap",
          }}
        >
          <span
            style={{
              width: 8,
              height: 8,
              borderRadius: "50%",
              background: "#D29922",
              flex: "none",
            }}
          />
          <span style={{ flex: 1, fontSize: 12.5 }}>
            {b.last_test?.detail ||
              L(
                `No se pudo conectar con ${b.name}.`,
                `Could not connect to ${b.name}.`,
              )}
          </span>
          <button
            type="button"
            className="btnp"
            disabled={testing === b.id}
            onClick={() => testOne(b)}
            style={{
              padding: "5px 11px",
              borderRadius: 7,
              background: "#D29922",
              color: "#0B0D11",
              fontWeight: 500,
              fontSize: 12,
            }}
          >
            {testing === b.id
              ? L("Probando…", "Testing…")
              : L("Reintentar", "Retry")}
          </button>
        </div>
      ))}

      <Card>
        <CardHead
          title={L("Integraciones", "Integrations")}
          sub={L(
            `Conecta tus herramientas aquí; las claves se guardan en ${storeTxt}. Edita las opciones de las integraciones activas en Configurar integraciones.`,
            `Connect your tools here; keys are stored in ${storeTxt}. Edit active integration settings in Configure integrations.`,
          )}
        />
        {!data && (
          <div style={{ padding: 18 }}>
            <div className="skel" style={{ height: 140 }} />
          </div>
        )}
        {list.map((item, i) => (
          <IntegrationItem
            key={item.id}
            item={item}
            variant="row"
            last={i === list.length - 1}
            testing={testing === item.id}
            hideEditWhenConfigured
            onConfigure={setModal}
            onTest={testOne}
            onRemove={removeOne}
          />
        ))}
        {data && (
          <div
            style={{
              padding: "12px 18px",
              borderTop: "1px solid var(--line)",
              display: "flex",
              alignItems: "center",
              gap: 8,
              flexWrap: "wrap",
            }}
          >
            <span
              style={{
                fontSize: 12,
                color: "var(--muted)",
                flex: 1,
                minWidth: 240,
                lineHeight: 1.5,
              }}
            >
              {L(
                "¿Proyectos en otro servidor o con otra cuenta? Añade otra conexión. Cada proyecto usa la que coincide con su remoto, o la que elijas en Repositorio.",
                "Projects on another server or account? Add another connection. Each project uses the one matching its remote, or the one you pick in Repository.",
              )}
            </span>
            {[
              ["gitlab", "GitLab", "https://gitlab.ejemplo.com"],
              ["github", "GitHub", "https://api.github.com"],
            ].map(([provider, label, example]) => (
              <button
                key={provider}
                type="button"
                className="hv"
                onClick={() =>
                  setModal({
                    id: "",
                    provider,
                    primary: false,
                    name: "",
                    url: "",
                    url_example: example,
                    configured: false,
                    store: data.store,
                    keys: [],
                    fields: ["name", "url", "token"],
                  })
                }
                style={{
                  padding: "6px 11px",
                  borderRadius: 7,
                  border: "1px solid var(--line)",
                  fontSize: 12,
                }}
              >
                +{" "}
                {L(`Otra conexión de ${label}`, `Another ${label} connection`)}
              </button>
            ))}
          </div>
        )}
      </Card>

      {modal && (
        <ConnectorModal
          item={modal}
          onClose={() => setModal(null)}
          onSaved={reload}
        />
      )}

      <ApiManagersPanel />
      <OutboundRulesPanel />
    </>
  );
}

// ── 4. Diseño de artefactos ────────────────────────────────────────────────────

const REPORT_ACCENTS = [
  "#7C7CF0",
  "#4C8DFF",
  "#2FB67C",
  "#D29922",
  "#E06C9F",
  "#14171C",
];
const REPORT_FONTS = {
  sans: 'Inter, -apple-system, "Segoe UI", sans-serif',
  serif: 'Georgia, "Times New Roman", serif',
  mono: '"JetBrains Mono", Menlo, monospace',
};

const DEFAULT_TITLE_ES = "Reporte mensual · {mes}";
const DEFAULT_TITLE_EN = "Monthly report · {mes}";

function ReportDesignSection() {
  const { en, L } = useT();
  const { settings: s, update } = useSettings();
  const toast = useToast();

  const defaultRepLang = en ? "en" : "es";
  const rep = s.report ?? {};
  const initialLang = rep.language ?? defaultRepLang;
  const defaultTitleFor = (lg) =>
    lg === "en" ? DEFAULT_TITLE_EN : DEFAULT_TITLE_ES;
  const [repLang, setRepLang] = useState(initialLang);
  const [title, setTitle] = useState(rep.title ?? defaultTitleFor(initialLang));
  const [accent, setAccent] = useState(rep.accent ?? "#7C7CF0");
  const [font, setFont] = useState(rep.font ?? "sans");
  const [density, setDensity] = useState(rep.density ?? "normal");
  const [showHeader, setShowHeader] = useState(rep.show_header ?? true);
  const [showFooter, setShowFooter] = useState(rep.show_footer ?? true);
  const [logoPos, setLogoPos] = useState(rep.logo_position ?? "left");
  const [logoSize, setLogoSize] = useState(Number(rep.logo_size ?? 40));
  const [savingRep, setSavingRep] = useState(false);
  const [savedRep, flashRep] = useFlashSuccess();

  useEffect(() => {
    const lg = rep.language ?? defaultRepLang;
    setRepLang(lg);
    setTitle(rep.title ?? defaultTitleFor(lg));
    setAccent(rep.accent ?? "#7C7CF0");
    setFont(rep.font ?? "sans");
    setDensity(rep.density ?? "normal");
    setShowHeader(rep.show_header ?? true);
    setShowFooter(rep.show_footer ?? true);
    setLogoPos(rep.logo_position ?? "left");
    setLogoSize(Number(rep.logo_size ?? 40));
  }, [
    rep.language,
    rep.title,
    rep.accent,
    rep.font,
    rep.density,
    rep.show_header,
    rep.show_footer,
    rep.logo_position,
    rep.logo_size,
    defaultRepLang,
  ]);

  const handleLangChange = (nextLang) => {
    setRepLang(nextLang);
    setTitle((prev) => {
      const t = (prev || "").trim();
      if (!t || t === DEFAULT_TITLE_ES || t === DEFAULT_TITLE_EN)
        return defaultTitleFor(nextLang);
      if (nextLang === "en" && /^reporte mensual/i.test(t))
        return t.replace(/^reporte mensual/i, "Monthly report");
      if (nextLang === "es" && /^monthly report/i.test(t))
        return t.replace(/^monthly report/i, "Reporte mensual");
      return prev;
    });
  };

  const previewTitle = useMemo(() => {
    const now = new Date();
    const m =
      repLang === "en"
        ? `${MESES_EN[now.getMonth()]} ${now.getFullYear()}`
        : `${MESES_ES[now.getMonth()]} ${now.getFullYear()}`;
    return (title || defaultTitleFor(repLang)).replace(/\{mes\}/gi, m);
  }, [title, repLang]);

  const accentValid = /^#[0-9a-fA-F]{6}$/.test(accent);

  const saveReport = async () => {
    if (!title.trim() || !accentValid) return;
    setSavingRep(true);
    try {
      await update({
        report: {
          language: repLang,
          title: title.trim(),
          accent,
          font,
          density,
          show_header: showHeader,
          show_footer: showFooter,
          logo_position: logoPos,
          logo_size: logoSize,
        },
      });
      flashRep();
      toast(L("Diseño del reporte guardado", "Artifacts design saved"));
    } catch (e) {
      toast(L("No se pudo guardar", "Could not save"), e.message, true);
    } finally {
      setSavingRep(false);
    }
  };

  const previewFontSize =
    density === "compact" ? 11.5 : density === "airy" ? 13 : 12.2;
  const previewLH =
    density === "compact" ? 1.42 : density === "airy" ? 1.78 : 1.58;

  return (
    <Card>
      <CardHead
        title={L("Diseño de artefactos", "Artifacts design")}
        sub={L(
          "Personaliza la plantilla, tipografía y estilo visual de los reportes exportados.",
          "Customize the template, typography, and visual style of exported reports.",
        )}
        right={
          <Btn
            primary
            type="button"
            disabled={!title.trim() || !accentValid}
            loading={savingRep}
            success={savedRep}
            onClick={saveReport}
            style={{ padding: "6px 12px", fontSize: 12 }}
          >
            {L("Guardar diseño", "Save design")}
          </Btn>
        }
      />
      <div
        style={{
          padding: 18,
          display: "grid",
          gridTemplateColumns: "repeat(auto-fit, minmax(270px, 1fr))",
          gap: 20,
          alignItems: "start",
        }}
      >
        <div style={{ display: "flex", flexDirection: "column", gap: 14 }}>
          <div style={{ display: "flex", flexDirection: "column", gap: 5 }}>
            <span style={{ fontSize: 12, fontWeight: 500 }}>
              {L("Idioma del reporte", "Report language")}
            </span>
            <div style={{ alignSelf: "flex-start" }}>
              <Seg
                label={L("Idioma del reporte", "Report language")}
                value={repLang}
                options={[
                  ["es", "Español"],
                  ["en", "English"],
                ]}
                onChange={handleLangChange}
              />
            </div>
          </div>

          <label style={{ display: "flex", flexDirection: "column", gap: 5 }}>
            <span style={{ fontSize: 12, fontWeight: 500 }}>
              {L("Título", "Title")}
            </span>
            <input
              value={title}
              onChange={(e) => setTitle(e.target.value)}
              style={inputStyle}
            />
            <span style={{ fontSize: 11.5, color: "var(--muted)" }}>
              <span className="mono">{"{mes}"}</span>{" "}
              {L(
                "se sustituye por el mes del reporte.",
                "is replaced by the report month.",
              )}
            </span>
          </label>

          <div style={{ display: "flex", flexDirection: "column", gap: 6 }}>
            <span style={{ fontSize: 12, fontWeight: 500 }}>
              {L("Color de acento", "Accent color")}
            </span>
            <div
              style={{
                display: "flex",
                alignItems: "center",
                gap: 7,
                flexWrap: "wrap",
              }}
            >
              {REPORT_ACCENTS.map((c) => (
                <button
                  key={c}
                  type="button"
                  onClick={() => setAccent(c)}
                  aria-label={c}
                  style={{
                    width: 24,
                    height: 24,
                    borderRadius: 999,
                    background: c,
                    border:
                      accent.toLowerCase() === c.toLowerCase()
                        ? "2px solid var(--fg)"
                        : "1px solid rgba(128,128,128,.35)",
                    boxShadow:
                      accent.toLowerCase() === c.toLowerCase()
                        ? "0 0 0 2px var(--bg)"
                        : "none",
                  }}
                />
              ))}
              <input
                className="mono"
                value={accent}
                onChange={(e) => setAccent(e.target.value)}
                maxLength={7}
                style={{
                  ...inputStyle,
                  width: 88,
                  padding: "4px 8px",
                  fontSize: 11.5,
                  borderColor: accentValid ? "var(--line)" : "#F05252",
                }}
              />
            </div>
          </div>

          <div style={{ display: "flex", flexDirection: "column", gap: 5 }}>
            <span style={{ fontSize: 12, fontWeight: 500 }}>
              {L("Tipografía", "Typography")}
            </span>
            <div style={{ alignSelf: "flex-start" }}>
              <Seg
                label={L("Tipografía", "Typography")}
                value={font}
                options={[
                  ["sans", "Sans"],
                  ["serif", "Serif"],
                  ["mono", "Mono"],
                ]}
                onChange={setFont}
              />
            </div>
          </div>

          <div style={{ display: "flex", flexDirection: "column", gap: 5 }}>
            <span style={{ fontSize: 12, fontWeight: 500 }}>
              {L("Densidad", "Density")}
            </span>
            <div style={{ alignSelf: "flex-start" }}>
              <Seg
                label={L("Densidad", "Density")}
                value={density}
                options={[
                  ["compact", L("Compacto", "Compact")],
                  ["normal", "Normal"],
                  ["airy", L("Amplio", "Airy")],
                ]}
                onChange={setDensity}
              />
            </div>
          </div>

          <div
            style={{
              display: "flex",
              flexDirection: "column",
              gap: 10,
              paddingTop: 6,
              borderTop: "1px solid var(--line)",
            }}
          >
            <div
              style={{
                display: "flex",
                alignItems: "center",
                justifyContent: "space-between",
                gap: 12,
              }}
            >
              <span style={{ fontSize: 12.5 }}>
                {L("Mostrar cabecera de documento", "Show document header")}
              </span>
              <Switch
                on={showHeader}
                onToggle={() => setShowHeader((v) => !v)}
                label={L("Mostrar cabecera", "Show header")}
              />
            </div>
            <div
              style={{
                display: "flex",
                alignItems: "center",
                justifyContent: "space-between",
                gap: 12,
              }}
            >
              <span style={{ fontSize: 12.5 }}>
                {L("Mostrar pie de página", "Show page footer")}
              </span>
              <Switch
                on={showFooter}
                onToggle={() => setShowFooter((v) => !v)}
                label={L("Mostrar pie de página", "Show footer")}
              />
            </div>
            <div
              style={{
                display: "flex",
                flexDirection: "column",
                gap: 6,
                paddingTop: 4,
              }}
            >
              <span style={{ fontSize: 12, fontWeight: 500 }}>
                {L("Ubicación del isotipo", "Logo position")}
              </span>
              <div style={{ alignSelf: "flex-start" }}>
                <Seg
                  label={L("Ubicación del isotipo", "Logo position")}
                  value={logoPos}
                  options={[
                    ["left", L("Izquierda", "Left")],
                    ["center", L("Centro", "Center")],
                    ["right", L("Derecha", "Right")],
                    ["none", L("Ocultar", "Hide")],
                  ]}
                  onChange={setLogoPos}
                />
              </div>
            </div>
            {logoPos !== "none" && (
              <div
                style={{
                  display: "flex",
                  flexDirection: "column",
                  gap: 6,
                  paddingTop: 2,
                }}
              >
                <div
                  style={{
                    display: "flex",
                    alignItems: "center",
                    justifyContent: "space-between",
                    gap: 8,
                  }}
                >
                  <span style={{ fontSize: 12, fontWeight: 500 }}>
                    {L("Tamaño del isotipo", "Logo size")}
                  </span>
                  <span
                    className="mono"
                    style={{ fontSize: 11.5, color: "var(--muted)" }}
                  >
                    {logoSize} px
                  </span>
                </div>
                <div style={{ display: "flex", alignItems: "center", gap: 10 }}>
                  <input
                    type="range"
                    min={16}
                    max={120}
                    step={2}
                    value={logoSize}
                    onChange={(e) => setLogoSize(Number(e.target.value))}
                    aria-label={L("Tamaño del isotipo", "Logo size")}
                    style={{ flex: 1, accentColor: "var(--acc)" }}
                  />
                  <div style={{ display: "inline-flex", gap: 4 }}>
                    {[28, 40, 56, 72].map((sz) => (
                      <button
                        key={sz}
                        type="button"
                        className="hv mono"
                        onClick={() => setLogoSize(sz)}
                        style={{
                          padding: "3px 6px",
                          borderRadius: 5,
                          fontSize: 10.5,
                          border: `1px solid ${logoSize === sz ? "var(--acc)" : "var(--line)"}`,
                          background:
                            logoSize === sz ? "var(--acc-soft)" : "var(--bg)",
                          color: logoSize === sz ? "var(--fg)" : "var(--muted)",
                        }}
                      >
                        {sz}
                      </button>
                    ))}
                  </div>
                </div>
              </div>
            )}
          </div>
        </div>

        <div style={{ display: "flex", flexDirection: "column", gap: 8 }}>
          <span style={{ fontSize: 11.5, color: "var(--muted)" }}>
            {L("Vista previa del documento", "Document preview")}
          </span>
          <div
            className="paper"
            style={{
              padding: "20px 22px",
              borderRadius: 8,
              background: "#FFFFFF",
              color: "#14171C",
              border: "1px solid var(--line)",
              boxShadow: "0 6px 22px rgba(0,0,0,.18)",
              fontFamily: REPORT_FONTS[font] ?? REPORT_FONTS.sans,
              fontSize: previewFontSize,
              lineHeight: previewLH,
            }}
          >
            {showHeader && (
              <div
                className="mono"
                style={{
                  display: "flex",
                  justifyContent: "space-between",
                  fontSize: 9.5,
                  color: "#6A717E",
                  borderBottom: "1px solid #E3E6EB",
                  paddingBottom: 7,
                  marginBottom: 14,
                }}
              >
                <span>
                  {repLang === "en"
                    ? "Project · Monthly report"
                    : "Proyecto · Reporte mensual"}
                </span>
                <span>Spec2Ship</span>
              </div>
            )}
            {logoPos !== "none" && (
              <div
                style={{
                  display: "flex",
                  justifyContent:
                    logoPos === "center"
                      ? "center"
                      : logoPos === "right"
                        ? "flex-end"
                        : "flex-start",
                  marginBottom: 10,
                }}
              >
                <Isotype
                  size={Math.max(16, Math.min(96, Math.round(logoSize * 0.8)))}
                />
              </div>
            )}
            <div
              style={{
                fontSize: 16,
                fontWeight: 700,
                color: "#14171C",
                marginBottom: 4,
              }}
            >
              {previewTitle}
            </div>
            <div
              className="mono"
              style={{ fontSize: 10.5, color: "#555C68", marginBottom: 14 }}
            >
              {repLang === "en"
                ? "Estimated time summed from planned tasks"
                : "Tiempo estimado sumado desde las tareas planificadas"}{" "}
              · {repLang === "en" ? "English" : "Español"}
            </div>
            <div
              style={{
                fontSize: 12.5,
                fontWeight: 700,
                color: "#14171C",
                paddingBottom: 4,
                marginBottom: 8,
                borderBottom: `2px solid ${accentValid ? accent : "#7C7CF0"}44`,
              }}
            >
              {repLang === "en"
                ? "1. Summary of completed work"
                : "1. Resumen del trabajo realizado"}
            </div>
            <ul
              style={{ margin: "0 0 12px", paddingLeft: 18, color: "#2B313B" }}
            >
              <li>
                {repLang === "en"
                  ? "Modularized integrations and report layout (6 h)"
                  : "Modularización de integraciones y Diseño de artefactoss (6 h)"}
              </li>
              <li>
                {repLang === "en"
                  ? "Added automated tests and QA verification (4 h)"
                  : "Pruebas automatizadas y verificación QA (4 h)"}
              </li>
            </ul>
            <div
              style={{
                borderLeft: `3px solid ${accentValid ? accent : "#7C7CF0"}`,
                background: "#F7F8FA",
                padding: "6px 10px",
                borderRadius: "0 5px 5px 0",
                color: "#3D4450",
                fontSize: previewFontSize - 0.8,
              }}
            >
              {repLang === "en"
                ? "All milestones verified with estimated hours per task."
                : "Todos los hitos verificados con estimación real por tarea."}
            </div>
            {showFooter && (
              <div
                className="mono"
                style={{
                  display: "flex",
                  justifyContent: "space-between",
                  fontSize: 9,
                  color: "#7C8492",
                  borderTop: "1px solid #E3E6EB",
                  paddingTop: 7,
                  marginTop: 16,
                }}
              >
                <span className="trunc">{previewTitle}</span>
                <span>Spec2Ship</span>
              </div>
            )}
          </div>
        </div>
      </div>
    </Card>
  );
}

// ── 4b. Configurar integraciones (tarjetas colapsables por conexión activa) ──

function CollapsibleIntegrationCard({
  item,
  defaultOpen = false,
  sub,
  right,
  children,
}) {
  const { L } = useT();
  const [open, setOpen] = useState(defaultOpen);
  const ok = item.status !== "error";
  return (
    <Card>
      <div
        style={{
          display: "flex",
          alignItems: "center",
          gap: 10,
          padding: "13px 18px",
          borderBottom: open ? "1px solid var(--line)" : 0,
        }}
      >
        <button
          type="button"
          onClick={() => setOpen((v) => !v)}
          aria-expanded={open}
          style={{
            flex: 1,
            minWidth: 0,
            display: "flex",
            alignItems: "center",
            gap: 11,
            textAlign: "left",
            background: "transparent",
          }}
        >
          <IntegrationLogo item={item} size={22} />
          <div style={{ flex: 1, minWidth: 0 }}>
            <div
              style={{
                display: "flex",
                alignItems: "center",
                gap: 8,
                flexWrap: "wrap",
              }}
            >
              <span style={{ fontWeight: 600, fontSize: 14 }}>{item.name}</span>
              <span
                className="mono"
                style={{
                  fontSize: 10.5,
                  padding: "1px 7px",
                  borderRadius: 999,
                  background: ok
                    ? "rgba(47,182,124,.14)"
                    : "rgba(240,82,82,.14)",
                  color: ok ? "#2FB67C" : "#F05252",
                }}
              >
                {ok ? L("Conectada", "Connected") : L("Con error", "Error")}
              </span>
            </div>
            {sub && (
              <div
                className="trunc"
                style={{ fontSize: 12, color: "var(--muted)", marginTop: 2 }}
              >
                {sub}
              </div>
            )}
          </div>
          <Icon
            name="chevron"
            size={15}
            stroke={2}
            style={{
              color: "var(--muted)",
              transform: open ? "rotate(180deg)" : "rotate(0deg)",
              transition: "transform .18s ease",
              flex: "none",
            }}
          />
        </button>
        {open && right && (
          <div
            style={{
              display: "flex",
              alignItems: "center",
              gap: 6,
              flex: "none",
            }}
          >
            {right}
          </div>
        )}
      </div>
      {open && <div style={{ padding: 18 }}>{children}</div>}
    </Card>
  );
}

function ConfigureIntegrationsSection({ goTab, allProjects = [] }) {
  const { L } = useT();
  const { data: ints, reload: reloadInts } = useData("/api/integrations", [
    "integration",
  ]);
  const toast = useToast();
  const confirm = useConfirm();

  const configuredList = (ints?.integrations ?? []).filter((i) => i.configured);

  const testOne = async (item) => {
    try {
      const r = await api.post(`/api/integrations/${item.id}/test`, {});
      toast(
        r.last_test?.ok
          ? L(`${item.name} conectada`, `${item.name} connected`)
          : L(`${item.name} con error`, `${item.name} error`),
        r.last_test?.detail,
        !r.last_test?.ok,
      );
      reloadInts();
    } catch (e) {
      toast(L("No se pudo probar", "Test failed"), e.message, true);
    }
  };

  const removeOne = async (item) => {
    const ok = await confirm({
      always: true,
      danger: true,
      ok: L("Quitar integración", "Remove integration"),
      title: L(`¿Quitar ${item.name}?`, `Remove ${item.name}?`),
      detail: L(
        "Las claves se borrarán de este equipo.",
        "Keys will be deleted from this machine.",
      ),
      prefix: "DELETE",
      command: `/api/integrations/${item.id}`,
    });
    if (!ok) return;
    try {
      await api.del(`/api/integrations/${item.id}`);
      toast(
        L(`${item.name} quitada`, `${item.name} removed`),
        L("claves eliminadas de este equipo", "keys deleted from this machine"),
      );
      reloadInts();
    } catch (e) {
      toast(L("No se pudo quitar", "Could not remove"), e.message, true);
    }
  };

  if (!ints) {
    return (
      <Card>
        <div style={{ padding: 18 }}>
          <div className="skel" style={{ height: 140 }} />
        </div>
      </Card>
    );
  }

  if (configuredList.length === 0) {
    return (
      <Card>
        <div
          style={{
            padding: "44px 24px",
            display: "flex",
            flexDirection: "column",
            alignItems: "center",
            gap: 12,
            textAlign: "center",
          }}
        >
          <span
            style={{
              width: 46,
              height: 46,
              borderRadius: 12,
              display: "grid",
              placeItems: "center",
              background: "var(--elev)",
              color: "var(--muted)",
            }}
          >
            <Icon name="plug" size={20} />
          </span>
          <div style={{ fontWeight: 600, fontSize: 15 }}>
            {L(
              "No hay integraciones configuradas",
              "No integrations configured",
            )}
          </div>
          <p
            style={{
              margin: 0,
              maxWidth: 440,
              fontSize: 12.5,
              color: "var(--muted)",
              lineHeight: 1.55,
            }}
          >
            {L(
              "Conecta primero una integración en Ajustes › Integraciones para editar aquí sus credenciales, parámetros y reglas.",
              "Connect an integration first in Settings › Integrations to edit its credentials, parameters, and rules here.",
            )}
          </p>
          <Btn
            primary
            type="button"
            onClick={() => goTab("integrations")}
            style={{ marginTop: 4, padding: "7px 14px", fontSize: 12.5 }}
          >
            <Icon name="plug" size={13} />
            {L("Ir a Integraciones", "Go to Integrations")}
          </Btn>
        </div>
      </Card>
    );
  }

  return (
    <>
      {configuredList.map((item, idx) => {
        const provider = item.provider || item.id;
        if (provider === "gitlab" || provider === "github") {
          return (
            <GitConnectionConfigCard
              key={item.id}
              item={item}
              defaultOpen={idx === 0}
              onSaved={reloadInts}
              onTest={testOne}
              onRemove={removeOne}
            />
          );
        }
        if (provider === "basecamp") {
          return (
            <BasecampConfigCard
              key={item.id}
              item={item}
              allProjects={allProjects}
              defaultOpen={idx === 0}
              onSaved={reloadInts}
              onTest={testOne}
              onRemove={removeOne}
            />
          );
        }
        return (
          <ProviderConfigCard
            key={item.id}
            item={item}
            defaultOpen={idx === 0}
            onSaved={reloadInts}
            onTest={testOne}
            onRemove={removeOne}
          />
        );
      })}
    </>
  );
}

function GitConnectionConfigCard({
  item,
  defaultOpen,
  onSaved,
  onTest,
  onRemove,
}) {
  const { L } = useT();
  const toast = useToast();
  const [name, setName] = useState(item.name ?? "");
  const [url, setUrl] = useState(item.url ?? "");
  const [token, setToken] = useState("");
  const [defaultBranch, setDefaultBranch] = useState(
    item.options?.default_branch ?? "",
  );
  const [defaultRepo, setDefaultRepo] = useState(
    item.options?.default_repo ?? "",
  );
  const [autoLink, setAutoLink] = useState(
    item.options?.auto_link_commits ?? true,
  );
  const [publishIssues, setPublishIssues] = useState(
    item.options?.publish_issues ?? false,
  );
  const [saving, setSaving] = useState(false);
  const [saved, flash] = useFlashSuccess();
  // S2S-126: ruta de salida de esta conexión
  const egressKey = JSON.stringify(item.egress ?? null);
  const [route, setRoute] = useState(() => routeForm(item.egress));
  const [proxyPassword, setProxyPassword] = useState("");
  const [routeErr, setRouteErr] = useState({});
  const [routeTest, setRouteTest] = useState(null);
  const [testingRoute, setTestingRoute] = useState(false);
  const hasProxyPassword = !!item.egress?.proxy?.has_password;

  useEffect(() => {
    setRoute(routeForm(JSON.parse(egressKey)));
  }, [egressKey]);

  useEffect(() => {
    setName(item.name ?? "");
    setUrl(item.url ?? "");
    setDefaultBranch(item.options?.default_branch ?? "");
    setDefaultRepo(item.options?.default_repo ?? "");
    setAutoLink(item.options?.auto_link_commits ?? true);
    setPublishIssues(item.options?.publish_issues ?? false);
  }, [
    item.name,
    item.url,
    item.options?.default_branch,
    item.options?.default_repo,
    item.options?.auto_link_commits,
    item.options?.publish_issues,
  ]);

  // Guarda la conexión (con su ruta). Devuelve true si se guardó.
  const persist = async ({ quiet = false } = {}) => {
    if (!url.trim().startsWith("https://")) {
      toast(
        L("URL inválida", "Invalid URL"),
        L(
          "La dirección debe empezar por https://",
          "URL must start with https://",
        ),
        true,
      );
      return false;
    }
    const rErr = validateRoute(route, { password: proxyPassword, hasPassword: hasProxyPassword }, L);
    setRouteErr(rErr);
    if (Object.keys(rErr).length) return false;
    setSaving(true);
    try {
      const body = {
        url: url.trim().replace(/\/$/, ""),
        options: {
          default_branch: defaultBranch.trim(),
          default_repo: defaultRepo.trim(),
          auto_link_commits: autoLink,
          publish_issues: publishIssues,
        },
      };
      if (!item.primary && name.trim()) body.name = name.trim();
      if (token.trim()) body.token = token.trim();
      body.egress = routePayload(route);
      if (proxyPassword) body.proxy_password = proxyPassword;
      await api.put(`/api/integrations/${item.id}`, body);
      setToken("");
      setProxyPassword("");
      if (!quiet) {
        flash();
        toast(
          L(
            `Configuración de ${item.name} guardada`,
            `${item.name} settings saved`,
          ),
        );
      }
      onSaved?.();
      return true;
    } catch (e) {
      const fields = apiFieldErrors(e.detail);
      if (Object.keys(fields).length) setRouteErr(fields);
      toast(L("No se pudo guardar", "Could not save"), e.message, true);
      return false;
    } finally {
      setSaving(false);
    }
  };
  const save = () => persist();

  const testRoute = async () => {
    setRouteTest(null);
    if (!(await persist({ quiet: true }))) return;
    setTestingRoute(true);
    try {
      setRouteTest(await api.post(`/api/integrations/${item.id}/egress/test`, {}));
    } catch (e) {
      setRouteTest({ ok: false, error: e.message });
    } finally {
      setTestingRoute(false);
    }
  };

  return (
    <CollapsibleIntegrationCard
      item={item}
      defaultOpen={defaultOpen}
      sub={
        item.egress && item.egress.mode !== "system"
          ? `${item.url} · ${routeSummary(item.egress, L)}`
          : item.url
      }
      right={
        <>
          <button
            type="button"
            className="hv"
            onClick={() => onTest(item)}
            style={{
              padding: "5px 10px",
              borderRadius: 7,
              border: "1px solid var(--line)",
              fontSize: 12,
            }}
          >
            {L("Probar", "Test")}
          </button>
          <Btn
            primary
            type="button"
            loading={saving}
            success={saved}
            onClick={save}
            style={{ padding: "5px 12px", fontSize: 12 }}
          >
            {L("Guardar", "Save")}
          </Btn>
        </>
      }
    >
      <div style={{ display: "flex", flexDirection: "column", gap: 16 }}>
        <div
          style={{
            display: "grid",
            gridTemplateColumns: "repeat(auto-fit, minmax(210px, 1fr))",
            gap: 12,
          }}
        >
          <label style={{ display: "flex", flexDirection: "column", gap: 5 }}>
            <span style={{ fontSize: 12, fontWeight: 500 }}>
              {L("Nombre de la conexión", "Connection name")}
            </span>
            <input
              value={name}
              disabled={item.primary}
              onChange={(e) => setName(e.target.value)}
              style={{ ...inputStyle, opacity: item.primary ? 0.65 : 1 }}
            />
          </label>
          <label style={{ display: "flex", flexDirection: "column", gap: 5 }}>
            <span style={{ fontSize: 12, fontWeight: 500 }}>
              {L("Dirección del servidor", "Server URL")}
            </span>
            <input
              className="mono"
              value={url}
              onChange={(e) => setUrl(e.target.value)}
              placeholder={item.url_example}
              style={inputStyle}
            />
          </label>
          <label style={{ display: "flex", flexDirection: "column", gap: 5 }}>
            <span style={{ fontSize: 12, fontWeight: 500 }}>
              {L("Token de acceso", "Access token")}
            </span>
            <input
              className="mono"
              type="password"
              value={token}
              onChange={(e) => setToken(e.target.value)}
              placeholder={L(
                "•••••••• (dejar vacío para mantener)",
                "•••••••• (leave blank to keep)",
              )}
              style={inputStyle}
            />
          </label>
        </div>

        {/* S2S-128: el aviso del token; tras «Probar ruta» ya va en su resultado */}
        {item.last_test?.token && !routeTest?.api && <TokenHint token={item.last_test.token} />}
        <EgressFields
          value={route}
          onChange={(r) => {
            setRoute(r);
            setRouteTest(null); // el resultado era de la ruta anterior
          }}
          errors={routeErr}
          password={proxyPassword}
          onPassword={setProxyPassword}
          hasPassword={hasProxyPassword}
          onTest={testRoute}
          testing={testingRoute || saving}
          testResult={routeTest}
          connId={item.id}
          trusted={item.tls_trusted}
          onTrustChanged={() => {
            onSaved?.(); // la tarjeta recibe el certificado de confianza nuevo
            testRoute();
          }}
        />

        <div
          style={{
            display: "flex",
            flexDirection: "column",
            gap: 12,
            paddingTop: 12,
            borderTop: "1px solid var(--line)",
          }}
        >
          <span style={{ fontWeight: 600, fontSize: 13 }}>
            {L("Opciones de comportamiento", "Behavior options")}
          </span>
          <div
            style={{
              display: "grid",
              gridTemplateColumns: "repeat(auto-fit, minmax(210px, 1fr))",
              gap: 12,
            }}
          >
            <label style={{ display: "flex", flexDirection: "column", gap: 5 }}>
              <span style={{ fontSize: 12, fontWeight: 500 }}>
                {L("Rama por defecto (opcional)", "Default branch (optional)")}
              </span>
              <input
                className="mono"
                value={defaultBranch}
                onChange={(e) => setDefaultBranch(e.target.value)}
                placeholder="main"
                style={inputStyle}
              />
            </label>
            <label style={{ display: "flex", flexDirection: "column", gap: 5 }}>
              <span style={{ fontSize: 12, fontWeight: 500 }}>
                {L(
                  "Repositorio por defecto (opcional)",
                  "Default repository (optional)",
                )}
              </span>
              <input
                className="mono"
                value={defaultRepo}
                onChange={(e) => setDefaultRepo(e.target.value)}
                placeholder="org/repo"
                style={inputStyle}
              />
            </label>
          </div>
          <div
            style={{
              display: "flex",
              alignItems: "center",
              justifyContent: "space-between",
              gap: 12,
            }}
          >
            <span style={{ fontSize: 12.5 }}>
              {L(
                "Enlazar commits automáticamente con códigos de tarea",
                "Automatically link commits to task codes",
              )}
            </span>
            <Switch
              on={autoLink}
              onToggle={() => setAutoLink((v) => !v)}
              label={L("Enlazar commits", "Link commits")}
            />
          </div>
          <div
            style={{
              display: "flex",
              alignItems: "center",
              justifyContent: "space-between",
              gap: 12,
            }}
          >
            <span style={{ fontSize: 12.5 }}>
              {L(
                "Permitir publicar reportes como issues",
                "Allow publishing reports as issues",
              )}
            </span>
            <Switch
              on={publishIssues}
              onToggle={() => setPublishIssues((v) => !v)}
              label={L("Publicar como issues", "Publish as issues")}
            />
          </div>
        </div>

        <div
          style={{
            display: "flex",
            alignItems: "center",
            justifyContent: "space-between",
            gap: 10,
            paddingTop: 10,
            borderTop: "1px solid var(--line)",
            flexWrap: "wrap",
          }}
        >
          <span style={{ fontSize: 11.5, color: "var(--muted)" }}>
            {(item.projects ?? []).length > 0
              ? `${L("Usada por", "Used by")}: ${item.projects.map((p) => p.name).join(", ")}`
              : L("Sin proyectos asociados aún", "No projects linked yet")}
          </span>
          <button
            type="button"
            className="hv"
            onClick={() => onRemove(item)}
            style={{
              padding: "5px 10px",
              borderRadius: 7,
              border: "1px solid rgba(240,82,82,.4)",
              color: "#F05252",
              fontSize: 12,
            }}
          >
            {item.primary
              ? L("Quitar credenciales", "Remove credentials")
              : L("Eliminar conexión", "Delete connection")}
          </button>
        </div>
      </div>
    </CollapsibleIntegrationCard>
  );
}

function BasecampConfigCard({
  item,
  allProjects = [],
  defaultOpen,
  onSaved,
  onTest,
  onRemove,
}) {
  const { en, L } = useT();
  const { settings: s } = useSettings();
  const { data: bc, reload: reloadBc } = useData("/api/basecamp/status", [
    "settings",
  ]);
  const toast = useToast();

  const [rules, setRules] = useState([]);
  const [exclude, setExclude] = useState([]);
  const [projectId, setProjectId] = useState("");
  const [vaultId, setVaultId] = useState("");
  const [listaId, setListaId] = useState("");
  const [defaultTodoset, setDefaultTodoset] = useState("");
  const [sprints, setSprints] = useState([]);
  const [projMappings, setProjMappings] = useState([]);
  const [showAdv, setShowAdv] = useState(false);
  const [accountId, setAccountId] = useState("");
  const [userAgent, setUserAgent] = useState("");
  const [clientId, setClientId] = useState("");
  const [clientSecret, setClientSecret] = useState("");
  const [refreshToken, setRefreshToken] = useState("");
  const [savingBc, setSavingBc] = useState(false);
  const [savedBc, flashBc] = useFlashSuccess();

  useEffect(() => {
    if (!bc) return;
    setRules(
      (bc.rules ?? []).map((r) => ({
        match: [...(r.match ?? [])],
        group: r.group ?? "",
      })),
    );
    setExclude([...(bc.exclude ?? [])]);
    setProjectId(bc.project_id ? String(bc.project_id) : "");
    setVaultId(bc.vault_id ? String(bc.vault_id) : "");
    setListaId(bc.lista_id ? String(bc.lista_id) : "");
    setDefaultTodoset(bc.todoset_id ? String(bc.todoset_id) : "");
    setAccountId(bc.account_id ? String(bc.account_id) : "");
    setUserAgent(s.basecamp?.user_agent ?? "");
    const map = bc.sprint_todosets ?? {};
    setSprints(
      Object.entries(map).map(([name, id]) => ({ name, id: String(id) })),
    );
    const pmap = bc.projects_config ?? {};
    setProjMappings(
      Object.entries(pmap).map(([pid, cfg]) => ({
        project: pid,
        project_id: cfg?.project_id ? String(cfg.project_id) : "",
        vault_id: cfg?.vault_id ? String(cfg.vault_id) : "",
        lista_id: cfg?.lista_id ? String(cfg.lista_id) : "",
        todoset_id: cfg?.todoset_id ? String(cfg.todoset_id) : "",
      })),
    );
  }, [bc, s.basecamp?.user_agent]);

  const saveBasecamp = async () => {
    setSavingBc(true);
    try {
      const cleanRules = rules
        .map((r) => ({ match: r.match.filter(Boolean), group: r.group.trim() }))
        .filter((r) => r.match.length && r.group);
      const sprintMap = {};
      sprints.forEach((sp) => {
        if (sp.name.trim() && /^\d+$/.test(sp.id.trim()))
          sprintMap[sp.name.trim()] = Number(sp.id.trim());
      });
      const projectsCfg = {};
      projMappings.forEach((pm) => {
        if (!pm.project.trim()) return;
        const entry = {};
        if (/^\d+$/.test(pm.project_id.trim()))
          entry.project_id = Number(pm.project_id.trim());
        if (/^\d+$/.test(pm.vault_id.trim()))
          entry.vault_id = Number(pm.vault_id.trim());
        if (/^\d+$/.test(pm.lista_id.trim()))
          entry.lista_id = Number(pm.lista_id.trim());
        if (/^\d+$/.test(pm.todoset_id.trim()))
          entry.todoset_id = Number(pm.todoset_id.trim());
        if (Object.keys(entry).length) projectsCfg[pm.project.trim()] = entry;
      });
      const body = {
        rules: cleanRules,
        exclude: exclude.filter(Boolean),
        sprint_todosets: sprintMap,
        projects_config: projectsCfg,
      };
      if (/^\d+$/.test(projectId.trim()))
        body.project_id = Number(projectId.trim());
      if (/^\d+$/.test(vaultId.trim())) body.vault_id = Number(vaultId.trim());
      if (/^\d+$/.test(listaId.trim())) body.lista_id = Number(listaId.trim());
      if (/^\d+$/.test(defaultTodoset.trim()))
        body.todoset_id = Number(defaultTodoset.trim());
      if (/^\d+$/.test(accountId.trim()))
        body.account_id = Number(accountId.trim());
      if (userAgent.trim()) body.user_agent = userAgent.trim();
      await api.patch("/api/basecamp/config", body);

      if (clientId.trim() || clientSecret.trim() || refreshToken.trim()) {
        const credBody = {};
        if (/^\d+$/.test(accountId.trim()))
          credBody.account_id = Number(accountId.trim());
        if (clientId.trim()) credBody.client_id = clientId.trim();
        if (clientSecret.trim()) credBody.client_secret = clientSecret.trim();
        if (refreshToken.trim()) credBody.refresh_token = refreshToken.trim();
        await api.put("/api/integrations/basecamp", credBody);
        setClientId("");
        setClientSecret("");
        setRefreshToken("");
      }

      flashBc();
      toast(L("Configuración de Basecamp guardada", "Basecamp settings saved"));
      reloadBc();
      onSaved?.();
    } catch (e) {
      toast(L("No se pudo guardar", "Could not save"), e.message, true);
    } finally {
      setSavingBc(false);
    }
  };

  const sampleSections = en
    ? ["Mobile app", "Web app", "Payments API", "Internal team notes"]
    : ["App móvil", "App web", "API de pagos", "Notas internas del equipo"];
  const classify = (sec) => {
    const low = sec.toLowerCase();
    if (exclude.some((k) => k && low.includes(k.toLowerCase())))
      return { group: null, excluded: true };
    for (const r of rules) {
      if (
        r.group.trim() &&
        r.match.some((k) => k && low.includes(k.toLowerCase()))
      )
        return { group: r.group.trim(), excluded: false };
    }
    return { group: null, excluded: false };
  };

  return (
    <CollapsibleIntegrationCard
      item={item}
      defaultOpen={defaultOpen}
      sub={L(
        "Project ID, Vault ID (carpeta de documentación), configuración por proyecto y reglas de publicación.",
        "Project ID, Vault ID (documentation folder), per-project mapping, and publishing rules.",
      )}
      right={
        <>
          <button
            type="button"
            className="hv"
            onClick={() => onTest(item)}
            style={{
              padding: "5px 10px",
              borderRadius: 7,
              border: "1px solid var(--line)",
              fontSize: 12,
            }}
          >
            {L("Probar", "Test")}
          </button>
          <Btn
            primary
            type="button"
            loading={savingBc}
            success={savedBc}
            onClick={saveBasecamp}
            style={{ padding: "5px 12px", fontSize: 12 }}
          >
            {L("Guardar", "Save")}
          </Btn>
        </>
      }
    >
      <div style={{ display: "flex", flexDirection: "column", gap: 18 }}>
        <div style={{ display: "flex", flexDirection: "column", gap: 10 }}>
          <span style={{ fontWeight: 600, fontSize: 13 }}>
            {L("Destino por defecto", "Default destination")}
          </span>
          <div
            style={{
              display: "grid",
              gridTemplateColumns: "repeat(auto-fit, minmax(180px, 1fr))",
              gap: 12,
            }}
          >
            <label style={{ display: "flex", flexDirection: "column", gap: 5 }}>
              <span style={{ fontSize: 12, fontWeight: 500 }}>Project ID</span>
              <input
                className="mono"
                value={projectId}
                onChange={(e) => setProjectId(e.target.value)}
                placeholder="41029384"
                style={inputStyle}
              />
            </label>
            <label style={{ display: "flex", flexDirection: "column", gap: 5 }}>
              <span style={{ fontSize: 12, fontWeight: 500 }}>
                {L(
                  "Vault ID (carpeta Docs & Files)",
                  "Vault ID (Docs & Files folder)",
                )}
              </span>
              <input
                className="mono"
                value={vaultId}
                onChange={(e) => setVaultId(e.target.value)}
                placeholder="77459012"
                style={inputStyle}
              />
              <span style={{ fontSize: 11, color: "var(--muted)" }}>
                {L(
                  "Carpeta donde subir documentación y reportes.",
                  "Folder to upload documentation and reports.",
                )}
              </span>
            </label>
            <label style={{ display: "flex", flexDirection: "column", gap: 5 }}>
              <span style={{ fontSize: 12, fontWeight: 500 }}>
                {L("Lista ID (opcional)", "List ID (optional)")}
              </span>
              <input
                className="mono"
                value={listaId}
                onChange={(e) => setListaId(e.target.value)}
                placeholder={L("opcional", "optional")}
                style={inputStyle}
              />
            </label>
          </div>
        </div>

        <div
          style={{
            display: "flex",
            flexDirection: "column",
            gap: 8,
            paddingTop: 12,
            borderTop: "1px solid var(--line)",
          }}
        >
          <div style={{ fontWeight: 600, fontSize: 13 }}>
            {L("Configuración por proyecto", "Per-project configuration")}
          </div>
          <span style={{ fontSize: 11.5, color: "var(--muted)" }}>
            {L(
              "Asigna un Project ID y un Vault ID (carpeta) específico a cada proyecto registrado.",
              "Assign a specific Project ID and Vault ID (folder) to each registered project.",
            )}
          </span>
          {projMappings.length > 0 && (
            <div
              className="mono"
              style={{
                display: "grid",
                gridTemplateColumns: "1fr 120px 120px 110px 32px",
                gap: 8,
                fontSize: 10.5,
                color: "var(--muted)",
                letterSpacing: ".04em",
                textTransform: "uppercase",
              }}
            >
              <span>{L("Proyecto", "Project")}</span>
              <span>Project ID</span>
              <span>Vault ID</span>
              <span>Lista ID</span>
              <span />
            </div>
          )}
          {projMappings.map((pm, i) => (
            <div
              key={i}
              style={{
                display: "grid",
                gridTemplateColumns: "1fr 120px 120px 110px 32px",
                gap: 8,
                alignItems: "center",
              }}
            >
              <select
                value={pm.project}
                onChange={(e) =>
                  setProjMappings((l) =>
                    l.map((x, k) =>
                      k === i ? { ...x, project: e.target.value } : x,
                    ),
                  )
                }
                style={{ ...inputStyle, padding: "6px 8px", fontSize: 12 }}
              >
                <option value="">
                  {L("Elegir proyecto…", "Select project…")}
                </option>
                {allProjects.map((p) => (
                  <option key={p.id} value={p.id}>
                    {p.name}
                  </option>
                ))}
                {pm.project &&
                  !allProjects.some((p) => p.id === pm.project) && (
                    <option value={pm.project}>{pm.project}</option>
                  )}
              </select>
              <input
                className="mono"
                value={pm.project_id}
                onChange={(e) =>
                  setProjMappings((l) =>
                    l.map((x, k) =>
                      k === i ? { ...x, project_id: e.target.value } : x,
                    ),
                  )
                }
                placeholder="Project ID"
                style={{ ...inputStyle, padding: "6px 8px", fontSize: 12 }}
              />
              <input
                className="mono"
                value={pm.vault_id}
                onChange={(e) =>
                  setProjMappings((l) =>
                    l.map((x, k) =>
                      k === i ? { ...x, vault_id: e.target.value } : x,
                    ),
                  )
                }
                placeholder="Vault ID"
                style={{ ...inputStyle, padding: "6px 8px", fontSize: 12 }}
              />
              <input
                className="mono"
                value={pm.lista_id}
                onChange={(e) =>
                  setProjMappings((l) =>
                    l.map((x, k) =>
                      k === i ? { ...x, lista_id: e.target.value } : x,
                    ),
                  )
                }
                placeholder={L("opcional", "optional")}
                style={{ ...inputStyle, padding: "6px 8px", fontSize: 12 }}
              />
              <button
                type="button"
                className="hv"
                aria-label={L("Quitar proyecto", "Remove project")}
                onClick={() =>
                  setProjMappings((l) => l.filter((_, k) => k !== i))
                }
                style={{
                  width: 32,
                  height: 32,
                  borderRadius: 7,
                  border: "1px solid var(--line)",
                  color: "var(--muted)",
                  display: "grid",
                  placeItems: "center",
                }}
              >
                ×
              </button>
            </div>
          ))}
          <button
            type="button"
            className="hv"
            onClick={() =>
              setProjMappings((l) => [
                ...l,
                {
                  project: "",
                  project_id: "",
                  vault_id: "",
                  lista_id: "",
                  todoset_id: "",
                },
              ])
            }
            style={{
              alignSelf: "flex-start",
              padding: "5px 10px",
              borderRadius: 7,
              border: "1px solid var(--line)",
              fontSize: 12,
            }}
          >
            {L("+ Añadir proyecto", "+ Add project")}
          </button>
        </div>

        <div
          style={{
            display: "flex",
            flexDirection: "column",
            gap: 8,
            paddingTop: 12,
            borderTop: "1px solid var(--line)",
          }}
        >
          <div style={{ fontWeight: 600, fontSize: 13 }}>
            {L("Qué sección va a qué grupo", "Section-to-group mapping")}
          </div>
          <div
            className="mono"
            style={{
              display: "grid",
              gridTemplateColumns: "1fr 220px 32px",
              gap: 8,
              fontSize: 10.5,
              color: "var(--muted)",
              letterSpacing: ".04em",
              textTransform: "uppercase",
            }}
          >
            <span>{L("Si el título contiene…", "If heading contains…")}</span>
            <span>{L("Grupo de Basecamp", "Basecamp group")}</span>
            <span />
          </div>
          {rules.map((r, i) => (
            <div
              key={i}
              style={{
                display: "grid",
                gridTemplateColumns: "1fr 220px 32px",
                gap: 8,
                alignItems: "start",
              }}
            >
              <ChipInput
                chips={r.match}
                onChange={(m) =>
                  setRules((list) =>
                    list.map((x, k) => (k === i ? { ...x, match: m } : x)),
                  )
                }
              />
              <input
                value={r.group}
                onChange={(e) =>
                  setRules((list) =>
                    list.map((x, k) =>
                      k === i ? { ...x, group: e.target.value } : x,
                    ),
                  )
                }
                placeholder={L("Nombre del grupo", "Group name")}
                style={{ ...inputStyle, padding: "6px 9px", fontSize: 12.5 }}
              />
              <button
                type="button"
                className="hv"
                aria-label={L("Quitar regla", "Remove rule")}
                onClick={() =>
                  setRules((list) => list.filter((_, k) => k !== i))
                }
                style={{
                  width: 32,
                  height: 34,
                  borderRadius: 7,
                  border: "1px solid rgba(240,82,82,.35)",
                  color: "#F05252",
                  display: "grid",
                  placeItems: "center",
                }}
              >
                ×
              </button>
            </div>
          ))}
          <button
            type="button"
            className="hv"
            onClick={() => setRules((l) => [...l, { match: [], group: "" }])}
            style={{
              alignSelf: "flex-start",
              padding: "5px 10px",
              borderRadius: 7,
              border: "1px solid var(--line)",
              fontSize: 12,
            }}
          >
            {L("+ Añadir regla", "+ Add rule")}
          </button>
        </div>

        <div style={{ display: "flex", flexDirection: "column", gap: 6 }}>
          <span style={{ fontWeight: 600, fontSize: 13 }}>
            {L(
              "No publicar secciones que contengan…",
              "Skip sections containing…",
            )}
          </span>
          <ChipInput
            chips={exclude}
            onChange={setExclude}
            placeholder={L(
              "Añadir palabra excluida + Enter",
              "Add excluded word + Enter",
            )}
            danger
          />
        </div>

        <div style={{ display: "flex", flexDirection: "column", gap: 8 }}>
          <div
            className="mono"
            style={{
              display: "grid",
              gridTemplateColumns: "1fr 160px 124px 32px",
              gap: 8,
              fontSize: 10.5,
              color: "var(--muted)",
              letterSpacing: ".04em",
              textTransform: "uppercase",
            }}
          >
            <span>Sprint</span>
            <span>{L("ID del sprint (todoset)", "Sprint ID (todoset)")}</span>
            <span />
            <span />
          </div>
          {sprints.map((sp, i) => {
            const isDef = defaultTodoset && sp.id && defaultTodoset === sp.id;
            return (
              <div
                key={i}
                style={{
                  display: "grid",
                  gridTemplateColumns: "1fr 160px 124px 32px",
                  gap: 8,
                  alignItems: "center",
                }}
              >
                <input
                  value={sp.name}
                  onChange={(e) =>
                    setSprints((l) =>
                      l.map((x, k) =>
                        k === i ? { ...x, name: e.target.value } : x,
                      ),
                    )
                  }
                  placeholder="Sprint 48"
                  style={{ ...inputStyle, padding: "6px 9px", fontSize: 12.5 }}
                />
                <input
                  className="mono"
                  value={sp.id}
                  onChange={(e) =>
                    setSprints((l) =>
                      l.map((x, k) =>
                        k === i ? { ...x, id: e.target.value } : x,
                      ),
                    )
                  }
                  placeholder="7745120"
                  style={{ ...inputStyle, padding: "6px 9px", fontSize: 12 }}
                />
                <button
                  type="button"
                  className="hv"
                  onClick={() => sp.id && setDefaultTodoset(sp.id)}
                  style={{
                    padding: "5px 8px",
                    borderRadius: 6,
                    border: `1px solid ${isDef ? "var(--acc)" : "var(--line)"}`,
                    background: isDef ? "rgba(124,124,240,.14)" : "transparent",
                    color: isDef ? "var(--acc)" : "var(--muted)",
                    fontSize: 11.5,
                  }}
                >
                  {isDef
                    ? L("Por defecto", "Default")
                    : L("Usar por defecto", "Set default")}
                </button>
                <button
                  type="button"
                  className="hv"
                  aria-label={L("Quitar sprint", "Remove sprint")}
                  onClick={() => setSprints((l) => l.filter((_, k) => k !== i))}
                  style={{
                    width: 32,
                    height: 32,
                    borderRadius: 7,
                    border: "1px solid var(--line)",
                    color: "var(--muted)",
                    display: "grid",
                    placeItems: "center",
                  }}
                >
                  ×
                </button>
              </div>
            );
          })}
          <button
            type="button"
            className="hv"
            onClick={() => setSprints((l) => [...l, { name: "", id: "" }])}
            style={{
              alignSelf: "flex-start",
              padding: "5px 10px",
              borderRadius: 7,
              border: "1px solid var(--line)",
              fontSize: 12,
            }}
          >
            {L("+ Añadir sprint", "+ Add sprint")}
          </button>
        </div>

        <div>
          <button
            type="button"
            className="hv"
            onClick={() => setShowAdv((v) => !v)}
            style={{
              padding: "4px 8px",
              borderRadius: 6,
              fontSize: 12,
              color: "var(--muted)",
            }}
          >
            {showAdv ? "▾" : "▸"}{" "}
            {L("Credenciales y avanzado", "Credentials & advanced")}
          </button>
          {showAdv && (
            <div
              style={{
                marginTop: 10,
                display: "grid",
                gridTemplateColumns: "repeat(auto-fit, minmax(200px, 1fr))",
                gap: 12,
                padding: 12,
                borderRadius: 9,
                background: "var(--bg)",
                border: "1px solid var(--line)",
              }}
            >
              <label
                style={{ display: "flex", flexDirection: "column", gap: 5 }}
              >
                <span style={{ fontSize: 12, fontWeight: 500 }}>
                  Account ID
                </span>
                <input
                  className="mono"
                  value={accountId}
                  onChange={(e) => setAccountId(e.target.value)}
                  style={inputStyle}
                />
              </label>
              <label
                style={{ display: "flex", flexDirection: "column", gap: 5 }}
              >
                <span style={{ fontSize: 12, fontWeight: 500 }}>
                  User-Agent
                </span>
                <input
                  className="mono"
                  value={userAgent}
                  onChange={(e) => setUserAgent(e.target.value)}
                  placeholder="App (email@domain)"
                  style={inputStyle}
                />
              </label>
              <label
                style={{ display: "flex", flexDirection: "column", gap: 5 }}
              >
                <span style={{ fontSize: 12, fontWeight: 500 }}>Client ID</span>
                <input
                  className="mono"
                  type="password"
                  value={clientId}
                  onChange={(e) => setClientId(e.target.value)}
                  placeholder="••••••••"
                  style={inputStyle}
                />
              </label>
              <label
                style={{ display: "flex", flexDirection: "column", gap: 5 }}
              >
                <span style={{ fontSize: 12, fontWeight: 500 }}>
                  Client Secret
                </span>
                <input
                  className="mono"
                  type="password"
                  value={clientSecret}
                  onChange={(e) => setClientSecret(e.target.value)}
                  placeholder="••••••••"
                  style={inputStyle}
                />
              </label>
              <label
                style={{ display: "flex", flexDirection: "column", gap: 5 }}
              >
                <span style={{ fontSize: 12, fontWeight: 500 }}>
                  Refresh Token
                </span>
                <input
                  className="mono"
                  type="password"
                  value={refreshToken}
                  onChange={(e) => setRefreshToken(e.target.value)}
                  placeholder="••••••••"
                  style={inputStyle}
                />
              </label>
            </div>
          )}
        </div>

        <div
          style={{
            padding: "11px 13px",
            borderRadius: 9,
            border: "1px solid var(--line)",
            background: "var(--bg)",
            display: "flex",
            flexDirection: "column",
            gap: 6,
          }}
        >
          <span
            style={{ fontSize: 11.5, fontWeight: 600, color: "var(--muted)" }}
          >
            {L(
              "Con estas reglas, las secciones del reporte se clasificarían así:",
              "With these rules, report sections would map like this:",
            )}
          </span>
          {sampleSections.map((sec) => {
            const res = classify(sec);
            return (
              <div
                key={sec}
                style={{
                  display: "flex",
                  alignItems: "center",
                  gap: 8,
                  fontSize: 12,
                }}
              >
                <span>{sec}</span>
                <span style={{ color: "var(--muted)" }}>→</span>
                {res.excluded ? (
                  <span className="mono" style={{ color: "#F05252" }}>
                    {L("no se publica (excluida)", "skipped (excluded)")}
                  </span>
                ) : res.group ? (
                  <span className="mono" style={{ color: "#2FB67C" }}>
                    {res.group}
                  </span>
                ) : (
                  <span className="mono" style={{ color: "var(--muted)" }}>
                    {L("sin regla (desmarcada)", "unmatched (unchecked)")}
                  </span>
                )}
              </div>
            );
          })}
        </div>

        <div
          style={{
            display: "flex",
            justifyContent: "flex-end",
            paddingTop: 8,
            borderTop: "1px solid var(--line)",
          }}
        >
          <button
            type="button"
            className="hv"
            onClick={() => onRemove(item)}
            style={{
              padding: "5px 10px",
              borderRadius: 7,
              border: "1px solid rgba(240,82,82,.4)",
              color: "#F05252",
              fontSize: 12,
            }}
          >
            {L("Quitar integración", "Remove integration")}
          </button>
        </div>
      </div>
    </CollapsibleIntegrationCard>
  );
}

function ProviderConfigCard({ item, defaultOpen, onSaved, onTest, onRemove }) {
  const { L } = useT();
  const toast = useToast();
  const provider = item.provider || item.id;
  const [url, setUrl] = useState(item.url ?? "");
  const [email, setEmail] = useState(item.email ?? "");
  const [projectKey, setProjectKey] = useState(item.project_key ?? "");
  const [teamId, setTeamId] = useState(item.team_id ?? "");
  const [token, setToken] = useState("");
  const [saving, setSaving] = useState(false);
  const [saved, flash] = useFlashSuccess();

  useEffect(() => {
    setUrl(item.url ?? "");
    setEmail(item.email ?? "");
    setProjectKey(item.project_key ?? "");
    setTeamId(item.team_id ?? "");
  }, [item.url, item.email, item.project_key, item.team_id]);

  const fields = item.fields ?? [];
  const save = async () => {
    setSaving(true);
    try {
      const body = {};
      if (fields.includes("url") && url.trim())
        body.url = url.trim().replace(/\/$/, "");
      if (fields.includes("email")) body.email = email.trim();
      if (fields.includes("project_key")) body.project_key = projectKey.trim();
      if (fields.includes("team_id")) body.team_id = teamId.trim();
      if (token.trim()) body.token = token.trim();
      await api.put(`/api/integrations/${item.id}`, body);
      setToken("");
      flash();
      toast(
        L(
          `Configuración de ${item.name} guardada`,
          `${item.name} settings saved`,
        ),
      );
      onSaved?.();
    } catch (e) {
      toast(L("No se pudo guardar", "Could not save"), e.message, true);
    } finally {
      setSaving(false);
    }
  };

  return (
    <CollapsibleIntegrationCard
      item={item}
      defaultOpen={defaultOpen}
      sub={item.url || item.desc}
      right={
        <>
          <button
            type="button"
            className="hv"
            onClick={() => onTest(item)}
            style={{
              padding: "5px 10px",
              borderRadius: 7,
              border: "1px solid var(--line)",
              fontSize: 12,
            }}
          >
            {L("Probar", "Test")}
          </button>
          <Btn
            primary
            type="button"
            loading={saving}
            success={saved}
            onClick={save}
            style={{ padding: "5px 12px", fontSize: 12 }}
          >
            {L("Guardar", "Save")}
          </Btn>
        </>
      }
    >
      <div style={{ display: "flex", flexDirection: "column", gap: 14 }}>
        <div
          style={{
            display: "grid",
            gridTemplateColumns: "repeat(auto-fit, minmax(210px, 1fr))",
            gap: 12,
          }}
        >
          {fields.includes("url") && (
            <label style={{ display: "flex", flexDirection: "column", gap: 5 }}>
              <span style={{ fontSize: 12, fontWeight: 500 }}>
                {L("Dirección del servidor", "Server URL")}
              </span>
              <input
                className="mono"
                value={url}
                onChange={(e) => setUrl(e.target.value)}
                placeholder={item.url_example}
                style={inputStyle}
              />
            </label>
          )}
          {fields.includes("email") && (
            <label style={{ display: "flex", flexDirection: "column", gap: 5 }}>
              <span style={{ fontSize: 12, fontWeight: 500 }}>
                {provider === "bitbucket"
                  ? L("Usuario", "Username")
                  : L("Correo electrónico", "Email")}
              </span>
              <input
                className="mono"
                value={email}
                onChange={(e) => setEmail(e.target.value)}
                style={inputStyle}
              />
            </label>
          )}
          {fields.includes("project_key") && (
            <label style={{ display: "flex", flexDirection: "column", gap: 5 }}>
              <span style={{ fontSize: 12, fontWeight: 500 }}>
                {L("Clave de proyecto por defecto", "Default project key")}
              </span>
              <input
                className="mono"
                value={projectKey}
                onChange={(e) => setProjectKey(e.target.value)}
                placeholder="ENG"
                style={inputStyle}
              />
            </label>
          )}
          {fields.includes("team_id") && (
            <label style={{ display: "flex", flexDirection: "column", gap: 5 }}>
              <span style={{ fontSize: 12, fontWeight: 500 }}>Team ID</span>
              <input
                className="mono"
                value={teamId}
                onChange={(e) => setTeamId(e.target.value)}
                placeholder="team_..."
                style={inputStyle}
              />
            </label>
          )}
          <label style={{ display: "flex", flexDirection: "column", gap: 5 }}>
            <span style={{ fontSize: 12, fontWeight: 500 }}>
              {provider === "slack"
                ? L("URL del Webhook", "Webhook URL")
                : L("Token de acceso", "Access token")}
            </span>
            <input
              className="mono"
              type="password"
              value={token}
              onChange={(e) => setToken(e.target.value)}
              placeholder={L(
                "•••••••• (dejar vacío para mantener)",
                "•••••••• (leave blank to keep)",
              )}
              style={inputStyle}
            />
          </label>
        </div>
        <div
          style={{
            display: "flex",
            justifyContent: "flex-end",
            paddingTop: 8,
            borderTop: "1px solid var(--line)",
          }}
        >
          <button
            type="button"
            className="hv"
            onClick={() => onRemove(item)}
            style={{
              padding: "5px 10px",
              borderRadius: 7,
              border: "1px solid rgba(240,82,82,.4)",
              color: "#F05252",
              fontSize: 12,
            }}
          >
            {L("Quitar integración", "Remove integration")}
          </button>
        </div>
      </div>
    </CollapsibleIntegrationCard>
  );
}

// ── 5. Sistema ──────────────────────────────────────────────────────────────

function SystemSection() {
  const { en, L } = useT();
  const { data, reload } = useData("/api/system", ["agent", "settings"]);
  const { data: auto, reload: reloadAuto } = useData(
    "/api/system/autostart",
    [],
  );
  const [hookModal, setHookModal] = useState(null);
  const [selfTestRunning, setSelfTestRunning] = useState(false);
  const [selfTestResult, setSelfTestResult] = useState(null);
  const confirm = useConfirm();
  const toast = useToast();

  const runSelfTest = async () => {
    if (selfTestRunning) return;
    setSelfTestRunning(true);
    const started = performance.now();
    try {
      const res = await api.post("/api/actions/selftest", {});
      setSelfTestResult({
        ok: true,
        exit_code: 0,
        ...res,
        at: new Date().toISOString(),
        duration_ms: Math.round(performance.now() - started),
      });
      toast(L("Autodiagnóstico completado", "Self-test completed"));
    } catch (e) {
      setSelfTestResult({
        ok: false,
        exit_code: 1,
        stderr: e.message,
        at: new Date().toISOString(),
        duration_ms: Math.round(performance.now() - started),
      });
      toast(L("El autodiagnóstico falló", "Self-test failed"), e.message, true);
    } finally {
      setSelfTestRunning(false);
    }
  };

  const toggleAutostart = async () => {
    if (!auto?.supported) return;
    const enabling = !auto.enabled;
    const ok = await confirm({
      always: true,
      danger: !enabling,
      ok: enabling ? L("Activar", "Turn on") : L("Desactivar", "Turn off"),
      title: enabling
        ? L(
            "¿Arrancar Spec2Ship al iniciar sesión?",
            "Start Spec2Ship when you log in?",
          )
        : L(
            "¿Dejar de arrancarlo al iniciar sesión?",
            "Stop starting it when you log in?",
          ),
      detail: enabling
        ? L(
            "Spec2Ship se iniciará automáticamente en segundo plano la próxima vez que inicies sesión.",
            "Spec2Ship will start automatically in the background the next time you log in.",
          )
        : L(
            "Spec2Ship sigue abierto ahora; solo dejará de arrancar automáticamente al iniciar sesión.",
            "Spec2Ship keeps running now; it will just stop starting automatically at login.",
          ),
      prefix: "POST",
      command: "/api/system/autostart",
    });
    if (!ok) return;
    try {
      await api.post("/api/system/autostart", {
        enabled: enabling,
        confirm: true,
      });
      toast(
        enabling
          ? L("Arranque automático activado", "Start at login turned on")
          : L("Arranque automático desactivado", "Start at login turned off"),
      );
      reloadAuto();
    } catch (e) {
      toast(L("No se pudo cambiar", "Could not update"), e.message, true);
    }
  };

  const storeLabel =
    en && data?.secrets_store === "keyring"
      ? data.os === "macOS"
        ? "macOS Keychain"
        : data.os === "Windows"
          ? "Windows Credential Manager"
          : "System Keyring"
      : en && data?.secrets_store === "file"
        ? "Local storage (this machine)"
        : data?.secrets_label;

  return (
    <>
      <UpdateCard />
      <DatabaseCard />
      <Card>
        <CardHead
          title={L("Comprobaciones", "System checks")}
          sub={L(
            "Lo que Spec2Ship necesita de tu equipo. El panel no instala programas: si falta algo, aquí se explica qué.",
            "What Spec2Ship needs on your machine. The dashboard does not install software: if anything is missing, it is explained here.",
          )}
          right={
            data && (
              <span
                className="mono"
                style={{ fontSize: 11, color: "var(--muted)" }}
              >
                {data.os} · Python {data.python}
              </span>
            )
          }
        />
        {!data && (
          <div style={{ padding: 18 }}>
            <div className="skel" style={{ height: 180 }} />
          </div>
        )}
        {(data?.checks ?? []).map((c, i, arr) => (
          <div
            key={c.id}
            style={{
              display: "flex",
              alignItems: "center",
              gap: 12,
              padding: "12px 18px",
              borderBottom: i === arr.length - 1 ? 0 : "1px solid var(--line)",
              flexWrap: "wrap",
            }}
          >
            <span
              style={{
                width: 20,
                height: 20,
                borderRadius: "50%",
                display: "grid",
                placeItems: "center",
                background: c.ok
                  ? "rgba(47,182,124,.16)"
                  : "rgba(210,153,34,.16)",
                color: c.ok ? "#2FB67C" : "#D29922",
                fontSize: 11,
                fontWeight: 700,
                flex: "none",
              }}
            >
              {c.ok ? "✓" : "!"}
            </span>
            <span style={{ fontWeight: 500, flex: 1, minWidth: 180 }}>
              {en ? (CHECK_LABELS_EN[c.id] ?? c.label) : c.label}
            </span>
            <span
              className="mono trunc"
              style={{
                fontSize: 11.5,
                color: c.ok ? "var(--muted)" : "#D29922",
                maxWidth: 360,
              }}
              title={c.detail}
            >
              {en && c.id === "credentials" && c.ok
                ? storeLabel || c.detail
                : c.detail}
            </span>
          </div>
        ))}
        {data && (
          <div
            className="mono"
            style={{
              padding: "10px 18px",
              borderTop: "1px solid var(--line)",
              background: "var(--elev)",
              fontSize: 11,
              color: "var(--muted)",
            }}
          >
            {L("Las claves se guardan en:", "Keys are stored in:")} {storeLabel}
          </div>
        )}
      </Card>

      <Card>
        <CardHead
          title={L("Arranque y versión", "Startup and version")}
          right={
            data && (
              <span
                className="mono"
                style={{ fontSize: 11, color: "var(--muted)" }}
              >
                Spec2Ship Project Assistant {data.version}
              </span>
            )
          }
        />
        <CardRow
          title={L("Arrancar al iniciar sesión", "Start when I log in")}
          sub={
            auto && !auto.supported
              ? L(
                  `No disponible en ${auto.os}.`,
                  `Not available on ${auto.os}.`,
                )
              : L(
                  "Abre Spec2Ship en segundo plano cada vez que entras en tu equipo, sin tener que iniciarlo manualmente.",
                  "Opens Spec2Ship in the background every time you log in, without starting it manually.",
                )
          }
        >
          <Switch
            on={!!auto?.enabled}
            locked={!auto?.supported}
            label={L("Arrancar al iniciar sesión", "Start when I log in")}
            onToggle={toggleAutostart}
          />
        </CardRow>
      </Card>

      <Card>
        <CardHead
          title={L(
            "Entrega automática por agente",
            "Automatic delivery per agent",
          )}
          sub={L(
            "Antes de aplicar cualquier cambio se guarda una copia de seguridad.",
            "A backup is saved before applying any change.",
          )}
        />
        <div style={{ overflowX: "auto", overscrollBehaviorY: "auto" }}>
          <div style={{ minWidth: 540 }}>
            <div
              className="mono"
              style={{
                display: "grid",
                gridTemplateColumns: "minmax(140px, 1fr) 120px 115px 220px",
                gap: 12,
                padding: "9px 18px",
                fontSize: 10.5,
                letterSpacing: ".05em",
                textTransform: "uppercase",
                color: "var(--muted)",
                borderBottom: "1px solid var(--line)",
              }}
            >
              <span>{L("Agente", "Agent")}</span>
              <span>{L("Entrega", "Delivery")}</span>
              <span>{L("Estado", "Status")}</span>
              <span />
            </div>
            {!data && (
              <div style={{ padding: 18 }}>
                <div className="skel" style={{ height: 90 }} />
              </div>
            )}
            {data && !(data.agents ?? []).length && (
              <div
                style={{ padding: 18, color: "var(--muted)", fontSize: 12.5 }}
              >
                {L("No hay agentes configurados.", "No agents configured.")}
              </div>
            )}
            {(data?.agents ?? []).map((a, i, arr) => {
              const isAuto = AUTO_DELIVERY_TYPES.has(a.delivery);
              return (
                <div
                  key={a.name}
                  style={{
                    display: "grid",
                    gridTemplateColumns: "minmax(140px, 1fr) 120px 115px 220px",
                    gap: 12,
                    padding: "11px 18px",
                    alignItems: "center",
                    borderBottom:
                      i === arr.length - 1 ? 0 : "1px solid var(--line)",
                  }}
                >
                  <span style={{ fontWeight: 500 }}>{a.name}</span>
                  <span style={{ fontSize: 12, color: "var(--muted)" }}>
                    {isAuto
                      ? L("Automático", "Automatic")
                      : a.delivery === "none"
                        ? L("Sin buzón", "No inbox")
                        : "Manual"}
                  </span>
                  <span
                    className="mono"
                    style={{
                      fontSize: 11,
                      color: !isAuto
                        ? "var(--muted)"
                        : a.installed
                          ? "#2FB67C"
                          : "#D29922",
                    }}
                  >
                    {!isAuto
                      ? "—"
                      : a.installed
                        ? L("Instalada", "Installed")
                        : L("No instalada", "Not installed")}
                  </span>
                  <div
                    style={{
                      display: "flex",
                      gap: 6,
                      justifyContent: "flex-end",
                      flexWrap: "wrap",
                    }}
                  >
                    {isAuto && a.installed && (
                      <>
                        <button
                          type="button"
                          className="hv"
                          onClick={() =>
                            setHookModal({ name: a.name, action: "install" })
                          }
                          style={{
                            padding: "4px 9px",
                            borderRadius: 6,
                            border: "1px solid var(--line)",
                            fontSize: 11.5,
                          }}
                        >
                          {L("Reparar", "Repair")}
                        </button>
                        <button
                          type="button"
                          className="hv"
                          onClick={() =>
                            setHookModal({ name: a.name, action: "uninstall" })
                          }
                          style={{
                            padding: "4px 9px",
                            borderRadius: 6,
                            border: "1px solid rgba(240,82,82,.4)",
                            color: "#F05252",
                            fontSize: 11.5,
                          }}
                        >
                          {L(
                            "Retirar entrega automática",
                            "Remove automatic delivery",
                          )}
                        </button>
                      </>
                    )}
                    {isAuto && !a.installed && (
                      <button
                        type="button"
                        className="btnp"
                        onClick={() =>
                          setHookModal({ name: a.name, action: "install" })
                        }
                        style={{
                          padding: "5px 11px",
                          borderRadius: 6,
                          background: "var(--acc)",
                          color: "var(--accfg)",
                          fontWeight: 500,
                          fontSize: 11.5,
                        }}
                      >
                        {L("Instalar", "Install")}
                      </button>
                    )}
                  </div>
                </div>
              );
            })}
          </div>
        </div>
      </Card>

      <Card>
        <CardHead
          title={L(
            "Indicaciones de Spec2Ship por agente",
            "Spec2Ship instructions per agent",
          )}
          sub={L(
            "Bloque de instrucciones globales de cada agente con las reglas y cómo informar. El resto de su configuración no se toca y antes se guarda una copia de seguridad.",
            "Global instructions block for each agent with the rules and how to report. The rest of its configuration is untouched and a backup is saved first.",
          )}
        />
        <div style={{ overflowX: "auto", overscrollBehaviorY: "auto" }}>
          <div style={{ minWidth: 480 }}>
            {(data?.agents ?? []).map((a, i, arr) => {
              const st = a.instructions;
              const label =
                {
                  installed: L("Añadidas", "Added"),
                  manual: L("Escritas a mano", "Written by hand"),
                  missing: L("Sin añadir", "Not added"),
                  unsupported: "—",
                }[st] ?? "—";
              const color =
                st === "installed" || st === "manual"
                  ? "#2FB67C"
                  : st === "missing"
                    ? "#D29922"
                    : "var(--muted)";
              return (
                <div
                  key={a.name}
                  style={{
                    display: "grid",
                    gridTemplateColumns: "minmax(140px, 1fr) 140px 190px",
                    gap: 12,
                    padding: "11px 18px",
                    alignItems: "center",
                    borderBottom:
                      i === arr.length - 1 ? 0 : "1px solid var(--line)",
                  }}
                >
                  <span style={{ fontWeight: 500 }}>{a.name}</span>
                  <span className="mono" style={{ fontSize: 11, color }}>
                    {label}
                  </span>
                  <div
                    style={{
                      display: "flex",
                      gap: 6,
                      justifyContent: "flex-end",
                      flexWrap: "wrap",
                    }}
                  >
                    {st === "installed" && (
                      <button
                        type="button"
                        className="hv"
                        onClick={() =>
                          setHookModal({
                            name: a.name,
                            action: "uninstall",
                            kind: "instructions",
                          })
                        }
                        style={{
                          padding: "4px 9px",
                          borderRadius: 6,
                          border: "1px solid rgba(240,82,82,.4)",
                          color: "#F05252",
                          fontSize: 11.5,
                        }}
                      >
                        {L("Retirar", "Remove")}
                      </button>
                    )}
                    {(st === "missing" || st === "manual") && (
                      <button
                        type="button"
                        className={st === "missing" ? "btnp" : "hv"}
                        onClick={() =>
                          setHookModal({
                            name: a.name,
                            action: "install",
                            kind: "instructions",
                          })
                        }
                        style={
                          st === "missing"
                            ? {
                                padding: "5px 11px",
                                borderRadius: 6,
                                background: "var(--acc)",
                                color: "var(--accfg)",
                                fontWeight: 500,
                                fontSize: 11.5,
                              }
                            : {
                                padding: "4px 9px",
                                borderRadius: 6,
                                border: "1px solid var(--line)",
                                fontSize: 11.5,
                              }
                        }
                      >
                        {st === "missing"
                          ? L("Añadir", "Add")
                          : L("Ver", "View")}
                      </button>
                    )}
                  </div>
                </div>
              );
            })}
          </div>
        </div>
      </Card>

      <Card>
        <CardHead
          title={L("Autodiagnóstico de Spec2Ship", "Spec2Ship self-test")}
          sub={L(
            "Ejecuta las pruebas automáticas de Spec2Ship sobre una copia temporal (no toca tus datos).",
            "Runs automated Spec2Ship tests on a temporary copy without touching your real data.",
          )}
          right={
            <Btn
              primary
              type="button"
              loading={selfTestRunning}
              onClick={runSelfTest}
              style={{ padding: "6px 12px", fontSize: 12 }}
            >
              <PlayIcon />
              {L("Ejecutar diagnóstico", "Run self-test")}
            </Btn>
          }
        />
        {(selfTestRunning || selfTestResult) && (
          <div style={{ padding: 16 }}>
            <ResultConsole
              prefix="POST"
              cmd={L("Autodiagnóstico", "Self-test")}
              running={selfTestRunning}
              result={selfTestResult}
              onClose={() => setSelfTestResult(null)}
              onCopy={(text) => {
                try {
                  navigator.clipboard.writeText(text);
                } catch {
                  /* */
                }
                toast(L("Salida copiada", "Output copied"));
              }}
            />
          </div>
        )}
      </Card>

      {hookModal && (
        <HookPreviewModal
          agentName={hookModal.name}
          action={hookModal.action}
          kind={hookModal.kind}
          onClose={() => setHookModal(null)}
          onApplied={reload}
        />
      )}
    </>
  );
}

// ── 6. Papelera ─────────────────────────────────────────────────────────────

function TrashCard({ allProjects }) {
  const { lang, L } = useT();
  const { data: trash, reload } = useData("/api/trash", [
    "task",
    "artifact",
    "trash",
  ]);
  const toast = useToast();
  const confirm = useConfirm();
  const [busy, setBusy] = useState("");
  const projNames = Object.fromEntries(
    (allProjects ?? []).map((p) => [p.id, p.name]),
  );
  const tasks = trash?.tasks ?? [];
  const artifacts = trash?.artifacts ?? [];
  const total = tasks.length + artifacts.length;

  const restore = async (kind, payload, label) => {
    const key = `${kind}:${payload.id ?? payload.trash_name}`;
    setBusy(key);
    try {
      await api.post("/api/trash/restore", { kind, ...payload });
      toast(L("Elemento restaurado", "Item restored"), label);
      reload();
    } catch (e) {
      toast(L("No se pudo restaurar", "Could not restore"), e.message, true);
    } finally {
      setBusy("");
    }
  };

  const purgeOne = async (kind, idOrName, label) => {
    const ok = await confirm({
      always: true,
      danger: true,
      ok: L("Eliminar definitivamente", "Delete permanently"),
      title: L("¿Eliminar definitivamente?", "Delete permanently?"),
      detail: L("No se podrá recuperar después.", "This cannot be undone."),
      prefix: "✕",
      command: label,
    });
    if (!ok) return;
    setBusy(`del:${idOrName}`);
    try {
      const path =
        kind === "task"
          ? `/api/trash/task/${idOrName}`
          : `/api/trash/artifact/${encodeURIComponent(idOrName)}`;
      await api.del(path);
      toast(L("Eliminado definitivamente", "Deleted permanently"), label);
      reload();
    } catch (e) {
      toast(L("No se pudo eliminar", "Could not delete"), e.message, true);
    } finally {
      setBusy("");
    }
  };

  const emptyAll = async () => {
    const ok = await confirm({
      always: true,
      danger: true,
      ok: L("Vaciar papelera", "Empty trash"),
      title: L(
        `¿Vaciar la papelera (${total} ${total === 1 ? "elemento" : "elementos"})?`,
        `Empty trash (${total} ${total === 1 ? "item" : "items"})?`,
      ),
      detail: L(
        "Todas las tareas y artefactos borrados se eliminarán para siempre.",
        "All deleted tasks and artifacts will be permanently removed.",
      ),
      prefix: "✕",
      command: L(
        `${tasks.length} tareas · ${artifacts.length} artefactos`,
        `${tasks.length} tasks · ${artifacts.length} artifacts`,
      ),
    });
    if (!ok) return;
    setBusy("empty");
    try {
      await api.del("/api/trash");
      toast(
        L("Papelera vaciada", "Trash emptied"),
        L(
          `${total} ${total === 1 ? "elemento eliminado" : "elementos eliminados"}`,
          `${total} ${total === 1 ? "item removed" : "items removed"}`,
        ),
      );
      reload();
    } catch (e) {
      toast(L("No se pudo vaciar", "Could not empty trash"), e.message, true);
    } finally {
      setBusy("");
    }
  };

  return (
    <div id="set-trash" style={{ scrollMarginTop: 16 }}>
      <Card>
        <CardHead
          title={L("Papelera", "Trash")}
          sub={L(
            `Las tareas y artefactos borrados se guardan ${trash?.retention_days ?? 30} días antes de desaparecer.`,
            `Deleted tasks and artifacts are kept for ${trash?.retention_days ?? 30} days before being purged.`,
          )}
          right={
            <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
              <span
                className="mono"
                style={{ fontSize: 11, color: "var(--muted)" }}
              >
                {total}{" "}
                {L(
                  total === 1 ? "elemento" : "elementos",
                  total === 1 ? "item" : "items",
                )}
              </span>
              {total > 0 && (
                <Btn
                  danger
                  type="button"
                  loading={busy === "empty"}
                  onClick={emptyAll}
                  style={{ padding: "5px 10px", fontSize: 12 }}
                >
                  {L("Vaciar papelera", "Empty trash")}
                </Btn>
              )}
            </div>
          }
        />
        {!trash ? (
          <div style={{ padding: 18 }}>
            <div className="skel" style={{ height: 42 }} />
          </div>
        ) : total === 0 ? (
          <div
            style={{
              padding: 28,
              textAlign: "center",
              fontSize: 12.5,
              color: "var(--muted)",
            }}
          >
            {L("La papelera está vacía.", "Trash is empty.")}
          </div>
        ) : (
          <div style={{ display: "flex", flexDirection: "column" }}>
            {tasks.map((t, i) => {
              const ref = t.code || `#${t.id}`;
              const last = i === tasks.length - 1 && artifacts.length === 0;
              const soon = (t.days_left ?? 30) <= 5;
              return (
                <div
                  key={`t-${t.id}`}
                  style={{
                    display: "flex",
                    alignItems: "center",
                    gap: 10,
                    padding: "11px 18px",
                    borderBottom: last ? 0 : "1px solid var(--line)",
                    flexWrap: "wrap",
                  }}
                >
                  <span
                    className="mono"
                    style={{
                      fontSize: 10,
                      padding: "2px 6px",
                      borderRadius: 4,
                      background: "var(--elev)",
                      color: "var(--muted)",
                    }}
                  >
                    {L("TAREA", "TASK")}
                  </span>
                  <span
                    className="mono"
                    style={{ fontSize: 11, color: "var(--muted)" }}
                  >
                    {ref}
                  </span>
                  <span
                    className="trunc"
                    style={{ flex: 1, minWidth: 160, fontWeight: 500 }}
                  >
                    {t.title}
                  </span>
                  <span
                    className="mono"
                    style={{ fontSize: 10.5, color: "var(--muted)" }}
                  >
                    {projNames[t.project_id] ?? t.project_id}
                    {t.subtask_count
                      ? ` · +${t.subtask_count} ${L("subt.", "sub.")}`
                      : ""}{" "}
                    · {ago(t.deleted_at, Date.now(), lang)}
                  </span>
                  <span
                    className="mono"
                    style={{
                      fontSize: 10.5,
                      padding: "2px 7px",
                      borderRadius: 999,
                      background: soon ? "rgba(210,153,34,.14)" : "var(--elev)",
                      color: soon ? "#D29922" : "var(--muted)",
                    }}
                  >
                    {L(`${t.days_left} d restantes`, `${t.days_left}d left`)}
                  </span>
                  <Btn
                    type="button"
                    loading={busy === `task:${t.id}`}
                    onClick={() =>
                      restore("task", { id: t.id }, `${ref} · ${t.title}`)
                    }
                    style={{
                      padding: "4px 10px",
                      borderRadius: 6,
                      fontSize: 12,
                    }}
                  >
                    {L("Restaurar", "Restore")}
                  </Btn>
                  <Btn
                    danger
                    type="button"
                    loading={busy === `del:${t.id}`}
                    onClick={() =>
                      purgeOne("task", t.id, `${ref} · ${t.title}`)
                    }
                    style={{
                      padding: "4px 9px",
                      borderRadius: 6,
                      fontSize: 12,
                    }}
                  >
                    {L("Eliminar", "Delete")}
                  </Btn>
                </div>
              );
            })}
            {artifacts.map((a, i) => {
              const last = i === artifacts.length - 1;
              const soon = (a.days_left ?? 30) <= 5;
              return (
                <div
                  key={`a-${a.trash_name}`}
                  style={{
                    display: "flex",
                    alignItems: "center",
                    gap: 10,
                    padding: "11px 18px",
                    borderBottom: last ? 0 : "1px solid var(--line)",
                    flexWrap: "wrap",
                  }}
                >
                  <span
                    className="mono"
                    style={{
                      fontSize: 10,
                      padding: "2px 6px",
                      borderRadius: 4,
                      background: "var(--elev)",
                      color: "var(--muted)",
                    }}
                  >
                    {L("ARTEFACTO", "ARTIFACT")}
                  </span>
                  <span
                    className="trunc"
                    style={{ flex: 1, minWidth: 160, fontWeight: 500 }}
                  >
                    {a.title}
                  </span>
                  <span
                    className="mono"
                    style={{ fontSize: 10.5, color: "var(--muted)" }}
                  >
                    {a.project_id === "general"
                      ? "General"
                      : (projNames[a.project_id] ?? a.project_id)}{" "}
                    · {ago(a.deleted_at, Date.now(), lang)}
                  </span>
                  <span
                    className="mono"
                    style={{
                      fontSize: 10.5,
                      padding: "2px 7px",
                      borderRadius: 999,
                      background: soon ? "rgba(210,153,34,.14)" : "var(--elev)",
                      color: soon ? "#D29922" : "var(--muted)",
                    }}
                  >
                    {L(`${a.days_left} d restantes`, `${a.days_left}d left`)}
                  </span>
                  <Btn
                    type="button"
                    loading={busy === `artifact:${a.trash_name}`}
                    onClick={() =>
                      restore("artifact", { trash_name: a.trash_name }, a.title)
                    }
                    style={{
                      padding: "4px 10px",
                      borderRadius: 6,
                      fontSize: 12,
                    }}
                  >
                    {L("Restaurar", "Restore")}
                  </Btn>
                  <Btn
                    danger
                    type="button"
                    loading={busy === `del:${a.trash_name}`}
                    onClick={() => purgeOne("artifact", a.trash_name, a.title)}
                    style={{
                      padding: "4px 9px",
                      borderRadius: 6,
                      fontSize: 12,
                    }}
                  >
                    {L("Eliminar", "Delete")}
                  </Btn>
                </div>
              );
            })}
          </div>
        )}
      </Card>
    </div>
  );
}

// ── 7. Copias de seguridad ──────────────────────────────────────────────────

function BackupCard() {
  const { lang, L } = useT();
  const { data, reload } = useData("/api/backup", ["backup"]);
  const toast = useToast();
  const [busy, setBusy] = useState(false);
  const [doneOk, flashOk] = useFlashSuccess();
  const list = data?.backups ?? [];
  const retention = data?.retention ?? 14;
  const fmtSize = (n) =>
    n >= 1048576
      ? `${(n / 1048576).toFixed(1)} MB`
      : `${Math.max(1, Math.round(n / 1024))} KB`;

  const run = async () => {
    if (busy) return;
    setBusy(true);
    try {
      const r = await api.post("/api/backup");
      flashOk();
      toast(
        L("Copia de seguridad creada", "Backup created"),
        `${r.name} · ${fmtSize(r.size)}`,
      );
      reload();
    } catch (e) {
      toast(
        L("No se pudo crear la copia", "Could not create backup"),
        e.message,
        true,
      );
    } finally {
      setBusy(false);
    }
  };

  return (
    <div id="set-backup" style={{ scrollMarginTop: 16 }}>
      <Card>
        <CardHead
          title={L("Copias de seguridad", "Backups")}
          sub={L(
            `Se hace una copia automática al día y se guardan las ${retention} últimas en este equipo.`,
            `An automatic backup is made once a day and the last ${retention} are kept on this machine.`,
          )}
          right={
            <Btn
              primary
              type="button"
              loading={busy}
              success={doneOk}
              onClick={run}
              style={{ padding: "6px 12px", fontSize: 12 }}
            >
              {L("Crear copia ahora", "Create backup now")}
            </Btn>
          }
        />
        {!data ? (
          <div style={{ padding: 18 }}>
            <div className="skel" style={{ height: 36 }} />
          </div>
        ) : list.length === 0 ? (
          <div
            style={{
              padding: 24,
              textAlign: "center",
              fontSize: 12.5,
              color: "var(--muted)",
            }}
          >
            {L("Aún no hay copias guardadas.", "No backups saved yet.")}
          </div>
        ) : (
          <div style={{ display: "flex", flexDirection: "column" }}>
            {list.slice(0, 10).map((b, i, arr) => (
              <div
                key={b.name}
                style={{
                  display: "flex",
                  alignItems: "center",
                  gap: 10,
                  padding: "10px 18px",
                  borderBottom:
                    i === arr.length - 1 ? 0 : "1px solid var(--line)",
                  flexWrap: "wrap",
                }}
              >
                <span
                  className="mono"
                  style={{ fontSize: 12, fontWeight: 500 }}
                >
                  {b.name}
                </span>
                <span
                  className="mono"
                  style={{ fontSize: 11, color: "var(--muted)" }}
                >
                  {ago(b.created_at, Date.now(), lang)}
                </span>
                <span
                  className="mono"
                  style={{
                    marginLeft: "auto",
                    fontSize: 11,
                    color: "var(--muted)",
                  }}
                >
                  {fmtSize(b.size)}
                </span>
              </div>
            ))}
            {list.length > 10 && (
              <div
                className="mono"
                style={{
                  padding: "8px 18px",
                  fontSize: 11,
                  color: "var(--muted)",
                  borderTop: "1px solid var(--line)",
                }}
              >
                {L(
                  `y ${list.length - 10} copia${list.length - 10 === 1 ? "" : "s"} más (${list.length} de ${retention})`,
                  `and ${list.length - 10} more backup${list.length - 10 === 1 ? "" : "s"} (${list.length} of ${retention})`,
                )}
              </div>
            )}
          </div>
        )}
      </Card>
    </div>
  );
}
