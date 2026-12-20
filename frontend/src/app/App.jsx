import { Suspense, lazy, useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { flushSync } from 'react-dom'
import { Isotype } from '@/shared/components/Brand'
import { LiveProvider, ToastProvider, useData, useLive } from '@/core/live'
import { SettingsProvider, useSettings } from '@/core/settings'
import { EditionProvider } from '@/core/edition'
import { ConfirmProvider } from '@/shared/components/Confirm'
import { projectColor, tint } from '@/shared/utils/util'
import { useT } from '@/core/i18n'
import { runThemeWave, usePresence } from '@/shared/utils/motion'
import { AgentLogo, CountUp, GlassTip, ProjectIcon, initialsOf } from '@/shared/components/Shared'
import { Btn } from '@/shared/components/Form'
import Icon from '@/shared/components/Icons'
import Notifier from '@/shared/components/Notifier'
import NotificationCenter from '@/shared/components/NotificationCenter'
import { UpdateOverlay } from '@/features/settings/components/UpdateManager'
import { PairBanner } from '@/shared/components/PairBrowser'

// Carga diferida por vista para mantener el bundle principal ligero (< 500 KB).
const Dashboard = lazy(() => import('@/pages/DashboardPage'))
const Tasks = lazy(() => import('@/pages/TasksPage'))
const Agents = lazy(() => import('@/pages/AgentsPage'))
const Repo = lazy(() => import('@/pages/RepoPage'))
const Docs = lazy(() => import('@/pages/DocsPage'))
const Artifacts = lazy(() => import('@/pages/ArtifactsPage'))
const Skills = lazy(() => import('@/pages/SkillsPage'))
const Mcps = lazy(() => import('@/pages/McpsPage'))
const Network = lazy(() => import('@/pages/NetworkPage'))
const Actions = lazy(() => import('@/pages/ActionsPage'))
const Settings = lazy(() => import('@/pages/SettingsPage'))
const Onboarding = lazy(() => import('@/pages/OnboardingWizard'))
const Palette = lazy(() => import('@/shared/components/Palette'))

const VIEWS = {
  dashboard: { label: 'Dashboard', title: 'Dashboard', icon: 'dash', C: Dashboard, noCount: true },
  tasks: { label: 'Tablero de tareas', title: 'Tablero de tareas', icon: 'board', C: Tasks },
  agents: { label: 'Agentes', title: 'Agentes', icon: 'robot', C: Agents, fill: true },
  repo: { label: 'Repositorio', title: 'Repositorio', icon: 'git', C: Repo, noCount: true },
  docs: { label: 'Guías y reglas', title: 'Guías y reglas', icon: 'doc', C: Docs, fill: true },
  artifacts: { label: 'Artefactos', title: 'Artefactos', icon: 'archive', C: Artifacts, fill: true },
  skills: { label: 'Habilidades', title: 'Habilidades globales', icon: 'spark', C: Skills },
  mcp: { label: 'MCPs', title: 'MCPs', icon: 'plug', C: Mcps, fill: true },
  network: { label: 'Grafo de memoria', title: 'Grafo de memoria', icon: 'network', C: Network, fill: true },
  actions: { label: 'Acciones', title: 'Acciones', icon: 'bolt', C: Actions },
  settings: { label: 'Ajustes', title: 'Ajustes', icon: 'gear', C: Settings, bottom: true },
}

function usePersisted(key, initial) {
  const [v, setV] = useState(() => {
    try { const s = localStorage.getItem(key); return s !== null ? JSON.parse(s) : initial } catch { return initial }
  })
  useEffect(() => { try { localStorage.setItem(key, JSON.stringify(v)) } catch { /* sin storage */ } }, [key, v])
  return [v, setV]
}

function parseHash() {
  const [view, ...rest] = (typeof window !== 'undefined' ? window.location.hash : '').replace(/^#\/?/, '').split('/')
  return { view: VIEWS[view] ? view : 'dashboard', arg: decodeURIComponent(rest.join('/')) }
}

function LivePill({ live, offline, t }) {
  const active = live.connected && !live.paused && !offline
  const [phase, setPhase] = useState('')
  const prevActive = useRef(active)
  const timer = useRef(null)

  useEffect(() => {
    if (prevActive.current !== active) {
      const wasActive = prevActive.current
      prevActive.current = active
      clearTimeout(timer.current)
      if (wasActive && !active && !offline) {
        setPhase('powering-off')
        timer.current = setTimeout(() => setPhase(''), 700)
      } else if (!wasActive && active) {
        setPhase('powering-on')
        timer.current = setTimeout(() => setPhase(''), 480)
      } else {
        setPhase('')
      }
    }
    return undefined
  }, [active, offline])
  useEffect(() => () => clearTimeout(timer.current), [])

  const state = offline ? 'offline' : !live.connected ? 'connecting' : live.paused ? 'paused' : 'active'
  const label = offline
    ? t('Sin conexión')
    : !live.connected
      ? t('Conectando…')
      : live.paused
        ? t('Pausado')
        : `${t('En vivo')} · ${live.transport === 'sse' ? 'SSE' : live.pollS + 's'}`

  return (
    <button
      type="button"
      className={`live-pill is-${state} ${phase ? `is-${phase}` : ''}`.trim()}
      onClick={() => live.setPaused((p) => !p)}
      aria-pressed={live.paused}
      aria-label={t('Pausar o reanudar actualización en vivo')}
    >
      <span className="live-glow" aria-hidden="true" />
      <span className="live-led" aria-hidden="true">
        <span className="live-ring" />
        <span className="live-dot" />
      </span>
      <span className="live-label mono">{label}</span>
      <span className="live-bars" aria-hidden="true">
        <i /><i /><i />
      </span>
    </button>
  )
}

function ThemeToggle({ btnRef, theme, onToggle, t, L }) {
  const isLight = theme === 'light'
  const [prevTheme, setPrevTheme] = useState(theme)
  const [phase, setPhase] = useState('')

  if (prevTheme !== theme) {
    setPrevTheme(theme)
    setPhase(theme === 'light' ? 'sunrise' : 'sunset')
  }

  useEffect(() => {
    if (!phase) return undefined
    const timer = setTimeout(() => setPhase(''), 880)
    return () => clearTimeout(timer)
  }, [phase])

  return (
    <button
      ref={btnRef}
      type="button"
      className={`theme-btn ${isLight ? 'is-light' : 'is-dark'} ${phase ? `is-${phase}` : ''}`.trim()}
      onClick={onToggle}
      aria-pressed={isLight}
      aria-label={t('Cambiar entre modo oscuro y claro')}
      title={isLight ? L('Cambiar a tema oscuro', 'Switch to dark theme') : L('Cambiar a tema claro', 'Switch to light theme')}
    >
      <span className="theme-sky" aria-hidden="true" />
      <span className="theme-horizon" aria-hidden="true" />
      <span className="theme-stars" aria-hidden="true">
        <i /><i />
      </span>
      <span className="theme-stage" aria-hidden="true">
        <span className="theme-celestial theme-sun">
          <Icon name="sun" size={16} stroke={2} />
        </span>
        <span className="theme-celestial theme-moon">
          <Icon name="moon" size={15} stroke={2} />
        </span>
      </span>
    </button>
  )
}

function ViewFallback() {
  return (
    <div style={{ padding: 20, display: 'flex', flexDirection: 'column', gap: 12 }}>
      <div className="skel" style={{ height: 34, width: '36%' }} />
      <div className="skel" style={{ height: 140 }} />
      <div className="skel" style={{ height: 140 }} />
    </div>
  )
}

export default function App() {
  return (
    <SettingsProvider>
      <EditionProvider>
        <ToastProvider>
          <LiveProvider>
            <ConfirmProvider>
              <Shell />
            </ConfirmProvider>
          </LiveProvider>
        </ToastProvider>
      </EditionProvider>
    </SettingsProvider>
  )
}

export function Shell() {
  const [route, setRoute] = useState(parseHash)
  const [theme, setTheme] = usePersisted('theme', typeof window !== 'undefined' && window.matchMedia?.('(prefers-color-scheme: light)').matches ? 'light' : 'dark')
  const [project, setProject] = usePersisted('project', 'all')
  useEffect(() => {
    const url = new URL(window.location.href)
    const p = url.searchParams.get('project')
    if (p) {
      setProject(p)
      url.searchParams.delete('project')
      window.history.replaceState(null, '', url.pathname + url.search + url.hash)
    }
  }, [setProject])
  const [projMenu, setProjMenu] = useState(false)
  const [projHover, setProjHover] = useState(null)
  const projBoxRef = useRef(null)
  const projFlyRef = useRef(null)  // S2S-131: menú flotante con la barra contraída (fuera de <aside>, que lo recortaría)
  const projItemRefs = useRef({})
  const [projHl, setProjHl] = useState(null)
  const projPresence = usePresence(projMenu, 140)
  useEffect(() => {
    if (!projMenu) { setProjHover(null); return undefined }
    const inside = (r, t) => r.current && r.current.contains(t)
    const onDown = (e) => { if (!inside(projBoxRef, e.target) && !inside(projFlyRef, e.target)) setProjMenu(false) }
    window.addEventListener('mousedown', onDown)
    return () => window.removeEventListener('mousedown', onDown)
  }, [projMenu])
  useEffect(() => {
    if (!projPresence.mounted) return
    const key = projHover ?? project
    const el = projItemRefs.current[key]
    if (el) setProjHl({ y: el.offsetTop, h: el.offsetHeight })
  }, [projPresence.mounted, projHover, project])
  const [pal, setPal] = useState(false)
  const [crumb, setCrumb] = useState('')
  const [obOpen, setObOpen] = useState(false)
  const [welcomeInfo, setWelcomeInfo] = useState(null)
  // Barra lateral contraída (solo iconos); se recuerda en este navegador.
  const [collapsed, setCollapsed] = useState(() => { try { return localStorage.getItem('orchSidebar') === 'collapsed' } catch { return false } })
  useEffect(() => { try { localStorage.setItem('orchSidebar', collapsed ? 'collapsed' : 'open') } catch { /* sin storage */ } }, [collapsed])
  const live = useLive()
  const { settings, loaded, update: updateSettings } = useSettings()
  const { t, L } = useT()
  // Idioma del documento: lectores de pantalla, corrector y formatos del navegador.
  useEffect(() => { document.documentElement.lang = settings.language === 'en' ? 'en' : 'es' }, [settings.language])
  const offline = !!live.offline
  const [reconnected, setReconnected] = useState(false)
  const wasOfflineRef = useRef(false)
  const lastOfflineRef = useRef(null)
  if (live.offline) lastOfflineRef.current = live.offline
  useEffect(() => {
    let t
    if (offline) {
      wasOfflineRef.current = true
      setReconnected(false)
    } else if (wasOfflineRef.current) {
      wasOfflineRef.current = false
      setReconnected(true)
      t = setTimeout(() => setReconnected(false), 1800)
    }
    return () => clearTimeout(t)
  }, [offline])
  const connBanner = usePresence(offline || reconnected, 220)

  useEffect(() => {
    const on = () => setRoute(parseHash())
    window.addEventListener('hashchange', on)
    return () => window.removeEventListener('hashchange', on)
  }, [])
  useEffect(() => { document.documentElement.classList.toggle('light', theme === 'light') }, [theme])
  useEffect(() => {
    const onKey = (e) => {
      const k = (e.key || '').toLowerCase()
      if ((e.metaKey || e.ctrlKey) && k === 'k') { e.preventDefault(); setPal((p) => !p) }
      if ((e.metaKey || e.ctrlKey) && !e.shiftKey && !e.altKey && k === 'b') { e.preventDefault(); setCollapsed((c) => !c); setProjMenu(false) }
      if (k === 'escape') { setPal(false); setProjMenu(false) }
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [])

  const go = useCallback((view, arg, proj) => {
    if (proj) setProject(proj)
    window.location.hash = `#/${view}${arg ? '/' + encodeURIComponent(arg) : ''}`
  }, [setProject])

  const { data: rawProjects } = useData('/api/projects', ['project', 'task'])
  const { data: docs } = useData('/api/docs', ['doc'])
  const { data: artifacts } = useData('/api/artifacts', ['artifact'])
  const { data: agentsData } = useData('/api/agents', ['agent', 'message', 'settings'])
  const { data: skills } = useData('/api/skills', [])
  const { data: mcps } = useData('/api/mcps', ['mcp'])
  const { data: customActionsData } = useData('/api/custom-actions', ['action'])

  const allProjects = useMemo(() => (rawProjects ?? []).map((p, i) => {
    const color = projectColor(p, i)
    return { ...p, color, tint: tint(color, 0.14), short: p.name.replace(/_/g, ' ') }
  }), [rawProjects])
  const hiddenKey = (settings.hidden_projects ?? []).join('|')
  const projects = useMemo(() => allProjects.filter((p) => !hiddenKey.split('|').includes(p.id)), [allProjects, hiddenKey])
  const byId = useMemo(() => Object.fromEntries(projects.map((p) => [p.id, p])), [projects])
  useEffect(() => { if (project !== 'all' && rawProjects && !byId[project]) setProject('all') }, [byId, project, rawProjects, setProject])

  // Evita que el pellizco de trackpad (pinch-to-zoom) escale la página completa fuera de áreas con zoom propio
  useEffect(() => {
    const onWheel = (e) => { if (e.ctrlKey || e.metaKey) e.preventDefault() }
    const onGesture = (e) => e.preventDefault()
    window.addEventListener('wheel', onWheel, { passive: false })
    window.addEventListener('gesturestart', onGesture, { passive: false })
    window.addEventListener('gesturechange', onGesture, { passive: false })
    return () => {
      window.removeEventListener('wheel', onWheel)
      window.removeEventListener('gesturestart', onGesture)
      window.removeEventListener('gesturechange', onGesture)
    }
  }, [])
  const showOb = obOpen || (loaded && settings.onboarded === false)
  const cur = project !== 'all' && byId[project] ? byId[project] : { name: t('Todos los proyectos'), color: '#8B93A1' }
  const active = (p) => Object.entries(p.task_counts ?? {}).reduce((n, [k, v]) => n + (k === 'done' ? 0 : v), 0)
  const activeAll = projects.reduce((n, p) => n + active(p), 0)

  const configuredAgents = useMemo(() => (agentsData?.agents ?? []).filter((a) => a.configured !== false), [agentsData])
  const onlineAgents = configuredAgents.filter((a) => a.presence === 'online').length
  const counts = {
    tasks: project === 'all' ? activeAll : active(byId[project] ?? {}),
    agents: agentsData ? configuredAgents.length : '–',
    docs: docs?.length ?? '–',
    artifacts: artifacts ? artifacts.filter((a) => a.project_id === 'general' || (byId[a.project_id] && (project === 'all' || a.project_id === project))).length : '–',
    skills: skills?.length ?? '–',
    mcp: mcps?.servers?.length ?? '–',
    actions: 5 + (customActionsData?.actions?.length ?? 0),
  }
  const view = VIEWS[route.view]
  const View = view.C
  const themeBtnRef = useRef(null)
  const changeTheme = useCallback((nextOrFn, origin) => {
    const next = typeof nextOrFn === 'function' ? nextOrFn(theme) : nextOrFn
    if (next === theme) return
    let src = origin
    if (!src && themeBtnRef.current) {
      const r = themeBtnRef.current.getBoundingClientRect()
      src = { x: r.left + r.width / 2, y: r.top + r.height / 2 }
    }
    runThemeWave(() => {
      flushSync(() => setTheme(next))
      document.documentElement.classList.toggle('light', next === 'light')
    }, src)
  }, [theme, setTheme])
  const ctx = { project, setProject, projects, allProjects, byId, configuredAgents, go, arg: route.arg, setCrumb, openOnboarding: () => setObOpen(true), theme, setTheme: changeTheme }
  const offMin = offline ? Math.max(1, Math.round((Date.now() - live.offline.since) / 60000)) : 0
  const backendHost = (settings.backend_url || 'http://127.0.0.1:8000').replace(/^https?:\/\//, '')

  // Lista de proyectos del selector: dentro de la barra (expandida) o en el menú flotante (contraída, S2S-131)
  const projList = (
    <>
      {projHl && <span className="menu-hl glass-pill" aria-hidden="true" style={{ height: projHl.h, transform: `translate3d(0, ${projHl.y}px, 0)` }} />}
      {[{ id: 'all', name: t('Todos los proyectos'), color: '#8B93A1', n: activeAll }].concat(projects.map((p) => ({ ...p, n: active(p) }))).map((o) => (
        <button
          ref={(el) => { if (el) projItemRefs.current[o.id] = el; else delete projItemRefs.current[o.id] }}
          key={o.id}
          className={project === o.id ? 'nav on' : ''}
          onMouseEnter={() => setProjHover(o.id)}
          onClick={() => { setProject(o.id); setProjMenu(false) }}
          style={{ width: '100%', display: 'flex', alignItems: 'center', gap: 10, padding: '8px 10px', borderRadius: 6, textAlign: 'left' }}
        >
          {o.id === 'all' ? <Isotype size={18} /> : <ProjectIcon project={o} size={18} />}
          <span style={{ flex: 1 }}>{o.name}</span>
          <span className="mono" style={{ fontSize: 11, color: 'var(--muted)' }}>{o.n} {L('activas', 'active')}</span>
        </button>
      ))}
    </>
  )

  return (
    <div className={`orch orch-shell ${theme === 'light' ? 'light' : ''} ${settings.density === 'compact' ? 'compact' : ''}`} style={{ display: 'flex', flexWrap: 'wrap', alignItems: 'stretch', position: 'relative' }}>
      {/* ===== Sidebar ===== */}
      <aside className={`side ${collapsed ? 'collapsed' : ''}`} style={{ flex: collapsed ? '0 0 60px' : '1 1 240px', maxWidth: collapsed ? 60 : 240, minWidth: collapsed ? 60 : 240, display: 'flex', flexDirection: 'column', overflowY: 'auto', zIndex: 20 }}>
        <div ref={projBoxRef} style={{ padding: 12, borderBottom: '1px solid var(--line)', position: 'relative' }}>
          <button className="hv" onClick={() => setProjMenu((m) => !m)} aria-label={t('Seleccionar proyecto')} title={collapsed ? (project === 'all' ? t('Todos los proyectos') : cur.name) : undefined} aria-expanded={projMenu} style={{ width: '100%', display: 'flex', alignItems: 'center', gap: 10, padding: '8px 10px', borderRadius: 8, border: '1px solid var(--line)', background: 'var(--elev)' }}>
            {project === 'all' ? <Isotype size={26} /> : <ProjectIcon project={cur} size={26} />}
            <span className="side-label" style={{ display: 'flex', flexDirection: 'column', alignItems: 'flex-start', minWidth: 0, flex: 1 }}>
              <span style={{ fontSize: 10.5, color: 'var(--muted)', letterSpacing: '.04em', textTransform: 'uppercase' }}>{t('Proyecto')}</span>
              <span className="trunc" style={{ fontWeight: 600, fontSize: 13, maxWidth: '100%' }}>{project === 'all' ? t('Todos los proyectos') : cur.name}</span>
            </span>
            <span className="side-label" style={{ display: 'inline-flex', transition: 'transform var(--dur) var(--ease-out)', transform: projMenu ? 'rotate(180deg)' : 'none' }}><Icon name="chevron" size={14} stroke={2} style={{ color: 'var(--muted)' }} /></span>
          </button>
          {projPresence.mounted && !collapsed && (
            <div className={`menu-pop glass menu-list ${projHl ? 'has-hl' : ''}`} data-state={projPresence.state} onMouseLeave={() => setProjHover(null)} style={{ position: 'absolute', left: 12, right: 12, top: 62, borderRadius: 10, padding: 6, zIndex: 40 }}>
              {projList}
            </div>
          )}
        </div>

        <nav style={{ padding: '10px 8px', display: 'flex', flexDirection: 'column', gap: 2 }} aria-label={t('Secciones')}>
          {Object.entries(VIEWS).filter(([, v]) => !v.bottom).map(([id, v]) => {
            const tip = `${t(v.label)}${!v.noCount && counts[id] != null ? ` · ${counts[id]}` : ''}`
            return (
              <GlassTip key={id} text={tip} placement="right" disabled={!collapsed}>
                <button className={`nav hv ${route.view === id ? 'on' : ''}`} onClick={() => go(id)} aria-current={route.view === id ? 'page' : undefined} aria-label={collapsed ? tip : undefined} title={collapsed ? tip : undefined} style={{ display: 'flex', alignItems: 'center', gap: 10, padding: '7px 10px', borderRadius: 6, color: 'var(--muted)', textAlign: 'left' }}>
                  {collapsed && <Liquid />}
                  <Icon name={v.icon} />
                  <span className="side-label" style={{ flex: 1 }}>{t(v.label)}</span>
                  {collapsed ? null : id === 'network'
                    ? <span className="mono" style={{ fontSize: 10, padding: '1px 5px', borderRadius: 4, background: 'var(--elev)', color: 'var(--acc)' }}>NEW</span>
                    : !v.noCount && <span className="mono tnum" style={{ fontSize: 11 }}><CountUp value={counts[id]} duration={260} /></span>}
                </button>
              </GlassTip>
            )
          })}
        </nav>

        <div style={{ padding: '4px 8px' }}>
          <div className="side-label" style={{ fontSize: 10.5, color: 'var(--muted)', letterSpacing: '.06em', textTransform: 'uppercase', padding: '6px 10px' }}>{t('Atajos')}</div>
          <GlassTip text={L('Paleta de comandos · ⌘K', 'Command palette · ⌘K')} placement="right" disabled={!collapsed}>
            <button className="hv side-btn" onClick={() => setPal(true)} aria-label={collapsed ? L('Paleta de comandos · ⌘K', 'Command palette · ⌘K') : undefined} title={collapsed ? L('Paleta de comandos · ⌘K', 'Command palette · ⌘K') : undefined} style={{ width: '100%', display: 'flex', alignItems: 'center', gap: 10, padding: '7px 10px', borderRadius: 6, color: 'var(--muted)', textAlign: 'left' }}>
              <Icon name="search" />
              <span className="side-label" style={{ flex: 1 }}>{L('Paleta de comandos', 'Command palette')}</span>
              <span className="mono side-label" style={{ fontSize: 10.5, padding: '1px 6px', borderRadius: 4, border: '1px solid var(--line)' }}>⌘K</span>
            </button>
          </GlassTip>
        </div>

        <div style={{ marginTop: 'auto', padding: '4px 8px 8px', display: 'flex', flexDirection: 'column', gap: 2 }}>
          {/* Solo a 820 px o menos, donde el tirador del borde está oculto (styles.css): sigue habiendo un control visible. */}
          <GlassTip text={collapsed ? L('Expandir menú (⌘B / Ctrl+B)', 'Expand menu (⌘B / Ctrl+B)') : L('Contraer menú (⌘B / Ctrl+B)', 'Collapse menu (⌘B / Ctrl+B)')} placement="right" disabled={!collapsed}>
            <button type="button" className="hv side-btn side-collapse-foot" onClick={() => { setCollapsed((c) => !c); setProjMenu(false) }} aria-expanded={!collapsed}
              title={collapsed ? L('Expandir menú (⌘B / Ctrl+B)', 'Expand menu (⌘B / Ctrl+B)') : L('Contraer menú (⌘B / Ctrl+B)', 'Collapse menu (⌘B / Ctrl+B)')}
              style={{ width: '100%', alignItems: 'center', gap: 10, padding: '7px 10px', borderRadius: 6, color: 'var(--muted)', textAlign: 'left' }}>
              <Icon name="sidebar" style={{ transform: collapsed ? 'scaleX(-1)' : undefined }} /><span className="side-label" style={{ flex: 1 }}>{collapsed ? L('Expandir menú', 'Expand menu') : L('Contraer menú', 'Collapse menu')}</span>
            </button>
          </GlassTip>
          <GlassTip text={t('Ajustes')} placement="right" disabled={!collapsed}>
            <button className={`nav hv ${route.view === 'settings' ? 'on' : ''}`} onClick={() => go('settings')} aria-current={route.view === 'settings' ? 'page' : undefined} aria-label={collapsed ? t('Ajustes') : undefined} title={collapsed ? t('Ajustes') : undefined} style={{ width: '100%', display: 'flex', alignItems: 'center', gap: 10, padding: '7px 10px', borderRadius: 6, color: 'var(--muted)', textAlign: 'left' }}>
              {collapsed && <Liquid />}<Icon name="gear" /><span className="side-label" style={{ flex: 1 }}>{t('Ajustes')}</span>
            </button>
          </GlassTip>
        </div>
        <button type="button" className="hv side-foot" onClick={() => go('agents')} title={collapsed ? (offline ? t('Sin conexión') : configuredAgents.length ? L(`${onlineAgents} de ${configuredAgents.length} en línea`, `${onlineAgents} of ${configuredAgents.length} online`) : t('Sin agentes')) : undefined} style={{ padding: 12, borderTop: '1px solid var(--line)', display: 'flex', flexDirection: 'column', gap: 6, textAlign: 'left' }}>
          <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
            <span className="side-label" style={{ display: 'inline-flex', alignItems: 'center' }}>
              {configuredAgents.slice(0, 4).map((a, idx) => (
                <span key={a.name} className="mono" style={{ width: 20, height: 20, borderRadius: '50%', overflow: 'hidden', display: 'grid', placeItems: 'center', fontSize: 9, fontWeight: 700, background: tint(a.color || '#8B93A1', 0.22), color: a.color || '#8B93A1', border: '1.5px solid var(--card)', marginLeft: idx ? -6 : 0 }}>
                  <AgentLogo name={a.name} size={17} radius="50%" fallback={initialsOf(a.name)} />
                </span>
              ))}
              {!configuredAgents.length && <span className={live.connected && !live.paused ? 'pulse' : ''} style={{ width: 7, height: 7, borderRadius: '50%', background: live.connected ? (live.paused ? '#8B93A1' : '#2FB67C') : '#F05252' }} />}
            </span>
            <span className="trunc side-label" style={{ fontSize: 11.5, fontWeight: 500, flex: 1 }}>
              {offline ? t('Sin conexión') : configuredAgents.length ? L(`${onlineAgents} de ${configuredAgents.length} en línea`, `${onlineAgents} of ${configuredAgents.length} online`) : t('Sin agentes')}
            </span>
            <span className={live.connected && !live.paused && !offline ? 'pulse' : ''} style={{ width: 6, height: 6, borderRadius: '50%', background: offline ? '#F05252' : live.paused ? '#8B93A1' : '#2FB67C', flex: 'none' }} />
          </div>
          <div className="mono trunc side-label" style={{ fontSize: 11, color: 'var(--muted)' }} title={live.lastEvent}>{live.lastEvent}</div>
        </button>
      </aside>

      {/* S2S-131: con la barra contraída, el selector de proyecto abre este menú flotante a su derecha en vez de expandirla. */}
      {projPresence.mounted && collapsed && (
        <div ref={projFlyRef} role="menu" aria-label={t('Seleccionar proyecto')} className={`menu-pop glass menu-list side-proj-fly ${projHl ? 'has-hl' : ''}`} data-state={projPresence.state} onMouseLeave={() => setProjHover(null)}>
          <div className="side-proj-fly-title">{t('Proyecto')}</div>
          {projList}
        </div>
      )}

      {/* Tirador en el borde de la barra: se desplaza con el sidebar y cambia de icono según el estado. */}
      <GlassTip text={collapsed ? L('Expandir menú (⌘B / Ctrl+B)', 'Expand menu (⌘B / Ctrl+B)') : L('Contraer menú (⌘B / Ctrl+B)', 'Collapse menu (⌘B / Ctrl+B)')} placement="right">
        <button type="button" className={`side-handle${collapsed ? ' is-collapsed' : ''}`} onClick={() => { setCollapsed((c) => !c); setProjMenu(false) }} aria-expanded={!collapsed}
          aria-label={collapsed ? L('Expandir menú', 'Expand menu') : L('Contraer menú', 'Collapse menu')}
          title={collapsed ? L('Expandir menú (⌘B / Ctrl+B)', 'Expand menu (⌘B / Ctrl+B)') : L('Contraer menú (⌘B / Ctrl+B)', 'Collapse menu (⌘B / Ctrl+B)')}>
          <Icon name="sidebar" size={14} style={{ transform: collapsed ? 'scaleX(-1)' : undefined, transition: 'transform .15s ease' }} />
        </button>
      </GlassTip>

      {/* ===== Main ===== */}
      <main className="main-glass" style={{ flex: '999 1 560px', minWidth: 0, position: 'relative', zIndex: 1, display: 'flex', flexDirection: 'column', overflow: 'hidden' }}>
        <header className="topbar-glass" style={{ minHeight: 56, display: 'flex', alignItems: 'center', gap: 12, padding: '8px 20px', flexWrap: 'wrap', zIndex: 15, flex: 'none' }}>
          <div style={{ display: 'flex', alignItems: 'baseline', gap: 10, minWidth: 0, flex: 1 }}>
            <h1 style={{ margin: 0, fontSize: 15, fontWeight: 600, letterSpacing: '-.01em', whiteSpace: 'nowrap' }}>{t(view.title)}</h1>
          </div>
          <button className="hv" onClick={() => setPal(true)} style={{ display: 'flex', alignItems: 'center', gap: 8, padding: '6px 10px', borderRadius: 7, border: '1px solid var(--line)', background: 'var(--card)', color: 'var(--muted)', minWidth: 220 }}>
            <Icon name="search" size={14} stroke={2} />
            <span style={{ flex: 1, textAlign: 'left' }}>{t('Buscar o saltar a…')}</span>
            <span className="mono" style={{ fontSize: 10.5, padding: '1px 6px', borderRadius: 4, border: '1px solid var(--line)' }}>⌘K</span>
          </button>
          <LivePill live={live} offline={offline} t={t} />
          <NotificationCenter go={go} />
          <div className="lang-sw" role="radiogroup" aria-label={t('Idioma')} title={L('Idioma de la interfaz', 'Interface language')}>
            <span
              className="lang-thumb"
              aria-hidden="true"
              style={{ transform: `translate3d(${settings.language === 'en' ? '100%' : '0'}, 0, 0)` }}
            />
            {[['es', 'ES', 'Español'], ['en', 'EN', 'English']].map(([code, label, name]) => {
              const on = (settings.language === 'en' ? 'en' : 'es') === code
              return (
                <button key={code} type="button" role="radio" aria-checked={on} aria-label={name} className={`mono lang-opt ${on ? 'on' : ''}`}
                  onClick={() => { if (!on) updateSettings({ language: code }).catch(() => {}) }}>{label}</button>
              )
            })}
          </div>
          <ThemeToggle
            btnRef={themeBtnRef}
            theme={theme}
            onToggle={(e) => changeTheme(theme === 'light' ? 'dark' : 'light', e)}
            t={t}
            L={L}
          />
        </header>
        {connBanner.mounted && (
          <div className="banner-wrap" data-state={connBanner.state}>
            <div className="banner-inner">
              {reconnected && !offline ? (
                <div role="status" style={{ display: 'flex', alignItems: 'center', gap: 12, padding: '10px 20px', background: 'rgba(47,182,124,.1)', borderBottom: '1px solid rgba(47,182,124,.4)', color: 'var(--ok)' }}>
                  <span style={{ width: 26, height: 26, borderRadius: 7, display: 'grid', placeItems: 'center', background: 'rgba(47,182,124,.18)', flex: 'none' }}><Icon name="check" size={14} stroke={2.4} /></span>
                  <span style={{ fontWeight: 600 }}>{L('Conexión recuperada', 'Connection restored')}</span>
                  <span className="mono" style={{ fontSize: 11.5, color: 'var(--muted)' }}>{live.transport === 'sse' ? 'SSE' : `${live.pollS}s`}</span>
                </div>
              ) : (
                <div role="alert" style={{ display: 'flex', alignItems: 'center', gap: 12, padding: '10px 20px', background: 'rgba(240,82,82,.08)', borderBottom: '1px solid rgba(240,82,82,.35)', flexWrap: 'wrap' }}>
                  <span style={{ width: 28, height: 28, borderRadius: 7, display: 'grid', placeItems: 'center', background: 'rgba(240,82,82,.16)', color: '#F05252', flex: 'none' }}><Icon name="wifiOff" size={15} stroke={2} /></span>
                  <div style={{ display: 'flex', flexDirection: 'column', gap: 2, flex: 1, minWidth: 260 }}>
                    <span style={{ fontWeight: 600 }}>{t('Sin conexión con Spec2Ship')}</span>
                    <span style={{ fontSize: 12, color: 'var(--muted)' }}>
                      {L(
                        `Estás viendo el último estado conocido (hace ${offMin} min). Las ediciones y ejecuciones quedan bloqueadas hasta reconectar. Arráncalo con `,
                        `Showing the last known state (${offMin}m ago). Edits and runs are locked until reconnected. Start it with `
                      )}
                      <span className="mono">~/.ai-orchestrator/start.sh</span>.
                    </span>
                  </div>
                  <span className="mono" style={{ fontSize: 11, color: 'var(--muted)', padding: '3px 8px', borderRadius: 5, border: '1px solid var(--line)', background: 'var(--card)' }}>{backendHost} · ECONNREFUSED</span>
                  {lastOfflineRef.current && (
                    <span className="mono" style={{ fontSize: 11, color: 'var(--muted)' }}>
                      {live.reconnecting
                        ? L(`intento ${lastOfflineRef.current.attempt + 1}…`, `attempt ${lastOfflineRef.current.attempt + 1}…`)
                        : L(`intento ${lastOfflineRef.current.attempt} · reintento en ${lastOfflineRef.current.retryIn}s`, `attempt ${lastOfflineRef.current.attempt} · retry in ${lastOfflineRef.current.retryIn}s`)}
                    </span>
                  )}
                  <Btn type="button" onClick={live.retryNow} loading={live.reconnecting} style={{ padding: '6px 12px', background: '#F05252', color: '#0B0D11', border: 0, fontWeight: 500, fontSize: 12.5 }}>
                    {t('Reintentar ahora')}
                  </Btn>
                </div>
              )}
            </div>
          </div>
        )}
        <PairBanner />
        <div className={`content-scroll ${view.fill ? 'fill' : ''} ${offline && route.view !== 'settings' ? 'stale' : ''}`} aria-busy={offline || undefined}>
          <Suspense fallback={<ViewFallback />}>
            <div key={route.view} className={`view-enter ${view.fill ? 'fill-view' : ''}`} style={view.fill ? { display: 'flex', flexDirection: 'column', minHeight: 0 } : undefined}>
              <View {...ctx} />
            </div>
          </Suspense>
        </div>
      </main>

      <Notifier go={go} />
      <UpdateOverlay />
      <Suspense fallback={null}>
        {pal && <Palette onClose={() => setPal(false)} go={go} byId={byId} />}
        {showOb && (
          <Onboarding
            onClose={() => setObOpen(false)}
            projects={allProjects}
            go={go}
            theme={theme}
            onThemeChange={changeTheme}
            onApplied={(summary) => setWelcomeInfo(summary)}
          />
        )}
      </Suspense>
      {welcomeInfo && (
        <div
          className="modal-backdrop"
          data-state="open"
          style={{ position: 'fixed', inset: 0, zIndex: 72, display: 'grid', placeItems: 'center', padding: 20, background: 'rgba(5,6,9,.58)' }}
          onClick={() => setWelcomeInfo(null)}
        >
          <div
            className="modal-panel glass-strong"
            data-state="open"
            role="dialog"
            aria-modal="true"
            aria-label={L('Bienvenido a Spec2Ship', 'Welcome to Spec2Ship')}
            onClick={(e) => e.stopPropagation()}
            style={{ width: '100%', maxWidth: 460, borderRadius: 16, padding: '26px 26px 22px', display: 'flex', flexDirection: 'column', alignItems: 'center', gap: 14, textAlign: 'center' }}
          >
            <Isotype size={40} />
            <div>
              <h2 style={{ margin: 0, fontSize: 20, fontWeight: 600, letterSpacing: '-.015em' }}>
                {L('¡Te damos la bienvenida a Spec2Ship!', 'Welcome to Spec2Ship!')}
              </h2>
              <p style={{ margin: '8px 0 0', fontSize: 13, color: 'var(--muted)', lineHeight: 1.55 }}>
                {L(
                  `Tu espacio de trabajo está listo (${welcomeInfo.projectsCount} proyecto${welcomeInfo.projectsCount === 1 ? '' : 's'}, ${welcomeInfo.agentsCount} agente${welcomeInfo.agentsCount === 1 ? '' : 's'}). Los mapas de código, reglas e instrucciones de agentes ya quedaron configurados automáticamente.`,
                  `Your workspace is ready (${welcomeInfo.projectsCount} project${welcomeInfo.projectsCount === 1 ? '' : 's'}, ${welcomeInfo.agentsCount} agent${welcomeInfo.agentsCount === 1 ? '' : 's'}). Code maps, rules, and agent instructions are now automatically configured.`
                )}
              </p>
            </div>
            <button
              type="button"
              className="btnp"
              autoFocus
              onClick={() => setWelcomeInfo(null)}
              style={{ marginTop: 4, padding: '9px 24px', borderRadius: 8, background: 'var(--acc)', color: 'var(--accfg)', fontWeight: 600 }}
            >
              {L('Aceptar', 'Accept')}
            </button>
          </div>
        </div>
      )}
    </div>
  )
}

/* Indicador líquido de la barra contraída: al cambiar de pantalla, el botón que deja de estar activo se vacía y el
   nuevo se llena (styles.css › «Indicador líquido»). Solo decorativo. */
function Liquid() {
  return (
    <span className="liquid" aria-hidden="true">
      <span className="liquid-wave" />
      <span className="liquid-wave liquid-wave-2" />
      <span className="liquid-bubble" />
      <span className="liquid-bubble liquid-bubble-2" />
    </span>
  )
}
