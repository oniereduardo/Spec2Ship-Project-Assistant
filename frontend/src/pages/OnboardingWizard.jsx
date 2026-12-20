import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { createPortal } from 'react-dom'
import { Isotype, Logo } from '@/shared/components/Brand'
import { useAnalyzers } from '@/features/projects/utils/analyzers'
import { api, baseUrl } from '@/core/api'
import { useToast } from '@/core/live'
import { useSettings } from '@/core/settings'
import { useT } from '@/core/i18n'
import { PROJECT_PALETTE, home, tint } from '@/shared/utils/util'
import { useScrollLock } from '@/shared/utils/scroll'
import { usePresence, useReducedMotion } from '@/shared/utils/motion'
import Icon from '@/shared/components/Icons'
import PathBrowseButton from '@/shared/components/PathBrowseButton'
import Markdown from '@/shared/components/Markdown'
import ConnectorModal from '@/features/integrations/components/ConnectorModal'
import { AgentModal, HookPreviewModal } from '@/features/agents/components/AgentModals'
import { AGENT_PRESETS, AgentAvatar, DeliveryBadge, IntegrationItem, ProjectIcon, StackBadges } from '@/shared/components/Shared'
import { Select } from '@/shared/components/Form'
import LogicalProjectsStep from '@/features/onboarding/steps/LogicalProjectsStep'
import RepoLinkStep, { hasUnlinkedSelectedRepos } from '@/features/onboarding/steps/RepoLinkStep'
import ImportMcpsStep from '@/features/onboarding/steps/ImportMcpsStep'
import ImportRulesSkillsStep from '@/features/onboarding/steps/ImportRulesSkillsStep'
import AutoconfigVerifyStep from '@/features/onboarding/steps/AutoconfigVerifyStep'

const STEP_NAMES_ES = [
  "Bienvenida",
  "Proyectos lógicos",
  "Repositorios",
  "Agentes",
  "Integraciones",
  "MCPs",
  "Guías y reglas",
  "Listo",
];
import { InsideLabel, ScanRootNotice, preselect } from "@/features/projects/components/ScanNotice";
const STEP_NAMES_EN = [
  "Welcome",
  "Logical projects",
  "Repositories",
  "Agents",
  "Integrations",
  "MCPs",
  "Guides & rules",
  "All set",
];
const PACK_EN = {
  neutral: [
    "Neutral",
    "Phases, commits, and when to stop. Works for any project.",
  ],
  flutter: [
    "Flutter",
    "Neutral + feature-first architecture, BLoC, l10n, and Flutter checks.",
  ],
  web: [
    "Web (JS/TS)",
    "Neutral + src/features modules, TypeScript, accessibility, and build.",
  ],
  python: ["Python", "Neutral + domain packages, typing, and pytest."],
  empty: [
    "Start empty",
    "No rules: you will write them yourself in Guides & rules.",
  ],
};

function AnalyzerSelect({ value, options, disabled, onChange, ariaLabel }) {
  const [open, setOpen] = useState(false);
  const [pos, setPos] = useState(null);
  const btnRef = useRef(null);
  const popRef = useRef(null);
  const presence = usePresence(open, 140);
  const current = options.find((o) => o.value === value) ?? options[0];

  const measure = useCallback(() => {
    const btn = btnRef.current;
    if (!btn) return;
    const r = btn.getBoundingClientRect();
    const gap = 5;
    const maxH = 260;
    const spaceBelow = window.innerHeight - r.bottom - gap - 12;
    const spaceAbove = r.top - gap - 12;
    const above = spaceBelow < 150 && spaceAbove > spaceBelow;
    const height = Math.max(
      120,
      Math.min(maxH, above ? spaceAbove : spaceBelow),
    );
    const width = Math.max(r.width, 220);
    const left = Math.max(8, Math.min(r.left, window.innerWidth - width - 8));
    setPos({
      left,
      width,
      top: above ? undefined : r.bottom + gap,
      bottom: above ? window.innerHeight - r.top + gap : undefined,
      maxHeight: height,
      origin: above ? "bottom left" : "top left",
    });
  }, []);

  useEffect(() => {
    if (!open) return undefined;
    measure();
    const onDown = (e) => {
      if (
        btnRef.current?.contains(e.target) ||
        popRef.current?.contains(e.target)
      )
        return;
      setOpen(false);
    };
    const onKey = (e) => {
      if (e.key === "Escape") {
        e.stopPropagation();
        setOpen(false);
        btnRef.current?.focus();
      }
    };
    const onScroll = (e) => {
      if (popRef.current?.contains(e.target)) return;
      measure();
    };
    window.addEventListener("mousedown", onDown);
    window.addEventListener("keydown", onKey, true);
    window.addEventListener("resize", measure);
    window.addEventListener("scroll", onScroll, true);
    return () => {
      window.removeEventListener("mousedown", onDown);
      window.removeEventListener("keydown", onKey, true);
      window.removeEventListener("resize", measure);
      window.removeEventListener("scroll", onScroll, true);
    };
  }, [open, measure]);

  const host =
    typeof document !== "undefined"
      ? btnRef.current?.closest(".orch") || document.body
      : null;

  return (
    <>
      <button
        ref={btnRef}
        type="button"
        disabled={disabled}
        aria-haspopup="listbox"
        aria-expanded={open}
        aria-label={ariaLabel}
        onClick={() => {
          if (!disabled) setOpen((o) => !o);
        }}
        style={{
          flex: 1,
          minWidth: 0,
          width: "100%",
          maxWidth: "100%",
          display: "flex",
          alignItems: "center",
          gap: 6,
          padding: "5px 8px",
          borderRadius: 7,
          border: `1px solid ${open ? "var(--acc)" : "var(--line)"}`,
          background: "var(--card)",
          color: "var(--fg)",
          fontSize: 11.5,
          textAlign: "left",
          transition: "border-color var(--dur-fast) var(--ease-out)",
        }}
      >
        <span className="trunc" style={{ flex: 1, minWidth: 0 }}>
          {current?.label ?? ""}
        </span>
        <Icon
          name="chevron"
          size={12}
          stroke={2.1}
          style={{
            color: "var(--muted)",
            flex: "none",
            transition: "transform var(--dur) var(--ease-out)",
            transform: open ? "rotate(180deg)" : "none",
          }}
        />
      </button>
      {presence.mounted &&
        pos &&
        host &&
        createPortal(
          <div
            ref={popRef}
            role="listbox"
            aria-label={ariaLabel}
            className="menu-pop glass"
            data-state={presence.state}
            style={{
              position: "fixed",
              left: pos.left,
              width: pos.width,
              top: pos.top,
              bottom: pos.bottom,
              maxHeight: pos.maxHeight,
              overflowY: "auto",
              zIndex: 90,
              borderRadius: 10,
              padding: 5,
              display: "flex",
              flexDirection: "column",
              gap: 1,
              transformOrigin: pos.origin,
            }}
          >
            {options.map((o) => {
              const active = o.value === value;
              return (
                <button
                  key={o.value}
                  type="button"
                  role="option"
                  aria-selected={active}
                  className={active ? "nav on" : "hv"}
                  onClick={() => {
                    onChange(o.value);
                    setOpen(false);
                    btnRef.current?.focus();
                  }}
                  style={{
                    width: "100%",
                    display: "flex",
                    alignItems: "center",
                    gap: 8,
                    padding: "7px 10px",
                    borderRadius: 6,
                    fontSize: 12,
                    textAlign: "left",
                    color: active ? "var(--fg)" : "var(--muted)",
                    fontWeight: active ? 500 : 400,
                  }}
                >
                  <span
                    style={{
                      width: 13,
                      display: "inline-flex",
                      justifyContent: "center",
                      color: "var(--acc)",
                      flex: "none",
                    }}
                  >
                    {active ? (
                      <Icon name="check" size={12} stroke={2.5} />
                    ) : null}
                  </span>
                  <span className="trunc" style={{ flex: 1, minWidth: 0 }}>
                    {o.label}
                  </span>
                </button>
              );
            })}
          </div>,
          host,
        )}
    </>
  );
}

function EcoHint({ title, text }) {
  return (
    <div
      style={{
        display: "flex",
        alignItems: "flex-start",
        gap: 9,
        padding: "10px 13px",
        borderRadius: 10,
        border: "1px solid var(--line)",
        background: "var(--elev)",
        fontSize: 12,
        lineHeight: 1.5,
        color: "var(--muted)",
      }}
    >
      <Icon
        name="info"
        size={15}
        stroke={2}
        style={{ color: "var(--acc)", flex: "none", marginTop: 1 }}
      />
      <span>
        {title && (
          <strong style={{ color: "var(--fg)", fontWeight: 600 }}>
            {title}:{" "}
          </strong>
        )}
        {text}
      </span>
    </div>
  );
}

export default function Onboarding({
  onClose,
  projects,
  go,
  initialStep = 0,
  theme = "dark",
  onThemeChange,
  onApplied,
}) {
  const { settings, update, reload } = useSettings();
  const { en, L } = useT();
  const toast = useToast();
  const reduced = useReducedMotion();
  const [alive, setAlive] = useState(true);
  const { state } = usePresence(alive, 200);
  const closingRef = useRef(false);
  const timerRef = useRef(null);
  useScrollLock();

  const requestClose = useCallback(
    (after) => {
      if (closingRef.current) return;
      closingRef.current = true;
      if (reduced) {
        onClose?.();
        after?.();
        return;
      }
      setAlive(false);
      timerRef.current = setTimeout(() => {
        onClose?.();
        after?.();
      }, 200);
    },
    [onClose, reduced],
  );
  useEffect(() => () => clearTimeout(timerRef.current), []);

  const [step, setStep] = useState(initialStep);
  const [lang, setLang] = useState(settings.language === "en" ? "en" : "es");
  const [planReview, setPlanReview] = useState(settings.plan_review ?? "high");
  const [wantNotif, setWantNotif] = useState(settings.notifications?.enabled !== false);
  const [path, setPath] = useState(home(settings.workspace || "~/dev"));
  const [scanning, setScanning] = useState(false);

  const [found, setFound] = useState([]);
  const [scanInfo, setScanInfo] = useState(null);
  const [sel, setSel] = useState({});
  const [analyzers, setAnalyzers] = useState({});
  const [registeredProjectIds, setRegisteredProjectIds] = useState([]);
  const [logicalDrafts, setLogicalDrafts] = useState([
    { tempId: "lp-init", name: "", project_type: "web_app", methodology_key: "spec_driven", domain_context: "", color: "#7C7CF0", layers: [{ kind: "backend", stack: "FastAPI (Python)", analyzer: "python" }] },
  ]);
  const [repoLinks, setRepoLinks] = useState({});
  const [selectedMcps, setSelectedMcps] = useState([]);
  const [rulesMode, setRulesMode] = useState("import"); // "import" | "pack"
  const [selectedRules, setSelectedRules] = useState([]);
  const [selectedSkills, setSelectedSkills] = useState([]);
  const [autoconfigAgents, setAutoconfigAgents] = useState(null);
  const [autoconfigWarnings, setAutoconfigWarnings] = useState([]);
  const [importSummary, setImportSummary] = useState(null);

  const [agentsCfg, setAgentsCfg] = useState([]);
  const [detectedAgents, setDetectedAgents] = useState({});
  const [installedAgents, setInstalledAgents] = useState([]);
  const [autoConnectAgents, setAutoConnectAgents] = useState(true);
  const [agentModal, setAgentModal] = useState(null);
  const [hookModal, setHookModal] = useState(null);
  const [modifiedFiles, setModifiedFiles] = useState([]);
  const [autostart, setAutostart] = useState(null);
  const [wantAutostart, setWantAutostart] = useState(false);

  const [integrations, setIntegrations] = useState([]);
  const [connModal, setConnModal] = useState(null);
  const [testingInt, setTestingInt] = useState("");

  const [packs, setPacks] = useState([]);
  const [selectedPack, setSelectedPack] = useState("neutral");
  const [ruleScope, setRuleScope] = useState("all");
  const [ruleProject, setRuleProject] = useState(projects[0]?.id ?? "");
  const [applyPhase, setApplyPhase] = useState("idle"); // idle | applying | done
  const [applyCurrent, setApplyCurrent] = useState("");
  const [applyLog, setApplyLog] = useState([]);
  const [applyError, setApplyError] = useState("");

  const stepNames = lang === "en" || en ? STEP_NAMES_EN : STEP_NAMES_ES;

  useEffect(() => {
    if (step !== 5 || autostart) return;
    api
      .get("/api/system/autostart")
      .then((res) => {
        setAutostart(res);
        setWantAutostart(!!res?.enabled);
      })
      .catch(() => setAutostart({ supported: false }));
  }, [step]); // eslint-disable-line react-hooks/exhaustive-deps
  const { list: analyzerList, labels: apiLabels } = useAnalyzers();
  const analyzerLabels = {
    ...apiLabels,
    manual: L("ninguno", "none"),
    multi: L("varios (subcarpetas)", "several (subfolders)"),
  };

  const refreshAgents = () =>
    api
      .get("/api/agents/config")
      .then((r) => setAgentsCfg(r.agents ?? []))
      .catch(() => {});
  const refreshIntegrations = () =>
    api
      .get("/api/integrations")
      .then((r) => setIntegrations(r.integrations ?? []))
      .catch(() => {});

  useEffect(() => {
    refreshAgents();
    refreshIntegrations();
    api
      .get("/api/onboarding/detect-agents")
      .then((r) => {
        setDetectedAgents(r.detected ?? {});
        setInstalledAgents(Array.isArray(r.installed) ? r.installed : []);
      })
      .catch(() => {});
    api
      .get("/api/onboarding/rule-packs")
      .then((r) => {
        const list = r.packs ?? [];
        setPacks(list);
        if (list.length && !list.some((p) => p.id === selectedPack))
          setSelectedPack(list[0].id);
      })
      .catch(() => {});
  }, []); // eslint-disable-line react-hooks/exhaustive-deps

  useEffect(() => {
    if (!ruleProject && projects.length) setRuleProject(projects[0].id);
  }, [projects, ruleProject]);

  const usedColors = projects.map((p) => p.color);
  const freeColors = PROJECT_PALETTE.filter((c) => !usedColors.includes(c));
  const rows = useMemo(() => {
    let k = 0;
    return found.map((f) => {
      const reg = projects.find((p) => p.path === f.path);
      const color =
        reg?.color ??
        freeColors[k++ % Math.max(1, freeColors.length)] ??
        PROJECT_PALETTE[k % PROJECT_PALETTE.length];
      return { ...f, color, reg };
    });
  }, [found, projects]); // eslint-disable-line react-hooks/exhaustive-deps
  const chosen = rows.filter((r) => !r.reg && sel[r.path]);

  const pickLang = (code) => {
    setLang(code);
    update({ language: code }).catch(() => {});
  };

  const autoSuggestLinks = useCallback((reposList, draftsList) => {
    const named = (draftsList || []).filter((d) => (d.name || "").trim());
    if (!named.length || !reposList?.length) return;
    setRepoLinks((prev) => {
      const next = { ...prev };
      for (const r of reposList) {
        if (next[r.path]?.logical_project_id) continue;
        const an = String(r.detected_analyzer || "").toLowerCase();
        const st = String(r.stack || "").toLowerCase();
        const lk = String(r.layer_kind || "").toLowerCase();
        const rname = String(r.name || "").toLowerCase();
        const scored = named.map((lp) => {
          let sc = 0;
          let bestLayer = lk;
          let reason = "";
          const lpName = lp.name.trim().toLowerCase();
          if (lpName && (rname.includes(lpName) || lpName.includes(rname))) {
            sc += 3;
            reason = lp.name.trim();
          }
          for (const ly of lp.layers || []) {
            let lsc = 0;
            if (an && an !== "auto" && ly.analyzer && ly.analyzer === an) lsc += 4;
            if (st && ly.stack && ly.stack.toLowerCase().includes(st.split(" ")[0])) lsc += 3;
            if (lk && ly.kind && lk === ly.kind) lsc += 2;
            if (lsc > sc) {
              sc = lsc;
              bestLayer = ly.kind || lk;
              reason = ly.stack || ly.kind;
            }
          }
          return { sc, id: lp.tempId, layer_kind: bestLayer, reason };
        }).filter((x) => x.sc > 0).sort((a, b) => b.sc - a.sc);
        if (scored.length === 1 || (scored.length > 1 && scored[0].sc > scored[1].sc)) {
          next[r.path] = { logical_project_id: scored[0].id, layer_kind: scored[0].layer_kind, reason: scored[0].reason };
        } else if (!next[r.path]) {
          next[r.path] = { logical_project_id: "", layer_kind: lk, reason: "" };
        }
      }
      return next;
    });
  }, []);

  const scanWorkspacePath = async (override) => {
    const target = typeof override === "string" ? override : path;
    if (typeof override === "string") setPath(override);
    setScanning(true);
    try {
      const r = await api.post("/api/onboarding/scan", { path: target });
      setFound(r.found);
      setScanInfo(r);
      setSel(Object.fromEntries(r.found.map((f) => [f.path, preselect(f)])));
      setAnalyzers(Object.fromEntries(r.found.map((f) => [f.path, "auto"])));
      autoSuggestLinks(r.found, logicalDrafts);
      return true;
    } catch (e) {
      toast(
        L("No se pudo escanear la carpeta", "Could not scan folder"),
        e.message,
        true,
      );
      return false;
    } finally {
      setScanning(false);
    }
  };

  const continueFromWelcome = async () => {
    await update({ language: lang }).catch(() => {});
    setStep(1);
  };

  const continueFromLogicalProjects = async () => {
    if (!found.length && path.trim()) {
      await scanWorkspacePath(path);
    } else {
      autoSuggestLinks(found, logicalDrafts);
    }
    setStep(2);
  };

  const continueFromProjects = () => {
    if (!ruleProject && chosen[0]) setRuleProject(chosen[0].name);
    setStep(3);
  };

  const testIntegration = async (item) => {
    setTestingInt(item.id);
    try {
      const r = await api.post(`/api/integrations/${item.id}/test`, {});
      setIntegrations((list) => list.map((x) => (x.id === item.id ? r : x)));
      toast(
        r.last_test?.ok
          ? L(`${item.name} conectada`, `${item.name} connected`)
          : L(`${item.name} con error`, `${item.name} error`),
        r.last_test?.detail,
        !r.last_test?.ok,
      );
    } catch (e) {
      toast(L("Error al probar", "Test failed"), e.message, true);
    } finally {
      setTestingInt("");
    }
  };

  const packName = (p) =>
    en && PACK_EN[p?.id] ? PACK_EN[p.id][0] : (p?.name ?? "");
  const packDesc = (p) =>
    en && PACK_EN[p?.id] ? PACK_EN[p.id][1] : (p?.description ?? "");

  const pushStep = (msg) => {
    setApplyCurrent(msg);
  };
  const completeStep = (msg) => {
    setApplyLog((prev) => [...prev, msg]);
  };

  const applyAllConfiguration = async () => {
    if (applyPhase !== "idle") return;
    setApplyPhase("applying");
    setApplyError("");
    setApplyLog([]);
    const wait = (ms) => new Promise((r) => setTimeout(r, reduced ? 0 : ms));
    try {
      // 1. Preferencias generales (idioma, aprobación de planes, notificaciones, workspace)
      pushStep(
        L(
          "Guardando idioma, tema, notificaciones y flujo de trabajo…",
          "Saving language, theme, notifications, and workflow preferences…",
        ),
      );
      await update({
        language: lang,
        plan_review: planReview,
        workspace: path,
        notifications: {
          ...(settings.notifications ?? {}),
          enabled: wantNotif,
        },
      }).catch(() => {});
      if (
        wantNotif &&
        typeof window !== "undefined" &&
        "Notification" in window &&
        Notification.permission === "default"
      ) {
        try {
          Notification.requestPermission().catch(() => {});
        } catch {
          /* */
        }
      }
      completeStep(
        L(
          "Preferencias de idioma, tema y flujo guardadas",
          "Language, theme, and workflow preferences saved",
        ),
      );
      await wait(240);

      // 2. Registrar proyectos seleccionados
      let createdProjects = [];
      if (chosen.length) {
        pushStep(
          L(
            `Registrando ${chosen.length} proyecto${chosen.length === 1 ? "" : "s"} seleccionado${chosen.length === 1 ? "" : "s"}…`,
            `Registering ${chosen.length} selected project${chosen.length === 1 ? "" : "s"}…`,
          ),
        );
        const reg = await api.post("/api/onboarding/register", {
          workspace: path,
          projects: chosen.map((c) => ({
            name: c.name,
            path: c.path,
            stack: c.stack,
            analyzer: analyzers[c.path] || "auto",
          })),
        });
        createdProjects = reg.created ?? [];
        setRegisteredProjectIds((ids) => [
          ...new Set([...ids, ...createdProjects.map((p) => p.id)]),
        ]);
        completeStep(
          L(
            `${createdProjects.length} proyecto${createdProjects.length === 1 ? "" : "s"} registrado${createdProjects.length === 1 ? "" : "s"}`,
            `${createdProjects.length} project${createdProjects.length === 1 ? "" : "s"} registered`,
          ),
        );
        await wait(240);
      }

      // 3. Bootstrap de proyectos nuevos (PROJECT_MAP.md + grafo + contratos + instrucciones/hooks/MCP)
      if (createdProjects.length) {
        for (const proj of createdProjects) {
          pushStep(
            L(
              `Configurando ${proj.name}: mapa de código, grafo neuronal, contratos y conexión MCP de agentes…`,
              `Configuring ${proj.name}: code map, neural graph, contracts, and agent MCP setup…`,
            ),
          );
          await api
            .post(`/api/projects/${encodeURIComponent(proj.id)}/bootstrap`, {
              install_agents: autoConnectAgents,
            })
            .catch(() => {});
        }
        completeStep(
          L(
            "Mapas de código, contratos en la red neuronal y agentes conectados",
            "Code maps, neural graph contracts, and agents connected",
          ),
        );
        await wait(240);
      } else if (autoConnectAgents && agentsCfg.length) {
        // 4. Si no hubo proyectos nuevos pero sí agentes, asegurar instrucciones + hooks + MCP del Grafo Neuronal
        pushStep(
          L(
            "Instalando instrucciones Memory-First, hooks de buzón y MCP del Grafo de Memoria en tus agentes…",
            "Installing Memory-First instructions, inbox hooks, and Memory Graph MCP for your agents…",
          ),
        );
        const collectedWarnings = [];
        const acRes = await api.get("/api/agents/autoconfig/status").catch(() => ({ agents: [] }));
        const acByName = new Map(
          (acRes?.agents ?? []).map((item) => [String(item.agent || "").toLowerCase(), item]),
        );
        for (const ag of agentsCfg) {
          if (!ag.name || ag.delivery === "manual" || ag.delivery === "none")
            continue;
          const st = acByName.get(ag.name.toLowerCase());
          const canInstructions = st ? st.instructions?.status !== "manual" : true;
          const canHook = st ? st.hook?.status !== "manual" : false;
          if (canInstructions) {
            try {
              await api.post(
                `/api/agents/config/${encodeURIComponent(ag.name)}/instructions`,
                { action: "install", confirm: true },
              );
            } catch (err) {
              collectedWarnings.push(`${ag.name} (instrucciones): ${err.message}`);
            }
          }
          if (canHook) {
            try {
              await api.post(`/api/agents/config/${encodeURIComponent(ag.name)}/hook`, {
                action: "install",
                confirm: true,
              });
            } catch (err) {
              collectedWarnings.push(`${ag.name} (hook): ${err.message}`);
            }
          }
        }
        try {
          const boot = await api.post("/api/mcps/bootstrap-memory-graph", { install_agents: true });
          if (Array.isArray(boot?.warnings)) collectedWarnings.push(...boot.warnings);
        } catch (err) {
          collectedWarnings.push(`MCP: ${err.message}`);
        }
        setAutoconfigWarnings(collectedWarnings);
        completeStep(
          collectedWarnings.length
            ? L("Autoconfiguración finalizada con avisos", "Autoconfiguration finished with warnings")
            : L(
                "Instrucciones, hooks y MCP del Grafo de Memoria configurados en tus agentes",
                "Instructions, hooks, and Memory Graph MCP configured for your agents",
              ),
        );
        await wait(240);
      }

      // 4b. Crear proyectos lógicos, vincular repos e importar MCPs/skills/reglas seleccionados
      const namedDrafts = logicalDrafts.filter((d) => (d.name || "").trim());
      const createdLpByTemp = {};
      for (const d of namedDrafts) {
        try {
          const lp = await api.post("/api/logical-projects", {
            name: d.name.trim(),
            project_type: d.project_type || "other",
            methodology_key: d.methodology_key || "spec_driven",
            domain_context: d.domain_context || "",
            layers: d.layers || [],
          });
          createdLpByTemp[d.tempId] = lp.id;
        } catch { /* ya existe o sin cambios */ }
      }
      for (const cp of createdProjects) {
        const lk = repoLinks[cp.path];
        if (lk?.logical_project_id) {
          const targetLp = createdLpByTemp[lk.logical_project_id] || lk.logical_project_id;
          await api.put(`/api/projects/${encodeURIComponent(cp.id)}/link`, {
            logical_project_id: targetLp,
            layer_kind: lk.layer_kind || "",
          }).catch(() => {});
        }
      }
      let importedMcpCount = 0;
      for (const m of selectedMcps) {
        try {
          await api.post("/api/mcps/import-from-agent", { agent: m.primaryAgent, ids: [m.id] });
          importedMcpCount += 1;
        } catch { /* */ }
      }
      let importedSkillCount = 0;
      let importedRuleCount = 0;
      if (rulesMode === "import") {
        for (const sk of selectedSkills) {
          try {
            await api.post("/api/skills/import-local", {
              source_kind: sk.source_kind,
              source_id: sk.source_id,
              slugs: [sk.slug],
            });
            importedSkillCount += 1;
          } catch { /* */ }
        }
        if (selectedRules.length) {
          try {
            const rr = await api.post("/api/rules/import-local", {
              items: selectedRules.map((r) => ({ path: r.path, scope: r.scope, project_id: r.project_id || "" })),
            });
            importedRuleCount = (rr?.imported || []).length;
          } catch { /* */ }
        }
      }
      setImportSummary({ mcps: importedMcpCount, skills: importedSkillCount, rules: importedRuleCount });

      // 5. Paquete de reglas de partida (solo si el usuario eligió reglas de partida)
      if (rulesMode === "pack" && selectedPack && selectedPack !== "empty") {
        pushStep(
          L(
            `Aplicando paquete de reglas «${packName(curPack) || selectedPack}»…`,
            `Applying starter rules pack “${packName(curPack) || selectedPack}”…`,
          ),
        );
        const targetProjId =
          ruleScope === "project"
            ? createdProjects[0]?.id || ruleProject || projects[0]?.id || null
            : null;
        await api
          .post("/api/onboarding/rule-packs/apply", {
            pack: selectedPack,
            project_id: targetProjId,
          })
          .catch(() => {});
        completeStep(
          L(
            `Reglas «${packName(curPack) || selectedPack}» aplicadas`,
            `Rules “${packName(curPack) || selectedPack}” applied`,
          ),
        );
        await wait(240);
      }

      // 6. Arranque automático (si el usuario lo cambió)
      if (autostart?.supported && wantAutostart !== !!autostart.enabled) {
        pushStep(
          L(
            wantAutostart
              ? "Activando arranque automático al iniciar sesión…"
              : "Desactivando arranque automático…",
            wantAutostart
              ? "Enabling start at login…"
              : "Disabling start at login…",
          ),
        );
        await api
          .post("/api/system/autostart", {
            enabled: wantAutostart,
            confirm: true,
          })
          .catch(() => {});
        completeStep(
          L(
            wantAutostart
              ? "Arranque automático activado"
              : "Arranque automático desactivado",
            wantAutostart
              ? "Start at login enabled"
              : "Start at login disabled",
          ),
        );
        await wait(220);
      }

      // 7. Verificar estado real de autoconfiguración por agente (sin éxito silencioso si hubo fallos)
      let verifiedAgents = [];
      try {
        const stRes = await api.get("/api/agents/autoconfig/status");
        verifiedAgents = stRes?.agents ?? [];
        setAutoconfigAgents(verifiedAgents);
      } catch {
        setAutoconfigAgents([]);
      }
      const hasVerifyFailures = verifiedAgents.some((row) =>
        ["instructions", "hook", "mcp"].some((p) => ["error", "missing"].includes(row[p]?.status)),
      );

      await update({ onboarded: true, language: lang }).catch(() => {});
      reload();
      setApplyCurrent(
        hasVerifyFailures
          ? L("Configuración aplicada con piezas pendientes de revisión", "Configuration applied with items needing review")
          : L("Configuración aplicada correctamente", "Configuration applied successfully"),
      );
      setApplyPhase("done");

      const summary = {
        projectsCount: new Set([
          ...projects.map((p) => p.id),
          ...registeredProjectIds,
          ...createdProjects.map((p) => p.id),
        ]).size,
        agentsCount: agentsCfg.length,
        pack: packName(curPack) || L("Estándares globales", "Global standards"),
      };
      if (!hasVerifyFailures) {
        timerRef.current = setTimeout(
          () => {
            requestClose(() => {
              go("dashboard");
              onApplied?.(summary);
            });
          },
          reduced ? 300 : 1250,
        );
      }
    } catch (e) {
      setApplyError(
        e.message ||
          L(
            "Ocurrió un error al aplicar la configuración",
            "An error occurred while applying configuration",
          ),
      );
      setApplyPhase("idle");
    }
  };

  const skipAll = async () => {
    await update({ onboarded: true }).catch(() => {});
    requestClose();
  };

  const curPack = packs.find((p) => p.id === selectedPack);
  const previewFile = curPack?.files?.[0];
  const totalProjects = new Set([
    ...projects.map((project) => project.id),
    ...registeredProjectIds,
    ...chosen.map((c) => c.path),
  ]).size;
  const configuredIntegrations = integrations.filter((i) => i.configured);

  if (applyPhase !== "idle") {
    const pct = applyPhase === "done" ? 100 : Math.min(92, 18 + applyLog.length * 16);
    return (
      <div
        role="dialog"
        aria-modal="true"
        aria-label={L("Aplicando configuración", "Applying configuration")}
        style={{
          position: "fixed",
          inset: 0,
          zIndex: 75,
          background:
            "radial-gradient(ellipse 70% 55% at 50% 28%, rgba(124,124,240,.14), transparent 72%), var(--bg)",
          backdropFilter: "blur(24px)",
          WebkitBackdropFilter: "blur(24px)",
          display: "flex",
          flexDirection: "column",
          alignItems: "center",
          justifyContent: "center",
          padding: "32px 24px",
        }}
      >
        <div
          style={{
            width: "100%",
            maxWidth: 460,
            display: "flex",
            flexDirection: "column",
            gap: 24,
          }}
        >
          <div style={{ display: "flex", alignItems: "center", gap: 16 }}>
            {applyPhase === "done" ? (
              <div className="ob-success-ring" aria-hidden="true" style={{ width: 44, height: 44, flex: "none" }}>
                <svg
                  width="22"
                  height="22"
                  viewBox="0 0 24 24"
                  fill="none"
                  stroke="#2FB67C"
                  strokeWidth="2.6"
                  strokeLinecap="round"
                  strokeLinejoin="round"
                >
                  <path className="ob-success-check" d="M5 13l4 4L19 7" />
                </svg>
              </div>
            ) : (
              <div
                style={{
                  width: 44,
                  height: 44,
                  flex: "none",
                  borderRadius: 12,
                  display: "grid",
                  placeItems: "center",
                  background: "rgba(124,124,240,.14)",
                }}
              >
                <Isotype size={26} />
              </div>
            )}
            <div style={{ flex: 1, minWidth: 0 }}>
              <h2
                style={{
                  margin: 0,
                  fontSize: 21,
                  fontWeight: 600,
                  letterSpacing: "-0.02em",
                  color: applyPhase === "done" ? "#2FB67C" : "var(--fg)",
                }}
              >
                {applyPhase === "done"
                  ? L("Todo listo", "All set")
                  : L("Preparando tu entorno", "Setting up your workspace")}
              </h2>
              <p style={{ margin: "4px 0 0", fontSize: 13.5, color: "var(--muted)", lineHeight: 1.45 }}>
                {applyPhase === "done"
                  ? L("Abriendo tu panel de control…", "Opening your dashboard…")
                  : applyCurrent}
              </p>
            </div>
          </div>

          {/* Barra de progreso continua sin bordes pesados */}
          <div
            style={{
              width: "100%",
              height: 3,
              borderRadius: 999,
              background: "var(--line)",
              overflow: "hidden",
            }}
          >
            <div
              style={{
                width: `${pct}%`,
                height: "100%",
                borderRadius: 999,
                background: applyPhase === "done" ? "#2FB67C" : "var(--acc)",
                transition: "width 420ms cubic-bezier(0.22, 1, 0.36, 1), background 300ms ease",
              }}
            />
          </div>

          {applyLog.length > 0 && (
            <div
              style={{
                display: "flex",
                flexDirection: "column",
                gap: 10,
                paddingLeft: 4,
              }}
            >
              {applyLog.map((line, i) => (
                <div
                  key={i}
                  style={{
                    display: "flex",
                    alignItems: "center",
                    gap: 10,
                    fontSize: 13,
                    color: i === applyLog.length - 1 ? "var(--fg)" : "var(--muted)",
                    transition: "opacity 240ms ease, color 240ms ease",
                  }}
                >
                  <Icon
                    name="check"
                    size={14}
                    stroke={2.4}
                    style={{ color: "#2FB67C", flex: "none" }}
                  />
                  <span>{line}</span>
                </div>
              ))}
            </div>
          )}
        </div>
      </div>
    );
  }

  return (
    <div
      className="modal-backdrop"
      data-state={state}
      style={{
        position: "fixed",
        inset: 0,
        zIndex: 65,
        background: "rgba(5,6,9,.78)",
        display: "flex",
        flexDirection: "column",
        overflowY: "auto",
      }}
    >
      <div
        className="modal-panel"
        data-state={state}
        role="dialog"
        aria-modal="true"
        aria-label={L("Asistente de configuración inicial", "Setup wizard")}
        style={{
          flex: 1,
          display: "flex",
          flexDirection: "column",
          maxWidth: 1040,
          width: "100%",
          margin: "0 auto",
          padding: "18px 24px 28px",
          gap: 18,
        }}
      >
        {/* Barra superior */}
        <div
          style={{
            display: "flex",
            alignItems: "center",
            gap: 16,
            flexWrap: "wrap",
            paddingBottom: 14,
            borderBottom: "1px solid var(--line)",
          }}
        >
          <span title="Spec2Ship Project Assistant">
            <Logo size={28} />
          </span>

          <div
            style={{
              flex: 1,
              minWidth: 260,
              display: "flex",
              flexDirection: "column",
              gap: 6,
            }}
          >
            <div
              style={{
                display: "flex",
                justifyContent: "space-between",
                fontSize: 11.5,
              }}
            >
              <span className="mono" style={{ color: "var(--muted)" }}>
                {L(`Paso ${step + 1} de 6`, `Step ${step + 1} of 6`)}
              </span>
              <span style={{ fontWeight: 500 }}>{stepNames[step]}</span>
            </div>
            <div className="pbar-track" style={{ height: 4 }}>
              <div
                className="pbar-fill"
                style={{
                  background: "var(--acc)",
                  transform: `scaleX(${(step + 1) / 6})`,
                }}
              />
            </div>
            <div
              style={{
                display: "flex",
                gap: 12,
                flexWrap: "wrap",
                fontSize: 11,
              }}
            >
              {stepNames.map((label, i) => (
                <button
                  key={label}
                  type="button"
                  onClick={() => i <= step && setStep(i)}
                  disabled={i > step}
                  style={{
                    display: "inline-flex",
                    alignItems: "center",
                    gap: 5,
                    color:
                      i === step
                        ? "var(--fg)"
                        : i < step
                          ? "#2FB67C"
                          : "var(--muted)",
                    opacity: i > step ? 0.55 : 1,
                    cursor: i <= step ? "pointer" : "default",
                  }}
                >
                  <span
                    style={{
                      width: 6,
                      height: 6,
                      borderRadius: "50%",
                      background:
                        i === step
                          ? "var(--acc)"
                          : i < step
                            ? "#2FB67C"
                            : "var(--line)",
                    }}
                  />
                  {label}
                </button>
              ))}
            </div>
          </div>

          {step < 5 && (
            <button
              type="button"
              className="hv"
              onClick={skipAll}
              style={{
                padding: "6px 11px",
                borderRadius: 7,
                border: "1px solid var(--line)",
                fontSize: 12,
                color: "var(--muted)",
              }}
            >
              {L("Saltar el asistente", "Skip wizard")}
            </button>
          )}
        </div>

        {/* Contenido del paso */}
        <div
          className="glass-strong"
          style={{
            flex: 1,
            borderRadius: 16,
            padding: "26px 28px",
            display: "flex",
            flexDirection: "column",
            gap: 20,
          }}
        >
          {step === 0 && (
            <>
              <div>
                <h2
                  style={{
                    margin: 0,
                    fontSize: 22,
                    fontWeight: 600,
                    letterSpacing: "-.015em",
                  }}
                >
                  {L("Te damos la bienvenida", "Welcome")}
                </h2>
                <p
                  style={{
                    margin: "6px 0 0",
                    color: "var(--muted)",
                    lineHeight: 1.6,
                    maxWidth: 640,
                  }}
                >
                  {L(
                    "En unos minutos el panel estará listo para seguir tus proyectos y tus agentes. Todo lo que elijas aquí se puede cambiar después en Ajustes.",
                    "In a few minutes the dashboard will be ready to track your projects and agents. Everything you pick here can be changed later in Settings.",
                  )}
                </p>
              </div>

              <EcoHint
                title={L("Cómo funciona esta pantalla", "How this step works")}
                text={L(
                  "Define el idioma (interfaz, reportes QA e instrucciones que leen tus agentes), el tema visual, cuándo los agentes deben esperar tu aprobación antes de programar y la carpeta raíz donde viven tus proyectos.",
                  "Sets your language (UI, QA reports, and agent instruction blocks), visual theme, when agents must pause for plan approval before coding, and the root folder where your repositories live.",
                )}
              />

              <div
                style={{
                  display: "grid",
                  gridTemplateColumns: "repeat(auto-fit, minmax(260px, 1fr))",
                  gap: 16,
                }}
              >
                <div style={{ display: "flex", flexDirection: "column", gap: 8 }}>
                  <span style={{ fontWeight: 500, fontSize: 12.5 }}>
                    {L("Idioma", "Language")}
                  </span>
                  <div
                    style={{
                      display: "grid",
                      gridTemplateColumns: "1fr 1fr",
                      gap: 8,
                    }}
                  >
                    {[
                      ["es", "Español", "Interfaz y reportes"],
                      ["en", "English", "UI and reports"],
                    ].map(([code, title, sub]) => {
                      const on = lang === code;
                      return (
                        <button
                          key={code}
                          type="button"
                          onClick={() => pickLang(code)}
                          role="radio"
                          aria-checked={on}
                          style={{
                            textAlign: "left",
                            padding: "10px 12px",
                            borderRadius: 10,
                            border: `1px solid ${on ? "var(--acc)" : "var(--line)"}`,
                            background: on
                              ? "rgba(124,124,240,.08)"
                              : "var(--bg)",
                            display: "flex",
                            alignItems: "flex-start",
                            gap: 9,
                          }}
                        >
                          <span
                            style={{
                              width: 15,
                              height: 15,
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
                                  width: 7,
                                  height: 7,
                                  borderRadius: "50%",
                                  background: "var(--acc)",
                                }}
                              />
                            )}
                          </span>
                          <span style={{ display: "flex", flexDirection: "column", gap: 2 }}>
                            <span style={{ fontWeight: 600, fontSize: 13 }}>{title}</span>
                            <span style={{ fontSize: 11.5, color: "var(--muted)" }}>{sub}</span>
                          </span>
                        </button>
                      );
                    })}
                  </div>
                </div>

                <div style={{ display: "flex", flexDirection: "column", gap: 8 }}>
                  <span style={{ fontWeight: 500, fontSize: 12.5 }}>
                    {L("Tema visual", "Visual theme")}
                  </span>
                  <div
                    style={{
                      display: "grid",
                      gridTemplateColumns: "1fr 1fr",
                      gap: 8,
                    }}
                  >
                    {[
                      ["dark", L("Oscuro", "Dark"), L("Ideal para largas sesiones", "Easy on the eyes")],
                      ["light", L("Claro", "Light"), L("Alto contraste de día", "High daylight contrast")],
                    ].map(([mode, title, sub]) => {
                      const on = theme === mode;
                      return (
                        <button
                          key={mode}
                          type="button"
                          onClick={(e) => onThemeChange?.(mode, e)}
                          role="radio"
                          aria-checked={on}
                          style={{
                            textAlign: "left",
                            padding: "10px 12px",
                            borderRadius: 10,
                            border: `1px solid ${on ? "var(--acc)" : "var(--line)"}`,
                            background: on
                              ? "rgba(124,124,240,.08)"
                              : "var(--bg)",
                            display: "flex",
                            alignItems: "flex-start",
                            gap: 9,
                          }}
                        >
                          <span
                            style={{
                              width: 15,
                              height: 15,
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
                                  width: 7,
                                  height: 7,
                                  borderRadius: "50%",
                                  background: "var(--acc)",
                                }}
                              />
                            )}
                          </span>
                          <span style={{ display: "flex", flexDirection: "column", gap: 2 }}>
                            <span style={{ fontWeight: 600, fontSize: 13 }}>{title}</span>
                            <span style={{ fontSize: 11.5, color: "var(--muted)" }}>{sub}</span>
                          </span>
                        </button>
                      );
                    })}
                  </div>
                </div>
              </div>

              <label
                style={{
                  display: "flex",
                  alignItems: "flex-start",
                  gap: 10,
                  padding: "12px 14px",
                  borderRadius: 10,
                  border: "1px solid var(--line)",
                  background: "var(--bg)",
                  cursor: "pointer",
                  maxWidth: 580,
                }}
              >
                <input
                  type="checkbox"
                  checked={wantNotif}
                  onChange={(e) => setWantNotif(e.target.checked)}
                  style={{ accentColor: "var(--acc)", width: 15, height: 15, marginTop: 2 }}
                />
                <span style={{ display: "flex", flexDirection: "column", gap: 2 }}>
                  <span style={{ fontWeight: 500, fontSize: 12.5 }}>
                    {L("Activar notificaciones de agentes", "Enable agent notifications")}
                  </span>
                  <span style={{ fontSize: 11.5, color: "var(--muted)", lineHeight: 1.45 }}>
                    {L(
                      "Te avisa cuando un agente hace una pregunta, pide aprobar un plan o fallan los tests.",
                      "Alerts you when an agent asks a question, awaits plan approval, or tests fail.",
                    )}
                  </span>
                </span>
              </label>
            </>
          )}

          {step === 1 && (
            <LogicalProjectsStep drafts={logicalDrafts} setDrafts={setLogicalDrafts} />
          )}

          {step === 2 && (
            <>
              <div>
                <h2
                  style={{
                    margin: 0,
                    fontSize: 22,
                    fontWeight: 600,
                    letterSpacing: "-.015em",
                  }}
                >
                  {L("Elige tus proyectos", "Choose your projects")}
                </h2>
                <p
                  style={{
                    margin: "6px 0 0",
                    color: "var(--muted)",
                    lineHeight: 1.5,
                  }}
                >
                  {L(
                    `${found.length} proyectos encontrados · ${chosen.length} seleccionados para registrar.`,
                    `${found.length} projects found · ${chosen.length} selected to register.`,
                  )}
                </p>
              </div>
              <ScanRootNotice scan={scanInfo} onScanParent={continueFromWelcome} disabled={scanning} />
              <EcoHint
                title={L("Para qué sirve registrar proyectos", "Why register projects")}
                text={L(
                  "Cada proyecto registrado obtiene su tablero Kanban, mapa de código automático (PROJECT_MAP.md), red de casos de uso y trazabilidad de commits/QA. El analizador indica cómo leer la estructura de tu código.",
                  "Each registered project gets its own Kanban board, automatic code map (PROJECT_MAP.md), use-case network, and commit/QA traceability. The analyzer tells Spec2Ship how to parse your codebase.",
                )}
              />
              <div
                style={{
                  display: "grid",
                  gridTemplateColumns: "repeat(auto-fill, minmax(280px, 1fr))",
                  gap: 10,
                  maxHeight: 420,
                  overflowY: "auto",
                  paddingRight: 2,
                }}
              >
                {rows.map((r, idx) => {
                  const on = r.reg ? true : !!sel[r.path];
                  const det = r.detected_analyzer || "manual";
                  const an = analyzers[r.path] || "auto";
                  const noAnalyzer =
                    an === "manual" || (an === "auto" && det === "manual");
                  const iconProj = r.reg ?? {
                    id: r.project_id || r.name,
                    name: r.name,
                    color: PROJECT_PALETTE[idx % PROJECT_PALETTE.length],
                    has_icon: !!r.has_icon,
                  };
                  const iconUrl =
                    !r.reg && r.has_icon
                      ? `${baseUrl()}/api/onboarding/icon?path=${encodeURIComponent(r.path)}`
                      : null;
                  return (
                    <div key={r.path} data-project-card="" style={{ padding: 13, borderRadius: 11, border: `1px solid ${on ? 'var(--acc)' : 'var(--line)'}`, background: 'var(--bg)', display: 'flex', flexDirection: 'column', gap: 9, opacity: on ? 1 : 0.72, minWidth: 0, overflow: 'hidden' }}>
                      <div style={{ display: 'flex', alignItems: 'center', gap: 8, minWidth: 0 }}>
                        <input type="checkbox" disabled={!!r.reg} checked={on} onChange={() => setSel((x) => ({ ...x, [r.path]: !x[r.path] }))} style={{ accentColor: 'var(--acc)', width: 15, height: 15, flex: 'none' }} />
                        <ProjectIcon project={iconProj} iconUrl={iconUrl} size={22} />
                        <span style={{ fontWeight: 600, flex: 1, minWidth: 0 }} className="trunc">{r.name}</span>
                        <StackBadges stack={r.stack} size={15} align="right" fallback={null} />
                      </div>
                      <div
                        style={{
                          display: "flex",
                          alignItems: "center",
                          gap: 8,
                          minWidth: 0,
                        }}
                      >
                        <span
                          style={{
                            fontSize: 11.5,
                            color: "var(--muted)",
                            flex: "none",
                          }}
                        >
                          {L("Analizador", "Analyzer")}
                        </span>
                        <AnalyzerSelect
                          disabled={!!r.reg}
                          value={an}
                          ariaLabel={L(
                            `Analizador para ${r.name}`,
                            `Analyzer for ${r.name}`,
                          )}
                          onChange={(val) =>
                            setAnalyzers((a) => ({ ...a, [r.path]: val }))
                          }
                          options={[
                            {
                              value: "auto",
                              label: L(
                                `Automático (detectado: ${analyzerLabels[det] ?? det})`,
                                `Automatic (detected: ${analyzerLabels[det] ?? det})`,
                              ),
                            },
                            ...analyzerList.map((x) => ({
                              value: x.id,
                              label: x.name,
                            })),
                            { value: "manual", label: "Manual" },
                          ]}
                        />
                      </div>
                      <InsideLabel inside={r.reg ? null : r.inside} />
                      {r.reg ? (
                        <span
                          className="mono"
                          style={{ fontSize: 11, color: "#2FB67C" }}
                        >
                          {L("✓ ya registrado", "✓ already registered")}
                        </span>
                      ) : (
                        noAnalyzer && (
                          <span style={{ fontSize: 11.5, color: "#D29922" }}>
                            {L(
                              "Sin analizador: casos de uso a mano",
                              "No analyzer: add use cases manually",
                            )}
                          </span>
                        )
                      )}
                    </div>
                  );
                })}
                {!rows.length && (
                  <div style={{ color: "var(--muted)", padding: 16 }}>
                    {L(
                      "No se encontraron proyectos en esa ubicación.",
                      "No projects found in that location.",
                    )}
                  </div>
                )}
              </div>
              {chosen.length > 0 && logicalDrafts.some((d) => (d.name || "").trim()) && (
                <RepoLinkStep
                  selectedRepos={chosen}
                  logicalOptions={logicalDrafts.filter((d) => (d.name || "").trim()).map((d) => ({ id: d.tempId, name: d.name.trim(), color: d.color }))}
                  linksByPath={repoLinks}
                  onChangeLink={(p, next) => setRepoLinks((cur) => ({ ...cur, [p]: next }))}
                  onUncheckRepo={(p) => setSel((cur) => ({ ...cur, [p]: false }))}
                  onBackToStep1={() => setStep(1)}
                />
              )}
              <div style={{ display: "flex", gap: 8, alignItems: "center", marginTop: 6, flexWrap: "wrap" }}>
                <span style={{ flex: "1 1 240px", display: "flex", alignItems: "center", border: "1px solid var(--line)", borderRadius: 8, background: "var(--bg)", overflow: "hidden" }}>
                  <span style={{ padding: "0 10px", color: "var(--muted)", display: "grid", placeItems: "center" }}>
                    <Icon name="folder" size={14} />
                  </span>
                  <input
                    className="mono"
                    value={path}
                    onChange={(e) => setPath(e.target.value)}
                    onKeyDown={(e) => e.key === "Enter" && scanWorkspacePath()}
                    style={{ flex: 1, padding: "7px 8px 7px 0", fontSize: 12.5, background: "transparent", border: "none" }}
                  />
                </span>
                <PathBrowseButton mode="dir" value={path} onSelect={(selected) => { setPath(selected); scanWorkspacePath(selected); }} style={{ padding: "7px 12px", borderRadius: 8 }} />
                <button type="button" className="hv" disabled={scanning} onClick={() => scanWorkspacePath()} style={{ padding: "7px 12px", borderRadius: 8, border: "1px solid var(--line)", fontSize: 12, fontWeight: 500 }}>
                  {scanning ? L("Escaneando…", "Scanning…") : L("Reescanear", "Rescan")}
                </button>
              </div>
            </>
          )}

          {step === 3 && (
            <>
              <div style={{ display: "flex", flexDirection: "column", gap: 7, padding: "12px 14px", borderRadius: 10, border: "1px solid var(--line)", background: "var(--card)" }}>
                <span style={{ fontWeight: 600, fontSize: 12.5 }}>
                  {L("Aprobación de planes por agentes", "Agent plan approval")}
                </span>
                <div role="radiogroup" style={{ display: "flex", padding: 3, borderRadius: 8, background: "var(--elev)", gap: 2, maxWidth: 420 }}>
                  {[
                    ["never", L("Nunca", "Never")],
                    ["high", L("Alta y crítica", "High & critical")],
                    ["always", L("Siempre", "Always")],
                  ].map(([v, lbl]) => (
                    <button
                      key={v}
                      type="button"
                      role="radio"
                      aria-checked={planReview === v}
                      className={`seg ${planReview === v ? "on" : ""}`}
                      onClick={() => setPlanReview(v)}
                      style={{ flex: 1, padding: "6px 8px", borderRadius: 6, fontSize: 12, color: planReview === v ? "var(--fg)" : "var(--muted)" }}
                    >
                      {lbl}
                    </button>
                  ))}
                </div>
                <span style={{ fontSize: 11.5, color: "var(--muted)" }}>
                  {planReview === "never"
                    ? L("Los agentes implementan directamente tras planificar.", "Agents implement directly after planning.")
                    : planReview === "always"
                      ? L("Cada tarea nueva espera tu visto bueno antes de escribir código.", "Every task waits for your go-ahead before writing code.")
                      : L("Recomendado: solo las tareas de complejidad alta y crítica piden tu visto bueno.", "Recommended: only high and critical complexity tasks ask for approval.")}
                </span>
              </div>
              <div>
                <h2
                  style={{
                    margin: 0,
                    fontSize: 22,
                    fontWeight: 600,
                    letterSpacing: "-.015em",
                  }}
                >
                  {L(
                    "¿Con qué agentes trabajas?",
                    "Which agents do you work with?",
                  )}
                </h2>
                <p
                  style={{
                    margin: "6px 0 0",
                    color: "var(--muted)",
                    lineHeight: 1.5,
                  }}
                >
                  {L(
                    "Elige los que usas. De cada uno te pediremos un nombre, su rol y cómo quieres que le lleguen tus mensajes.",
                    "Pick the ones you use. For each one we will ask for a name, role, and how messages should be delivered.",
                  )}
                </p>
              </div>
              <EcoHint
                title={L("Cómo se conectan los agentes al ecosistema", "How agents connect to the ecosystem")}
                text={L(
                  "Cada agente recibe automáticamente instrucciones globales Memory-First (CLAUDE.md, GEMINI.md, AGENTS.md…), un hook de buzón y el servidor MCP del Grafo Neuronal para empezar a trabajar sin configuración manual.",
                  "Each agent automatically receives Memory-First global instructions (CLAUDE.md, GEMINI.md, AGENTS.md…), an inbox hook, and the Neural Memory Graph MCP server so you can start right away with zero manual setup.",
                )}
              />
              <div style={{ display: "flex", alignItems: "center", gap: 8, flexWrap: "wrap" }}>
                <label
                  style={{
                    flex: "1 1 260px",
                    display: "flex",
                    alignItems: "center",
                    gap: 9,
                    padding: "9px 12px",
                    borderRadius: 9,
                    border: "1px solid var(--line)",
                    background: "var(--bg)",
                    fontSize: 12.5,
                    cursor: "pointer",
                  }}
                >
                  <input
                    type="checkbox"
                    checked={autoConnectAgents}
                    onChange={(e) => setAutoConnectAgents(e.target.checked)}
                    style={{ accentColor: "var(--acc)", width: 15, height: 15 }}
                  />
                  <span>
                    {L(
                      "Instalar automáticamente instrucciones, hooks y MCP del Grafo de Memoria en mis agentes",
                      "Automatically install instructions, hooks, and Memory Graph MCP for my agents",
                    )}
                  </span>
                </label>
                {(() => {
                  const missingDetected = installedAgents.filter(
                    (p) =>
                      !agentsCfg.some(
                        (a) => a.name.toLowerCase() === p.name.toLowerCase(),
                      ),
                  );
                  if (!missingDetected.length) return null;
                  return (
                    <button
                      type="button"
                      className="hv"
                      onClick={async () => {
                        for (const p of missingDetected) {
                          await api
                            .post("/api/agents/config", {
                              name: p.name,
                              role: p.role || "",
                              roles: [],
                              color: p.color || "#8B93A1",
                              delivery: p.delivery || "manual",
                            })
                            .catch(() => {});
                        }
                        refreshAgents();
                        toast(
                          L(
                            `${missingDetected.length} agente${missingDetected.length === 1 ? "" : "s"} instalado${missingDetected.length === 1 ? "" : "s"} conectado${missingDetected.length === 1 ? "" : "s"}`,
                            `${missingDetected.length} installed agent${missingDetected.length === 1 ? "" : "s"} connected`,
                          ),
                          missingDetected.map((p) => p.name).join(", "),
                        );
                      }}
                      style={{
                        padding: "9px 13px",
                        borderRadius: 9,
                        border: "1px solid var(--acc)",
                        background: tint("#7C7CF0", 0.14),
                        color: "var(--txt)",
                        fontSize: 12,
                        fontWeight: 600,
                        whiteSpace: "nowrap",
                      }}
                    >
                      {L(
                        `Conectar ${missingDetected.length} detectado${missingDetected.length === 1 ? "" : "s"}`,
                        `Connect ${missingDetected.length} detected`,
                      )}
                    </button>
                  );
                })()}
              </div>
              <div
                className="scroll-shadows"
                style={{
                  display: "grid",
                  gridTemplateColumns: "repeat(auto-fill, minmax(225px, 1fr))",
                  gap: 10,
                  maxHeight: 280,
                  overflowY: "auto",
                  paddingRight: 4,
                  alignContent: "start",
                }}
              >
                {installedAgents
                  .filter(
                    (p) =>
                      !agentsCfg.some(
                        (a) => a.name.toLowerCase() === p.name.toLowerCase(),
                      ),
                  )
                  .map((p) => {
                    const caps = p.capabilities || {};
                    const compatLabel =
                      p.compatibility === "full"
                        ? L("Autoconfigurable", "Auto-configurable")
                        : p.compatibility === "partial"
                          ? L("Compatible", "Compatible")
                          : L("Modo manual", "Manual mode");
                    const compatColor =
                      p.compatibility === "full"
                        ? "#2FB67C"
                        : p.compatibility === "partial"
                          ? "#4C8DFF"
                          : "#D29922";
                    const capTags = [
                      caps.instructions && L("Instrucciones", "Instructions"),
                      caps.hook && "Hook",
                      caps.mcp && "MCP",
                      caps.runner && L("Chat en vivo", "Live chat"),
                    ].filter(Boolean);
                    return (
                      <button
                        key={p.id}
                        type="button"
                        className="card hv"
                        onClick={() =>
                          setAgentModal({
                            preset: {
                              id: p.id,
                              name: p.name,
                              role: p.role,
                              roleEn: p.role,
                              color: p.color,
                              autoDelivery: p.delivery,
                            },
                          })
                        }
                        style={{
                          textAlign: "left",
                          padding: 13,
                          borderRadius: 11,
                          border: "1px solid rgba(124,124,240,.42)",
                          background: "var(--bg)",
                          display: "flex",
                          flexDirection: "column",
                          gap: 7,
                        }}
                      >
                        <div
                          style={{
                            display: "flex",
                            alignItems: "center",
                            gap: 9,
                          }}
                        >
                          <AgentAvatar name={p.name} color={p.color} size={30} />
                          <div style={{ flex: 1, minWidth: 0 }}>
                            <div className="trunc" style={{ fontWeight: 600 }}>
                              {p.name}
                            </div>
                            {p.evidence && (
                              <div
                                className="mono trunc"
                                style={{ fontSize: 10, color: "var(--muted)" }}
                              >
                                {p.evidence}
                              </div>
                            )}
                          </div>
                        </div>
                        <span
                          style={{
                            fontSize: 12,
                            color: "var(--muted)",
                            lineHeight: 1.4,
                            flex: 1,
                          }}
                        >
                          {p.role || L("Agente detectado en tu equipo", "Agent detected on your machine")}
                        </span>
                        <div
                          style={{
                            display: "flex",
                            alignItems: "center",
                            flexWrap: "wrap",
                            gap: 5,
                          }}
                        >
                          <span
                            className="mono"
                            style={{
                              fontSize: 10,
                              color: compatColor,
                              fontWeight: 600,
                            }}
                          >
                            {compatLabel}
                          </span>
                          {capTags.length > 0 && (
                            <span
                              className="mono trunc"
                              style={{ fontSize: 10, color: "var(--muted)" }}
                            >
                              · {capTags.join(" · ")}
                            </span>
                          )}
                        </div>
                      </button>
                    );
                  })}
                <button
                  type="button"
                  className="hv"
                  onClick={() =>
                    setAgentModal({
                      preset: {
                        id: "custom",
                        name: "",
                        role: "",
                        roleEn: "",
                        color: "#7C7CF0",
                        autoDelivery: null,
                      },
                    })
                  }
                  style={{
                    padding: 13,
                    borderRadius: 11,
                    border: "1.5px dashed var(--line)",
                    background: "transparent",
                    display: "flex",
                    flexDirection: "column",
                    alignItems: "center",
                    justifyContent: "center",
                    gap: 6,
                    color: "var(--muted)",
                    minHeight: 116,
                  }}
                >
                  <Icon name="plus" size={18} />
                  <span style={{ fontWeight: 500, color: "var(--fg)" }}>
                    {L("Agente personalizado", "Custom agent")}
                  </span>
                </button>
              </div>

              <div
                style={{
                  border: "1px solid var(--line)",
                  borderRadius: 11,
                  background: "var(--bg)",
                  padding: "12px 14px",
                  display: "flex",
                  flexDirection: "column",
                  gap: 8,
                }}
              >
                <span style={{ fontSize: 12, fontWeight: 600 }}>
                  {L("Tus agentes", "Your agents")}{" "}
                  <span className="mono" style={{ color: "var(--muted)" }}>
                    ({agentsCfg.length})
                  </span>
                </span>
                {!agentsCfg.length ? (
                  <span style={{ fontSize: 12.5, color: "var(--muted)" }}>
                    {L(
                      "Ninguno todavía. Puedes seguir sin agentes y añadirlos después.",
                      "None yet. You can continue without agents and add them later.",
                    )}
                  </span>
                ) : (
                  <div
                    className="scroll-shadows"
                    style={{
                      display: "flex",
                      flexDirection: "column",
                      gap: 6,
                      maxHeight: 152,
                      overflowY: "auto",
                      paddingRight: 4,
                    }}
                  >
                    {agentsCfg.map((a) => (
                      <div
                        key={a.name}
                        style={{
                          display: "flex",
                          alignItems: "center",
                          gap: 10,
                          padding: "6px 8px",
                          borderRadius: 8,
                          background: "var(--card)",
                          border: "1px solid var(--line)",
                        }}
                      >
                        <AgentAvatar
                          name={a.name}
                          color={a.color || "#8B93A1"}
                          size={26}
                        />
                        <span style={{ fontWeight: 500 }}>{a.name}</span>
                        <span
                          className="trunc"
                          style={{
                            fontSize: 12,
                            color: "var(--muted)",
                            flex: 1,
                          }}
                        >
                          {a.role}
                        </span>
                        <DeliveryBadge delivery={a.delivery} />
                      </div>
                    ))}
                  </div>
                )}
              </div>
            </>
          )}

          {step === 4 && (
            <>
              <div>
                <h2
                  style={{
                    margin: 0,
                    fontSize: 22,
                    fontWeight: 600,
                    letterSpacing: "-.015em",
                  }}
                >
                  {L("Integraciones · opcional", "Integrations · optional")}
                </h2>
                <p
                  style={{
                    margin: "6px 0 0",
                    color: "var(--muted)",
                    lineHeight: 1.5,
                  }}
                >
                  {L(
                    "Conecta las herramientas donde ya trabajas. Las claves se guardan solo en este equipo y puedes saltarte este paso.",
                    "Connect the tools you already use. Keys stay on this machine and you can skip this step.",
                  )}
                </p>
              </div>
              <EcoHint
                title={L("Función de las integraciones", "Role of integrations")}
                text={L(
                  "GitHub y GitLab alimentan la vista de Repositorio (PRs, MRs y pipelines); Basecamp, Jira y Linear permiten publicar reportes mensuales o importar tareas. Todas las credenciales se almacenan en el llavero local.",
                  "GitHub and GitLab power the Repository view (PRs, MRs, and pipelines); Basecamp, Jira, and Linear let you publish monthly reports or import tasks. All credentials remain in your local keychain.",
                )}
              />
              <div
                className="scroll-shadows"
                style={{
                  display: "grid",
                  gridTemplateColumns: "repeat(auto-fill, minmax(260px, 1fr))",
                  gap: 12,
                  maxHeight: 360,
                  overflowY: "auto",
                  paddingRight: 4,
                  alignContent: "start",
                }}
              >
                {integrations.map((item) => (
                  <IntegrationItem
                    key={item.id}
                    item={item}
                    variant="card"
                    onConfigure={setConnModal}
                    onTest={testIntegration}
                    testing={testingInt === item.id}
                  />
                ))}
              </div>
            </>
          )}

          {step === 5 && (
            <>
              <div>
                <h2 style={{ margin: 0, fontSize: 18, fontWeight: 600, letterSpacing: "-0.015em" }}>
                  {L("Servidores MCP", "MCP servers")}
                </h2>
                <p style={{ margin: "4px 0 0", fontSize: 13, color: "var(--muted)" }}>
                  {L(
                    "Importa los servidores MCP que ya usas en tus agentes sin duplicarlos.",
                    "Import MCP servers you already use across your agents without duplicates.",
                  )}
                </p>
              </div>
              <ImportMcpsStep selectedMcps={selectedMcps} setSelectedMcps={setSelectedMcps} />
            </>
          )}

          {step === 6 && (
            <>
              <div>
                <h2
                  style={{
                    margin: 0,
                    fontSize: 22,
                    fontWeight: 600,
                    letterSpacing: "-.015em",
                  }}
                >
                  {L("Reglas de partida", "Starter rules")}
                </h2>
                <p
                  style={{
                    margin: "6px 0 0",
                    color: "var(--muted)",
                    lineHeight: 1.5,
                  }}
                >
                  {L(
                    "Un punto de partida para que los agentes trabajen igual en todos tus proyectos. Podrás editarlas en Guías y reglas.",
                    "A starting point so agents follow the same standards across your projects. You can edit them later in Guides & rules.",
                  )}
                </p>
              </div>
              <EcoHint
                title={L("Cómo influyen las reglas en el ecosistema", "How rules guide the ecosystem")}
                text={L(
                  "Estas guías se suman a los estándares globales obligatorios (planificación, commits, QA y nomenclatura de artefactos) y son leídas por tus agentes antes de diseñar o escribir código en cada proyecto.",
                  "These guides complement the mandatory global standards (planning, commits, QA, and artifact naming) and are read by your agents before designing or writing code in any project.",
                )}
              />

              <div
                role="radiogroup"
                aria-label={L("Origen de guías y reglas", "Guides and rules source")}
                style={{
                  display: "inline-flex",
                  padding: 3,
                  borderRadius: 9,
                  background: "var(--elev)",
                  gap: 2,
                  alignSelf: "flex-start",
                }}
              >
                {[
                  ["import", L("Importar desde agentes y proyectos", "Import from agents & projects")],
                  ["pack", L("Usar reglas de partida", "Use starter rule packs")],
                ].map(([v, lbl]) => (
                  <button
                    key={v}
                    type="button"
                    role="radio"
                    aria-checked={rulesMode === v}
                    className={`seg ${rulesMode === v ? "on" : ""}`}
                    onClick={() => setRulesMode(v)}
                    style={{
                      padding: "6px 12px",
                      borderRadius: 7,
                      fontSize: 12.5,
                      fontWeight: rulesMode === v ? 600 : 400,
                      color: rulesMode === v ? "var(--fg)" : "var(--muted)",
                    }}
                  >
                    {lbl}
                  </button>
                ))}
              </div>

              {rulesMode === "import" ? (
                <ImportRulesSkillsStep
                  repoPaths={chosen.map((r) => r.path)}
                  selectedRules={selectedRules}
                  setSelectedRules={setSelectedRules}
                  selectedSkills={selectedSkills}
                  setSelectedSkills={setSelectedSkills}
                  fallbackPackUI={
                    <button
                      type="button"
                      className="hv"
                      onClick={() => setRulesMode("pack")}
                      style={{
                        alignSelf: "flex-start",
                        padding: "7px 14px",
                        borderRadius: 8,
                        border: "1px solid var(--acc)",
                        background: "rgba(124,124,240,.12)",
                        fontSize: 12.5,
                        fontWeight: 500,
                      }}
                    >
                      {L("Elegir un paquete de reglas de partida", "Choose a starter rules pack")}
                    </button>
                  }
                />
              ) : (
                <>
                  <div
                    style={{
                      display: "flex",
                      alignItems: "center",
                      gap: 10,
                      flexWrap: "wrap",
                    }}
                  >
                    <span style={{ fontSize: 12, color: "var(--muted)" }}>
                      {L("Dónde aplicarlas", "Where to apply")}
                    </span>
                    <div
                      role="radiogroup"
                      style={{
                        display: "flex",
                        padding: 3,
                        borderRadius: 8,
                        background: "var(--elev)",
                        gap: 2,
                      }}
                    >
                      {[
                        ["all", L("Para todos los proyectos", "For all projects")],
                        [
                          "project",
                          L("Solo para un proyecto", "Single project only"),
                        ],
                      ].map(([v, l]) => (
                    <button
                      key={v}
                      type="button"
                      role="radio"
                      aria-checked={ruleScope === v}
                      className={`seg ${ruleScope === v ? "on" : ""}`}
                      onClick={() => setRuleScope(v)}
                      style={{
                        padding: "5px 11px",
                        borderRadius: 6,
                        fontSize: 12,
                        color: ruleScope === v ? "var(--fg)" : "var(--muted)",
                      }}
                    >
                      {l}
                    </button>
                  ))}
                </div>
                {ruleScope === "project" && (
                  <Select
                    value={ruleProject}
                    onChange={(val) => setRuleProject(val)}
                    options={[
                      ...projects.map((p) => ({ value: p.id, label: p.name })),
                      ...chosen.map((c) => ({ value: c.name, label: c.name })),
                    ]}
                    style={{ width: 200, padding: "6px 10px", fontSize: 12.5 }}
                  />
                )}
              </div>

              <div
                style={{
                  padding: "8px 12px",
                  borderRadius: 8,
                  border: "1px solid var(--line)",
                  background: "var(--elev)",
                  fontSize: 12,
                  color: "var(--muted)",
                }}
              >
                {L(
                  "Nunca se sobrescriben tus archivos: los que ya existan se dejan como están.",
                  "Existing files are never overwritten: anything already present is left untouched.",
                )}
              </div>

              <div
                style={{
                  display: "grid",
                  gridTemplateColumns:
                    "minmax(240px, 1fr) minmax(300px, 1.35fr)",
                  gap: 14,
                  alignItems: "start",
                }}
              >
                <div
                  style={{ display: "flex", flexDirection: "column", gap: 8 }}
                >
                  {packs.map((p) => {
                    const on = selectedPack === p.id;
                    return (
                      <button
                        key={p.id}
                        type="button"
                        role="radio"
                        aria-checked={on}
                        onClick={() => setSelectedPack(p.id)}
                        style={{
                          textAlign: "left",
                          padding: "10px 12px",
                          borderRadius: 10,
                          border: `1px solid ${on ? "var(--acc)" : "var(--line)"}`,
                          background: on
                            ? "rgba(124,124,240,.08)"
                            : "var(--bg)",
                          display: "flex",
                          alignItems: "flex-start",
                          gap: 10,
                        }}
                      >
                        <span
                          style={{
                            width: 15,
                            height: 15,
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
                                width: 7,
                                height: 7,
                                borderRadius: "50%",
                                background: "var(--acc)",
                              }}
                            />
                          )}
                        </span>
                        <span
                          style={{
                            display: "flex",
                            flexDirection: "column",
                            gap: 2,
                          }}
                        >
                          <span style={{ fontWeight: 600 }}>{packName(p)}</span>
                          <span
                            style={{
                              fontSize: 11.5,
                              color: "var(--muted)",
                              lineHeight: 1.45,
                            }}
                          >
                            {packDesc(p)}
                          </span>
                        </span>
                      </button>
                    );
                  })}
                </div>
                <div
                  style={{
                    border: "1px solid var(--line)",
                    borderRadius: 10,
                    background: "var(--bg)",
                    overflow: "hidden",
                    maxHeight: 340,
                    display: "flex",
                    flexDirection: "column",
                  }}
                >
                  <div
                    className="mono"
                    style={{
                      display: "flex",
                      alignItems: "center",
                      gap: 8,
                      padding: "8px 12px",
                      borderBottom: "1px solid var(--line)",
                      background: "var(--elev)",
                      fontSize: 11,
                      color: "var(--muted)",
                    }}
                  >
                    <span className="trunc" style={{ flex: 1 }}>
                      {L("Vista previa", "Preview")} ·{" "}
                      {previewFile?.name ?? L("sin archivos", "no files")} ·{" "}
                      {packName(curPack)}
                    </span>
                    {previewFile && (
                      <button
                        type="button"
                        className="hv"
                        onClick={() => {
                          try {
                            navigator.clipboard.writeText(previewFile.preview);
                          } catch {
                            /* */
                          }
                          toast(L("Vista previa copiada", "Preview copied"));
                        }}
                        style={{
                          padding: "2px 7px",
                          borderRadius: 5,
                          border: "1px solid var(--line)",
                        }}
                      >
                        {L("Copiar", "Copy")}
                      </button>
                    )}
                  </div>
                  <div style={{ padding: 14, overflowY: "auto", fontSize: 12 }}>
                    {previewFile ? (
                      <Markdown source={previewFile.preview} />
                    ) : (
                      <span style={{ color: "var(--muted)" }}>
                        {L(
                          "No se añadirá ningún archivo de reglas.",
                          "No rule files will be added.",
                        )}
                      </span>
                    )}
                  </div>
                </div>
              </div>
                </>
              )}
            </>
          )}

          {step === 7 && (
            <div
              style={{
                display: "flex",
                flexDirection: "column",
                alignItems: "center",
                gap: 18,
                padding: "12px 0",
              }}
            >
              <span
                style={{
                  width: 48,
                  height: 48,
                  borderRadius: "50%",
                  display: "grid",
                  placeItems: "center",
                  background: "rgba(47,182,124,.16)",
                  color: "#2FB67C",
                  border: "1px solid rgba(47,182,124,.35)",
                }}
              >
                <Icon name="check" size={24} stroke={2.5} />
              </span>
              <div style={{ textAlign: "center" }}>
                <h2 style={{ margin: 0, fontSize: 22, fontWeight: 600 }}>
                  {L("Resumen de configuración", "Configuration summary")}
                </h2>
                <p style={{ margin: "5px 0 0", color: "var(--muted)" }}>
                  {L(
                    "Revisa tus selecciones antes de aplicarlas. Podrás modificar cualquier opción después en Ajustes.",
                    "Review your selections before applying them. You can change any option later in Settings.",
                  )}
                </p>
              </div>

              <div style={{ width: "100%", maxWidth: 640 }}>
                <EcoHint
                  title={L("Qué sucederá al aplicar", "What happens when you apply")}
                  text={L(
                    "Spec2Ship guardará tus preferencias, registrará los proyectos elegidos, generará sus mapas de código (PROJECT_MAP.md), sincronizará la red de casos de uso e instalará las instrucciones y hooks de tus agentes automáticamente.",
                    "Spec2Ship will save your preferences, register selected projects, generate their code maps (PROJECT_MAP.md), sync the use-case network, and automatically install instructions and hooks for your agents.",
                  )}
                />
              </div>

              {applyError && (
                <div
                  role="alert"
                  style={{
                    width: "100%",
                    maxWidth: 640,
                    padding: "9px 12px",
                    borderRadius: 9,
                    border: "1px solid rgba(240,82,82,.45)",
                    background: "rgba(240,82,82,.08)",
                    color: "#F05252",
                    fontSize: 12.5,
                  }}
                >
                  {applyError}
                </div>
              )}

              <div
                style={{
                  width: "100%",
                  maxWidth: 640,
                  border: "1px solid var(--line)",
                  borderRadius: 12,
                  background: "var(--bg)",
                  overflow: "hidden",
                }}
              >
                {[
                  [
                    L("Idioma y tema", "Language & theme"),
                    `${lang === "en" ? "English" : "Español"} · ${theme === "light" ? L("Claro", "Light") : L("Oscuro", "Dark")}`,
                  ],
                  [
                    L("Aprobación de planes", "Plan approval"),
                    planReview === "never"
                      ? L("Nunca", "Never")
                      : planReview === "always"
                        ? L("Siempre", "Always")
                        : L("Complejidad alta y crítica", "High & critical complexity"),
                  ],
                  [
                    L("Notificaciones", "Notifications"),
                    wantNotif ? L("Activadas", "Enabled") : L("Desactivadas", "Disabled"),
                  ],
                  [L("Carpeta", "Folder"), path],
                  [
                    L("Proyectos", "Projects"),
                    chosen.length
                      ? L(
                          `${chosen.length} por registrar · ${totalProjects} en total`,
                          `${chosen.length} to register · ${totalProjects} total`,
                        )
                      : L(
                          `${totalProjects} registrados`,
                          `${totalProjects} registered`,
                        ),
                  ],
                  [
                    L("Agentes", "Agents"),
                    agentsCfg.length
                      ? `${agentsCfg.map((a) => a.name).join(", ")}${autoConnectAgents ? L(" (instrucciones, hooks y MCP automáticos)", " (auto instructions, hooks & MCP)") : ""}`
                      : L(
                          "ninguno (puedes añadirlos luego)",
                          "none (you can add them later)",
                        ),
                  ],
                  [
                    L("Integraciones", "Integrations"),
                    configuredIntegrations.length
                      ? configuredIntegrations.map((i) => i.name).join(", ")
                      : L("ninguna", "none"),
                  ],
                  [
                    L("Reglas de partida", "Starter rules"),
                    selectedPack === "empty"
                      ? L("Solo estándares globales", "Global standards only")
                      : packName(curPack) || selectedPack,
                  ],
                  ...(modifiedFiles.length
                    ? [[
                        L(
                          "Archivos de agentes modificados (.orch-bak)",
                          "Modified agent config files (.orch-bak)",
                        ),
                        modifiedFiles.join(", "),
                      ]]
                    : []),
                ].map(([k, v], i, arr) => (
                  <div
                    key={k}
                    style={{
                      display: "flex",
                      justifyContent: "space-between",
                      gap: 16,
                      padding: "10px 14px",
                      borderBottom:
                        i === arr.length - 1 ? 0 : "1px solid var(--line)",
                      fontSize: 12.5,
                    }}
                  >
                    <span style={{ color: "var(--muted)" }}>{k}</span>
                    <span
                      className="mono"
                      style={{ textAlign: "right", color: "var(--fg)" }}
                    >
                      {v}
                    </span>
                  </div>
                ))}
              </div>

              {autostart?.supported && (
                <label
                  style={{
                    width: "100%",
                    maxWidth: 640,
                    display: "flex",
                    alignItems: "flex-start",
                    gap: 10,
                    padding: "11px 14px",
                    border: "1px solid var(--line)",
                    borderRadius: 12,
                    background: "var(--bg)",
                    cursor: "pointer",
                  }}
                >
                  <input
                    type="checkbox"
                    checked={wantAutostart}
                    onChange={(e) => setWantAutostart(e.target.checked)}
                    style={{
                      accentColor: "var(--acc)",
                      width: 15,
                      height: 15,
                      marginTop: 2,
                    }}
                  />
                  <span
                    style={{ display: "flex", flexDirection: "column", gap: 3 }}
                  >
                    <span style={{ fontWeight: 500, fontSize: 13 }}>
                      {L(
                        "Arrancar Spec2Ship al iniciar sesión (opcional)",
                        "Start Spec2Ship when I log in (optional)",
                      )}
                    </span>
                    <span style={{ fontSize: 12, color: "var(--muted)" }}>
                      {L("Se crea ", "Creates ")}
                      <span className="mono">{home(autostart.file)}</span>
                      {L(
                        ". Puedes quitarlo en Ajustes › Sistema.",
                        ". You can turn it off in Settings › System.",
                      )}
                    </span>
                  </span>
                </label>
              )}

              {autoconfigAgents && (
                <AutoconfigVerifyStep
                  agents={autoconfigAgents}
                  warnings={autoconfigWarnings}
                  importSummary={importSummary}
                  onRefresh={async () => {
                    const r = await api.get("/api/agents/autoconfig/status").catch(() => ({ agents: [] }));
                    setAutoconfigAgents(r?.agents ?? []);
                  }}
                />
              )}

              <div
                style={{
                  display: "flex",
                  gap: 10,
                  flexWrap: "wrap",
                  justifyContent: "center",
                  marginTop: 4,
                }}
              >
                <button
                  type="button"
                  className="hv"
                  onClick={() => setStep(6)}
                  style={{
                    padding: "9px 16px",
                    borderRadius: 8,
                    border: "1px solid var(--line)",
                    fontWeight: 500,
                  }}
                >
                  {L("Atrás", "Back")}
                </button>
                {autoconfigAgents ? (
                  <button
                    type="button"
                    className="btnp"
                    onClick={() => requestClose(() => go("dashboard"))}
                    style={{
                      padding: "9px 22px",
                      borderRadius: 8,
                      background: "var(--acc)",
                      color: "var(--accfg)",
                      fontWeight: 600,
                    }}
                  >
                    {L("Finalizar e ir al panel", "Finish & open dashboard")}
                  </button>
                ) : (
                  <button
                    type="button"
                    className="btnp"
                    onClick={applyAllConfiguration}
                    style={{
                      padding: "9px 22px",
                      borderRadius: 8,
                      background: "var(--acc)",
                      color: "var(--accfg)",
                      fontWeight: 600,
                    }}
                  >
                    {L("Aplicar configuración", "Apply configuration")}
                  </button>
                )}
              </div>
            </div>
          )}

          {/* Barra inferior (Pasos 0–6) */}
          {step < 7 && (
            <div
              style={{
                marginTop: "auto",
                paddingTop: 14,
                borderTop: "1px solid var(--line)",
                display: "flex",
                alignItems: "center",
                gap: 10,
                flexWrap: "wrap",
              }}
            >
              {step > 0 && (
                <button
                  type="button"
                  className="hv"
                  onClick={() => setStep((s) => Math.max(0, s - 1))}
                  style={{
                    padding: "8px 14px",
                    borderRadius: 8,
                    border: "1px solid var(--line)",
                  }}
                >
                  {L("Atrás", "Back")}
                </button>
              )}
              <span style={{ marginLeft: "auto" }} />
              <button
                type="button"
                className="hv"
                disabled={step === 2 && chosen.length > 0 && logicalDrafts.some((d) => (d.name || "").trim()) && hasUnlinkedSelectedRepos(chosen, repoLinks)}
                onClick={() => setStep((s) => Math.min(7, s + 1))}
                style={{
                  padding: "8px 12px",
                  borderRadius: 8,
                  color: "var(--muted)",
                }}
              >
                {L("Saltar este paso", "Skip this step")}
              </button>
              {step === 0 && (
                <button
                  type="button"
                  className="btnp"
                  onClick={continueFromWelcome}
                  style={{
                    padding: "8px 16px",
                    borderRadius: 8,
                    background: "var(--acc)",
                    color: "var(--accfg)",
                    fontWeight: 500,
                  }}
                >
                  {L("Continuar", "Continue")}
                </button>
              )}
              {step === 1 && (
                <button
                  type="button"
                  className="btnp"
                  disabled={scanning}
                  onClick={continueFromLogicalProjects}
                  style={{
                    padding: "8px 16px",
                    borderRadius: 8,
                    background: "var(--acc)",
                    color: "var(--accfg)",
                    fontWeight: 500,
                  }}
                >
                  {scanning ? L("Escaneando…", "Scanning…") : L("Continuar", "Continue")}
                </button>
              )}
              {step === 2 && (
                <button
                  type="button"
                  className="btnp"
                  disabled={chosen.length > 0 && logicalDrafts.some((d) => (d.name || "").trim()) && hasUnlinkedSelectedRepos(chosen, repoLinks)}
                  onClick={continueFromProjects}
                  style={{
                    padding: "8px 16px",
                    borderRadius: 8,
                    background: "var(--acc)",
                    color: "var(--accfg)",
                    fontWeight: 500,
                  }}
                >
                  {chosen.length
                    ? L(
                        `Continuar (${chosen.length} seleccionado${chosen.length === 1 ? "" : "s"})`,
                        `Continue (${chosen.length} selected)`,
                      )
                    : L("Continuar", "Continue")}
                </button>
              )}
              {step === 3 && (
                <button
                  type="button"
                  className="btnp"
                  onClick={() => setStep(4)}
                  style={{
                    padding: "8px 16px",
                    borderRadius: 8,
                    background: "var(--acc)",
                    color: "var(--accfg)",
                    fontWeight: 500,
                  }}
                >
                  {agentsCfg.length
                    ? L("Continuar", "Continue")
                    : L("Continuar sin agentes", "Continue without agents")}
                </button>
              )}
              {step === 4 && (
                <button
                  type="button"
                  className="btnp"
                  onClick={() => setStep(5)}
                  style={{
                    padding: "8px 16px",
                    borderRadius: 8,
                    background: "var(--acc)",
                    color: "var(--accfg)",
                    fontWeight: 500,
                  }}
                >
                  {L("Continuar", "Continue")}
                </button>
              )}
              {step === 5 && (
                <button
                  type="button"
                  className="btnp"
                  onClick={() => setStep(6)}
                  style={{
                    padding: "8px 16px",
                    borderRadius: 8,
                    background: "var(--acc)",
                    color: "var(--accfg)",
                    fontWeight: 500,
                  }}
                >
                  {L("Continuar", "Continue")}
                </button>
              )}
              {step === 6 && (
                <button
                  type="button"
                  className="btnp"
                  onClick={() => setStep(7)}
                  style={{
                    padding: "8px 16px",
                    borderRadius: 8,
                    background: "var(--acc)",
                    color: "var(--accfg)",
                    fontWeight: 500,
                  }}
                >
                  {L("Ver resumen", "Review summary")}
                </button>
              )}
            </div>
          )}
        </div>
      </div>

      {agentModal && (
        <AgentModal
          preset={agentModal.preset}
          existingNames={agentsCfg.map((a) => a.name)}
          onClose={() => setAgentModal(null)}
          onSaved={(saved, meta) => {
            refreshAgents();
            if (meta?.hookInstalled)
              setModifiedFiles((f) => [...new Set([...f, saved.name])]);
          }}
          onOpenHook={(n, act) => setHookModal({ name: n, action: act })}
        />
      )}
      {hookModal && (
        <HookPreviewModal
          agentName={hookModal.name}
          action={hookModal.action}
          onClose={() => setHookModal(null)}
          onApplied={(r) => {
            refreshAgents();
            if (r.file)
              setModifiedFiles((f) => [...new Set([...f, home(r.file)])]);
          }}
        />
      )}
      {connModal && (
        <ConnectorModal
          item={connModal}
          onClose={() => setConnModal(null)}
          onSaved={refreshIntegrations}
        />
      )}
    </div>
  );
}
