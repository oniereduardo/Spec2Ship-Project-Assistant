import { useEffect, useRef, useState } from 'react'
import { baseUrl } from '@/core/api'
import { jsonToks, tint } from '@/shared/utils/util'
import { useT } from '@/core/i18n'
import { useCountUp, useFlashSuccess, useReducedMotion, useShake } from '@/shared/utils/motion'
import { Isotype } from '@/shared/components/Brand'
import Icon from '@/shared/components/Icons'

// ── Primitivas compartidas (ComponentsNew.dc.html) ──────────────────────────

export const AGENT_COLORS = [
  '#D97757', // Terracota
  '#4C8DFF', // Azul
  '#2FB67C', // Esmeralda
  '#7C7CF0', // Índigo
  '#D29922', // Ámbar
  '#4CB8C4', // Cian
  '#E06C9F', // Rosa
  '#8B93A1', // Pizarra
]

export const AGENT_PRESETS = [
  { id: 'claude', name: 'Claude Code', role: 'Arquitectura, planificación y revisión', roles: ['architect', 'developer', 'reviewer'], roleEn: 'Architecture, planning and review', color: '#D97757', autoDelivery: 'claude-hook', file: '~/.claude/settings.json' },
  { id: 'antigravity', name: 'Antigravity', role: 'UI/UX, análisis y pruebas visuales', roles: ['designer', 'tester'], roleEn: 'UI/UX, analysis and visual testing', color: '#4C8DFF', autoDelivery: 'antigravity-hook', file: '~/.gemini/config/hooks.json' },
  { id: 'opencode', name: 'OpenCode', role: 'Implementación y tests automatizados', roles: ['developer', 'devops'], roleEn: 'Implementation and automated tests', color: '#2FB67C', autoDelivery: 'opencode-plugin', file: '~/.config/opencode/plugins/orch-inbox.js' },
  { id: 'cursor', name: 'Cursor', role: 'Edición asistida e iteración rápida', roles: ['developer', 'reviewer'], roleEn: 'Assisted editing and fast iteration', color: '#7C7CF0', autoDelivery: 'cursor-hook', file: '~/.cursor/hooks.json' },
  { id: 'codex', name: 'Codex CLI', role: 'Implementación y refactorización', roles: ['developer', 'tester'], roleEn: 'Implementation and refactoring', color: '#10A37F', autoDelivery: 'codex-hook', file: '~/.codex/hooks/orch-inbox.sh' },
  { id: 'gemini', name: 'Gemini CLI', role: 'Investigación y análisis de código', roles: ['researcher', 'docs'], roleEn: 'Research and code analysis', color: '#4285F4', autoDelivery: 'gemini-hook', file: '~/.gemini/settings.json' },
  { id: 'windsurf', name: 'Windsurf', role: 'Desarrollo guiado y refactor', roles: ['developer', 'reviewer'], roleEn: 'Guided development and refactoring', color: '#09B6A2', autoDelivery: 'windsurf-hook', file: '~/.codeium/windsurf/hooks.json' },
  { id: 'copilot', name: 'GitHub Copilot', role: 'Asistencia en código y revisiones', roles: ['developer', 'reviewer'], roleEn: 'Code assistance and reviews', color: '#8B93A1', autoDelivery: 'copilot-hook', file: '~/.copilot/hooks/orch-inbox.json' },
  { id: 'kilo', name: 'Kilo CLI', role: 'Implementación autónoma y refactorización', roles: ['developer'], roleEn: 'Autonomous implementation and refactoring', color: '#F59E0B', autoDelivery: 'kilo-cli', file: null },
  { id: 'freebuff', name: 'Freebuff CLI', role: 'Autoejecución multi-agente CLI', roles: ['developer'], roleEn: 'Multi-agent CLI auto-execution', color: '#8B5CF6', autoDelivery: 'freebuff-cli', file: null },
  { id: 'aider', name: 'Aider', role: 'Edición asistida en terminal y commits', roles: ['developer'], roleEn: 'Terminal-assisted editing and commits', color: '#14B8A6', autoDelivery: 'aider-cli', file: null },
]

export const AUTO_DELIVERY_TYPES = new Set([
  'claude-hook', 'antigravity-hook', 'opencode-plugin',
  'codex-hook', 'gemini-hook', 'cursor-hook', 'windsurf-hook', 'copilot-hook',
])

export const DELIVERY_FILE_LABEL = {
  'claude-hook': '~/.claude/settings.json',
  'antigravity-hook': '~/.gemini/config/hooks.json',
  'opencode-plugin': '~/.config/opencode/plugins/orch-inbox.js',
  'codex-hook': '~/.codex/hooks/orch-inbox.sh',
  'gemini-hook': '~/.gemini/settings.json',
  'cursor-hook': '~/.cursor/hooks.json',
  'windsurf-hook': '~/.codeium/windsurf/hooks.json',
  'copilot-hook': '~/.copilot/hooks/orch-inbox.json',
}

/** Archivo global de instrucciones de cada tipo de agente (bloque «Indicaciones de Spec2Ship»). */
export const INSTRUCTIONS_FILE_LABEL = {
  'claude-hook': '~/.claude/CLAUDE.md',
  'antigravity-hook': '~/.gemini/GEMINI.md',
  'opencode-plugin': '~/.config/opencode/AGENTS.md',
  'codex-hook': '~/.codex/AGENTS.md',
  'gemini-hook': '~/.gemini/GEMINI.md',
  'cursor-hook': '~/.cursor/rules/spec2ship.mdc',
  'windsurf-hook': '~/.codeium/windsurf/memories/global_rules.md',
  'copilot-hook': '~/.copilot/copilot-instructions.md',
  'kilo-cli': '~/.config/kilo/AGENTS.md',
  'freebuff-cli': '~/.freebuff/AGENTS.md',
  'aider-cli': '~/.aider/CONVENTIONS.md',
  'amp-cli': '~/.config/amp/AGENTS.md',
  'goose-cli': '~/.config/goose/AGENTS.md',
  'kiro-cli': '~/.kiro/steering/spec2ship.md',
  'cline-ext': '~/Documents/Cline/Rules/spec2ship.md',
  'roo-code': '~/.roo/rules/spec2ship.md',
  'continue-ext': '~/.continue/rules/spec2ship.md',
}

export function deliveryMeta(delivery, installed, lang = 'es') {
  const en = lang === 'en'
  if (AUTO_DELIVERY_TYPES.has(delivery)) {
    return installed === false
      ? { label: en ? 'Automatic · not installed' : 'Automático · sin instalar', short: en ? 'Automatic' : 'Automático', color: '#D29922', bg: 'rgba(210,153,34,.14)', isAuto: true }
      : { label: en ? 'Automatic' : 'Automático', short: en ? 'Automatic' : 'Automático', color: '#2FB67C', bg: 'rgba(47,182,124,.14)', isAuto: true }
  }
  if (delivery && delivery !== 'manual' && delivery !== 'none') {
    return installed === true
      ? { label: en ? 'Automatic' : 'Automático', short: en ? 'Automatic' : 'Automático', color: '#2FB67C', bg: 'rgba(47,182,124,.14)', isAuto: true }
      : { label: 'MCP / CLI', short: 'MCP / CLI', color: '#4C8DFF', bg: 'rgba(76,141,255,.14)', isAuto: false }
  }
  if (delivery === 'none') {
    return { label: en ? 'No inbox' : 'Sin buzón', short: en ? 'No inbox' : 'Sin buzón', color: 'var(--muted)', bg: 'var(--elev)', isAuto: false }
  }
  return { label: 'Manual', short: 'Manual', color: '#D29922', bg: 'rgba(210,153,34,.14)', isAuto: false }
}

export const PRESENCE_META = {
  thinking: { label: 'Pensando', en: 'Thinking', c: '#7C7CF0', pulse: true },
  online: { label: 'En línea', en: 'Online', c: '#2FB67C', pulse: true },
  recent: { label: 'Reciente', en: 'Recent', c: '#D29922' },
  idle: { label: 'Inactivo', en: 'Idle', c: '#8B93A1' },
  never: { label: 'Nunca conectado', en: 'Never connected', c: '#6A717E' },
}

export function presenceLabel(presence, lang = 'es') {
  const p = PRESENCE_META[presence] ?? PRESENCE_META.never
  return lang === 'en' ? p.en : p.label
}

// Logos de agentes conocidos (public/agents). Se reconocen por el nombre: «Claude Code», «Gemini CLI», «Codex»…
const AGENT_ICONS = [
  [/antigravity/, 'antigravity.png'], [/claude/, 'claude.png'], [/codex|openai|chatgpt/, 'codex.svg'],
  [/copilot/, 'copilot.svg'], [/cursor/, 'cursor.png'], [/gemini/, 'gemini.png'], [/opencode/, 'opencode.png'],
  [/openrouter/, 'openrouter.png'], [/windsurf|winsurf|codeium/, 'windsurf.png'],
]

export function agentIcon(name = '') {
  const n = String(name).toLowerCase().replace(/[\s_-]+/g, '')
  const hit = AGENT_ICONS.find(([re]) => re.test(n))
  return hit ? `${import.meta.env.BASE_URL}agents/${hit[1]}` : null
}

/** Logo del agente o, si no hay o no carga, sus iniciales (lo que se pinte dentro lo decide `fallback`). */
export function AgentLogo({ name, size, radius, fallback }) {
  const [broken, setBroken] = useState(false)
  const src = agentIcon(name)
  if (!src || broken) return fallback
  return <img src={src} alt="" width={size} height={size} draggable={false} onError={() => setBroken(true)} style={{ width: size, height: size, borderRadius: radius, objectFit: 'cover', display: 'block' }} />
}

// Logos de integraciones y conectores conocidos (public/integrations).
const INTEGRATION_ICONS = [
  [/gitlab/, 'gitlab.svg'],
  [/github/, 'github.png'],
  [/basecamp/, 'basecamp.png'],
  [/jira/, 'jira.svg'],
  [/linear/, 'linear.svg'],
  [/bitbucket/, 'bitbucket.svg'],
  [/slack/, 'slack.svg'],
  [/figma/, 'figma.svg'],
  [/wso2/, 'wso2.png'],
  [/swagger/, 'swagger.svg'],
  [/openapi/, 'openapi.svg'],
  [/stitch/, 'stitch.png'],
  [/banani/, 'banani.png'],
  [/dart|flutter/, 'dart.svg'],
  [/^mcp$|modelcontextprotocol/, 'mcp.svg'],
]
const INTEGRATION_DARK_INVERT = new Set(['github.png', 'mcp.svg'])
const INTEGRATION_ROUNDED = new Set(['basecamp.png', 'stitch.png', 'banani.png'])

export function integrationIconMeta(item) {
  if (!item) return null
  let file = null
  if (typeof item === 'string') {
    const n = item.toLowerCase().trim()
    file = INTEGRATION_ICONS.find(([re]) => re.test(n))?.[1] ?? null
  } else {
    if (item.provider) {
      const p = String(item.provider).toLowerCase()
      file = INTEGRATION_ICONS.find(([re]) => re.test(p))?.[1] ?? null
    }
    if (!file && item.source?.kind === 'wso2') file = 'wso2.png'
    if (!file) {
      const hay = [item.id, item.name, item.command, ...(item.tags ?? [])].filter(Boolean).join(' ').toLowerCase()
      file = INTEGRATION_ICONS.find(([re]) => re.test(hay))?.[1] ?? null
    }
    if (!file && item.type === 'openapi') file = 'openapi.svg'
    if (!file && (item.type === 'stdio' || item.type === 'http')) file = 'mcp.svg'
  }
  if (!file) return null
  return {
    file,
    src: `${import.meta.env.BASE_URL}integrations/${file}`,
    darkInvert: INTEGRATION_DARK_INVERT.has(file),
    rounded: INTEGRATION_ROUNDED.has(file),
  }
}

/** Logo de integración/conector (sin contenedor externo; esquinas redondeadas solo en iconos de bloque completo). */
export function IntegrationLogo({ item, size = 30, fallback = null }) {
  const [broken, setBroken] = useState(false)
  const meta = integrationIconMeta(item)
  if (!meta || broken) return fallback
  return (
    <img
      src={meta.src}
      alt=""
      aria-hidden="true"
      width={size}
      height={size}
      draggable={false}
      onError={() => setBroken(true)}
      className={meta.darkInvert ? 'lang-dark-invert' : undefined}
      style={{
        width: size,
        height: size,
        borderRadius: meta.rounded ? Math.max(4, Math.round(size * 0.24)) : 0,
        objectFit: 'contain',
        display: 'block',
        flex: 'none',
      }}
    />
  )
}

export function initialsOf(name = '') {
  return name.trim().split(/\s+/).map((w) => w[0] || '').join('').slice(0, 2).toUpperCase() || '?'
}

/** Icono representativo de un proyecto (imagen detectada en el repo, Isotype para Spec2Ship, o círculo de color con iniciales). */
export function ProjectIcon({ project, size = 22, iconUrl = null, variant = 'project', circle = false }) {
  const [broken, setBroken] = useState(false)
  const id = project?.id || ''
  const name = project?.name || project?.short || id || 'Proyecto'
  const color = project?.color || '#7C7CF0'
  const radius = circle ? '50%' : Math.max(5, Math.round(size * 0.26))
  const isReport = variant === 'report'
  const hasImg = isReport ? Boolean(project?.has_report_icon || project?.has_icon) : Boolean(project?.has_icon)
  const rawVer = isReport ? (project?.report_icon_version ?? project?.icon_version) : project?.icon_version
  const ver = rawVer ? `?v=${encodeURIComponent(rawVer)}` : ''
  const endpoint = isReport ? 'report-icon' : 'icon'
  const src = iconUrl || (hasImg && id ? `${baseUrl()}/api/projects/${encodeURIComponent(id)}/${endpoint}${ver}` : null)

  useEffect(() => { setBroken(false) }, [id, hasImg, rawVer, endpoint, iconUrl])

  if (src && !broken) {
    return (
      <img
        src={src}
        alt={name}
        title={name}
        width={size}
        height={size}
        draggable={false}
        onError={() => setBroken(true)}
        style={{
          width: circle ? '100%' : size,
          height: circle ? '100%' : size,
          borderRadius: radius,
          objectFit: circle ? 'cover' : 'contain',
          display: 'block',
          flex: 'none',
        }}
      />
    )
  }
  if (id === 'spec2ship') {
    return <span title={name} style={{ display: 'inline-flex', width: circle ? '100%' : undefined, height: circle ? '100%' : undefined, alignItems: 'center', justifyContent: 'center', flex: 'none' }}><Isotype size={size} /></span>
  }
  return (
    <span
      className="mono"
      title={name}
      aria-label={name}
      style={{
        width: circle ? '100%' : size,
        height: circle ? '100%' : size,
        borderRadius: '50%',
        display: 'grid',
        placeItems: 'center',
        background: tint(color, 0.22),
        border: circle ? 'none' : `1px solid ${tint(color, 0.45)}`,
        color,
        fontWeight: 700,
        fontSize: Math.max(9, Math.round(size * (circle ? 0.34 : 0.4))),
        lineHeight: 1,
        flex: 'none',
      }}
    >
      {initialsOf(name)}
    </span>
  )
}

const SKILL_ACRONYMS = new Set(['ui', 'ux', 'api', 'qa', 'cli', 'mcp', 'di', 'sql', 'css', 'html', 'svg', 'pdf', 'ble', 'nfc', 'ai', 'ios'])
/** Convierte un identificador de habilidad («create-feature», «di_getit») en nombre legible sin guiones. */
export function humanSkillName(name = '') {
  const words = String(name).replace(/[-_]+/g, ' ').trim().split(/\s+/).filter(Boolean)
  if (!words.length) return ''
  return words.map((w, i) => {
    const low = w.toLowerCase()
    if (SKILL_ACRONYMS.has(low)) return low === 'ios' ? 'iOS' : low.toUpperCase()
    return i === 0 ? low.charAt(0).toUpperCase() + low.slice(1) : low
  }).join(' ')
}

// Iconos de tecnologías para el stack de cada proyecto (public/languages).
const STACK_ICONS = [
  [/flutter/, 'flutter.webp'],
  [/dart/, 'dart.png'],
  [/spring/, 'springboot.png'],
  [/kotlin/, 'kotlin.png'],
  [/scala/, 'scala.png'],
  [/\bjava\b/, 'java.webp'],
  [/maven/, 'maven.png'],
  [/gradle/, 'gradle.png'],
  [/android/, 'android.svg'],
  [/swift/, 'swift.png'],
  [/\bios\b/, 'ios.png'],
  [/fastapi/, 'fastapi.svg'],
  [/django/, 'django.svg'],
  [/python/, 'python.webp'],
  [/tailwind/, 'tailwind.svg'],
  [/vite/, 'vite.svg'],
  [/react/, 'react.png'],
  [/typescript|\bts\b/, 'typescript.png'],
  [/javascript|\bjs\b/, 'js.png'],
  [/node/, 'node.webp'],
  [/laravel/, 'laravel.svg'],
  [/php/, 'php.svg'],
  [/rails/, 'rails.png'],
  [/ruby/, 'ruby.svg'],
  [/rust/, 'rust.png'],
  [/elixir|phoenix/, 'elixir.png'],
  [/\bgo\b|golang/, 'go.png'],
  [/dotnet|\.net/, 'dotnet.png'],
  [/c#|csharp/, 'csharp.svg'],
  [/f#|fsharp/, 'fsharp.svg'],
  [/cmake/, 'cmake.png'],
  [/c\+\+|cpp/, 'cpp.png'],
  [/\bc\b/, 'c.png'],
  [/isar/, 'isar.svg'],
  [/\bble\b|bluetooth/, 'ble.svg'],
  [/\bnfc\b/, 'nfc.svg'],
]
const STACK_DARK_INVERT = new Set(['rust.png', 'gradle.png'])

export function stackIconFile(label = '') {
  const n = String(label).toLowerCase()
  return STACK_ICONS.find(([re]) => re.test(n))?.[1] ?? null
}

/** Muestra el stack de un proyecto («Flutter · Isar · NFC») usando solo los iconos de cada tecnología (sin duplicados y con tooltip). */
export function StackBadges({ stack, size = 16, align = 'left', fallback = '—' }) {
  const parts = String(stack || '').split(/\s*[·,]\s*/).map((s) => s.trim()).filter(Boolean)
  if (!parts.length) return fallback ? <span className="mono" style={{ fontSize: 11, color: 'var(--muted)' }}>{fallback}</span> : null
  const seen = new Set()
  const icons = []
  for (const part of parts) {
    const file = stackIconFile(part)
    if (!file || seen.has(file)) continue
    seen.add(file)
    icons.push({ part, file })
  }
  if (!icons.length) return fallback ? <span className="mono" style={{ fontSize: 11, color: 'var(--muted)' }}>{fallback}</span> : null
  return (
    <span style={{ display: 'inline-flex', alignItems: 'center', justifyContent: align === 'right' ? 'flex-end' : 'flex-start', flexWrap: 'wrap', gap: 7, flex: 'none' }}>
      {icons.map(({ part, file }) => (
        <img
          key={file}
          src={`${import.meta.env.BASE_URL}languages/${file}`}
          alt={part}
          title={part}
          width={size}
          height={size}
          draggable={false}
          className={STACK_DARK_INVERT.has(file) ? 'lang-dark-invert' : undefined}
          style={{ width: size, height: size, objectFit: 'contain', display: 'block', flex: 'none' }}
        />
      ))}
    </span>
  )
}

export function ErrorLine({ text, nonce = 0 }) {
  const shake = useShake(text, nonce)
  return (
    <div role="alert" className={`mono ${shake}`.trim()} style={{ padding: '8px 12px', borderRadius: 8, border: '1px solid rgba(240,82,82,.4)', background: 'rgba(240,82,82,.08)', color: 'var(--bad)', fontSize: 12 }}>
      {text}
    </div>
  )
}

export function Empty({ text }) {
  return <div style={{ border: '1px dashed var(--line)', borderRadius: 10, padding: 32, textAlign: 'center', color: 'var(--muted)' }}>{text}</div>
}

export function CountUp({ value, duration = 420, decimals = 0, animateOnMount = false, format, prefix = '', suffix = '', className = '', style }) {
  const n = useCountUp(value, { duration, decimals, animateOnMount })
  const text = typeof n === 'number'
    ? (format ? format(n) : decimals > 0
      ? n.toLocaleString(undefined, { minimumFractionDigits: decimals, maximumFractionDigits: decimals })
      : n.toLocaleString())
    : n
  return <span className={`tnum ${className}`.trim()} style={style}>{prefix}{text}{suffix}</span>
}

/** Botón de copiar con transición breve a check verde al confirmar. */
export function CopyBtn({ onClick, label, copiedLabel, style, className = 'hv', size = 12, icon }) {
  const { L } = useT()
  const [ok, flash] = useFlashSuccess(1200)
  const handle = (e) => {
    onClick?.(e)
    flash()
  }
  return (
    <button type="button" className={className} onClick={handle} style={{ display: 'inline-flex', alignItems: 'center', gap: 5, color: ok ? 'var(--ok)' : undefined, ...style }}>
      {ok ? <Icon name="check" size={size} stroke={2} /> : (icon ?? <Icon name="copy" size={size} stroke={2} />)}
      {ok ? (copiedLabel ?? L('Copiado', 'Copied')) : (label ?? L('Copiar', 'Copy'))}
    </button>
  )
}

/** Tooltip de vidrio flotante con retardo (~400 ms) y posición fixed para no recortarse en contenedores con overflow. */
export function GlassTip({ text, placement = 'right', delay = 400, disabled = false, children }) {
  const [pos, setPos] = useState(null)
  const timer = useRef(null)
  const show = (el) => {
    if (disabled || !text || !el) return
    clearTimeout(timer.current)
    timer.current = setTimeout(() => {
      const r = el.getBoundingClientRect()
      if (placement === 'right') setPos({ left: r.right + 8, top: r.top + r.height / 2, tx: '0', ty: '-50%' })
      else if (placement === 'top') setPos({ left: r.left + r.width / 2, top: r.top - 8, tx: '-50%', ty: '-100%' })
      else setPos({ left: r.left + r.width / 2, top: r.bottom + 8, tx: '-50%', ty: '0' })
    }, delay)
  }
  const hide = () => { clearTimeout(timer.current); setPos(null) }
  useEffect(() => () => clearTimeout(timer.current), [])
  useEffect(() => { if (disabled) hide() }, [disabled])
  return (
    <>
      <span
        style={{ display: 'contents' }}
        onMouseEnter={(e) => show(e.currentTarget.firstElementChild)}
        onMouseLeave={hide}
        onFocus={(e) => show(e.currentTarget.firstElementChild)}
        onBlur={hide}
        onClick={hide}
      >
        {children}
      </span>
      {pos && text && (
        <span role="tooltip" className="glass-tip glass" style={{ left: pos.left, top: pos.top, '--tx': pos.tx, '--ty': pos.ty }}>
          {text}
        </span>
      )}
    </>
  )
}

export function Switch({ on, onToggle, label, locked }) {
  const reduced = useReducedMotion()
  const prevOn = useRef(!!on)
  const [anim, setAnim] = useState('')
  useEffect(() => {
    const cur = !!on
    if (cur !== prevOn.current) {
      prevOn.current = cur
      if (!locked && !reduced) {
        setAnim(cur ? 'anim-on' : 'anim-off')
        const t = setTimeout(() => setAnim(''), 340)
        return () => clearTimeout(t)
      }
    }
    return undefined
  }, [on, locked, reduced])
  const cls = ['sw', on ? 'on' : '', locked ? 'locked' : '', anim].filter(Boolean).join(' ')
  return (
    <button type="button" className={cls} role="switch" aria-checked={!!on} aria-disabled={locked || undefined} aria-label={label} onClick={onToggle}
      style={{ opacity: locked ? 0.55 : 1 }}>
      <span style={anim ? undefined : { transform: `translateX(${on ? 20 : 0}px)` }} />
    </button>
  )
}

export function Card({ children, style }) {
  return <div style={{ background: 'var(--card)', border: '1px solid var(--line)', borderRadius: 12, ...style }}>{children}</div>
}

export function CardHead({ title, sub, right }) {
  return (
    <div style={{ display: 'flex', alignItems: 'center', gap: 10, padding: '14px 18px', borderBottom: '1px solid var(--line)', flexWrap: 'wrap' }}>
      <div style={{ flex: 1, minWidth: 200 }}>
        <h2 style={{ margin: 0, fontSize: 14, fontWeight: 600 }}>{title}</h2>
        {sub && <p style={{ margin: '2px 0 0', fontSize: 12, color: 'var(--muted)' }}>{sub}</p>}
      </div>
      {right}
    </div>
  )
}

export function CardRow({ title, sub, children, last, badge }) {
  return (
    <div style={{ display: 'flex', alignItems: 'center', gap: 16, padding: '14px 18px', borderBottom: last ? 0 : '1px solid var(--line)', flexWrap: 'wrap' }}>
      <div style={{ flex: 1, minWidth: 200 }}>
        <span style={{ display: 'flex', alignItems: 'center', gap: 8, fontWeight: 500 }}>
          {title}
          {badge && <span className="mono" style={{ fontSize: 10, padding: '1px 6px', borderRadius: 4, background: 'var(--elev)', color: 'var(--muted)' }}>{badge}</span>}
        </span>
        {sub && <span style={{ fontSize: 12, color: 'var(--muted)', display: 'block', marginTop: 2 }}>{sub}</span>}
      </div>
      {children}
    </div>
  )
}

export function AgentAvatar({ name, color = '#8B93A1', presence, size = 36 }) {
  const p = presence ? PRESENCE_META[presence] : null
  const radius = Math.round(size * 0.26)
  return (
    <span style={{ position: 'relative', width: size, height: size, borderRadius: radius, display: 'grid', placeItems: 'center', background: tint(color, 0.16), color, fontWeight: 700, fontSize: Math.max(10, Math.round(size * 0.34)), flex: 'none' }} aria-hidden="true">
      <AgentLogo name={name} size={size} radius={radius} fallback={initialsOf(name)} />
      {p && <span className={p.pulse ? 'pulse' : ''} style={{ position: 'absolute', right: -2, bottom: -2, width: Math.max(8, Math.round(size * 0.28)), height: Math.max(8, Math.round(size * 0.28)), borderRadius: '50%', background: p.c, border: '2px solid var(--card)' }} />}
    </span>
  )
}

export function DeliveryBadge({ delivery, installed }) {
  const { lang } = useT()
  const m = deliveryMeta(delivery, installed, lang)
  return (
    <span className="mono" style={{ fontSize: 10.5, padding: '2px 7px', borderRadius: 999, background: m.bg, color: m.color, whiteSpace: 'nowrap' }}>
      {m.label}
    </span>
  )
}

// ── Tarjeta / Fila de integración (Asistente Paso 4 + Ajustes › Integraciones) ──

const INT_BRAND = {
  gitlab: { letter: 'GL', color: '#E24329', descEn: 'Branches, merge requests, and pipelines' },
  github: { letter: 'GH', color: '#8B93A1', descEn: 'Branches, pull requests, and GitHub Actions' },
  basecamp: { letter: 'BC', color: '#2FB67C', descEn: 'Publish monthly reports as to-dos' },
  jira: { letter: 'JI', color: '#4C8DFF', descEn: 'Issues and sprints' },
}

export function IntegrationStatusPill({ status }) {
  const { en } = useT()
  const map = {
    ok: { label: en ? 'Configured' : 'Configurada', c: '#2FB67C', bg: 'rgba(47,182,124,.14)' },
    error: { label: en ? 'Error' : 'Con error', c: '#F05252', bg: 'rgba(240,82,82,.14)' },
    soon: { label: en ? 'Coming soon' : 'Próximamente', c: 'var(--muted)', bg: 'var(--elev)' },
    off: { label: en ? 'Not configured' : 'Sin configurar', c: 'var(--muted)', bg: 'var(--elev)' },
  }[status] ?? { label: en ? 'Not configured' : 'Sin configurar', c: 'var(--muted)', bg: 'var(--elev)' }
  return (
    <span className="mono" style={{ display: 'inline-flex', alignItems: 'center', gap: 5, fontSize: 10.5, padding: '2px 8px', borderRadius: 999, background: map.bg, color: map.c, whiteSpace: 'nowrap' }}>
      {status === 'ok' || status === 'error' ? <span style={{ width: 6, height: 6, borderRadius: '50%', background: map.c }} /> : null}
      {map.label}
    </span>
  )
}

export function IntegrationItem({ item, variant = 'row', onConfigure, onTest, onRemove, testing, last, hideEditWhenConfigured = false }) {
  const { en, L } = useT()
  const [dismissedTest, setDismissedTest] = useState(null)
  const testKey = item.last_test ? `${item.last_test.at ?? ''}|${item.last_test.detail ?? ''}` : null
  const showTest = Boolean(item.last_test && dismissedTest !== testKey)
  const b = INT_BRAND[item.provider ?? item.id] ?? { letter: item.name.slice(0, 2).toUpperCase(), color: '#8B93A1' }
  const desc = en && b.descEn ? b.descEn : item.desc
  const isSoon = item.status === 'soon'

  if (variant === 'card') {
    const fallbackBadge = <span className="mono" style={{ width: 30, height: 30, borderRadius: 8, display: 'grid', placeItems: 'center', background: tint(b.color, 0.16), color: b.color, fontWeight: 700, fontSize: 12, flex: 'none' }}>{b.letter}</span>
    return (
      <div className="card" style={{ background: 'var(--bg)', border: `1px solid ${item.status === 'error' ? 'rgba(240,82,82,.45)' : item.configured ? 'rgba(47,182,124,.4)' : 'var(--line)'}`, borderRadius: 12, padding: 14, display: 'flex', flexDirection: 'column', gap: 10, opacity: isSoon ? 0.68 : 1 }}>
        <div style={{ display: 'flex', alignItems: 'center', gap: 10 }}>
          <IntegrationLogo item={item} size={30} fallback={fallbackBadge} />
          <span style={{ fontWeight: 600, fontSize: 14, flex: 1 }}>{item.name}</span>
          <IntegrationStatusPill status={item.status} />
        </div>
        <p style={{ margin: 0, fontSize: 12, color: 'var(--muted)', lineHeight: 1.5, flex: 1 }}>{desc}</p>
        {item.last_test && !item.last_test.ok && (
          <div style={{ fontSize: 11.5, color: '#F05252', lineHeight: 1.4 }}>{item.last_test.detail}</div>
        )}
        {!isSoon && (
          <div style={{ display: 'flex', gap: 6 }}>
            <button type="button" className={item.configured ? 'hv' : 'btnp'} onClick={() => onConfigure(item)}
              style={{ flex: 1, padding: '7px 10px', borderRadius: 7, border: item.configured ? '1px solid var(--line)' : 0, background: item.configured ? 'var(--card)' : 'var(--elev)', color: 'var(--fg)', fontWeight: 500, fontSize: 12 }}>
              {item.configured ? L('Editar', 'Edit') : L('Configurar', 'Configure')}
            </button>
            {item.configured && onTest && (
              <button type="button" className="hv" disabled={testing} onClick={() => onTest(item)} style={{ padding: '7px 10px', borderRadius: 7, border: '1px solid var(--line)', fontSize: 12 }}>
                {testing ? '…' : L('Probar', 'Test')}
              </button>
            )}
          </div>
        )}
      </div>
    )
  }

  const rowFallback = <span className="mono" style={{ width: 32, height: 32, borderRadius: 9, display: 'grid', placeItems: 'center', background: tint(b.color, 0.16), color: b.color, fontWeight: 700, fontSize: 12, flex: 'none' }}>{b.letter}</span>
  return (
    <div style={{ padding: '14px 18px', borderBottom: last ? 0 : '1px solid var(--line)', display: 'flex', flexDirection: 'column', gap: 8, opacity: isSoon ? 0.65 : 1 }}>
      <div style={{ display: 'flex', alignItems: 'center', gap: 12, flexWrap: 'wrap' }}>
        <IntegrationLogo item={item} size={32} fallback={rowFallback} />
        <div style={{ flex: 1, minWidth: 200 }}>
          <div style={{ display: 'flex', alignItems: 'center', gap: 8, flexWrap: 'wrap' }}>
            <span style={{ fontWeight: 600, fontSize: 14 }}>{item.name}</span>
            <IntegrationStatusPill status={item.status} />
          </div>
          <div style={{ fontSize: 12, color: 'var(--muted)', marginTop: 2 }}>
            {desc}{item.url ? ` · ${item.url}` : item.account_id ? ` · ${L('Cuenta', 'Account')} #${item.account_id}` : ''}
          </div>
          {item.provider && item.projects?.length > 0 && (
            <div style={{ display: 'flex', alignItems: 'center', gap: 5, flexWrap: 'wrap', marginTop: 5 }}>
              <span style={{ fontSize: 11, color: 'var(--muted)' }}>{L('Usada por', 'Used by')}</span>
              {item.projects.map((p) => (
                <span key={p.id} className="mono" title={p.auto ? L('Automática: su remoto apunta a este servidor', 'Automatic: its remote points to this server') : L('Elegida en el proyecto', 'Chosen in the project')}
                  style={{ fontSize: 10.5, padding: '1px 7px', borderRadius: 999, border: '1px solid var(--line)', background: 'var(--elev)' }}>
                  {p.name}{p.auto ? '' : ' ✓'}
                </span>
              ))}
            </div>
          )}
        </div>
        {!isSoon && (
          <div style={{ display: 'flex', alignItems: 'center', gap: 6, flexWrap: 'wrap' }}>
            {item.configured && onTest && (
              <button type="button" className="hv" disabled={testing} onClick={() => onTest(item)} style={{ padding: '6px 10px', borderRadius: 7, border: '1px solid var(--line)', fontSize: 12 }}>
                {testing ? L('Probando…', 'Testing…') : item.status === 'error' ? L('Reintentar', 'Retry') : L('Probar', 'Test')}
              </button>
            )}
            {(!item.configured || !hideEditWhenConfigured) && (
              <button type="button" className={item.configured ? 'hv' : 'btnp'} onClick={() => onConfigure(item)}
                style={{ padding: '6px 11px', borderRadius: 7, border: item.configured ? '1px solid var(--line)' : 0, background: item.configured ? 'transparent' : 'var(--acc)', color: item.configured ? 'var(--fg)' : 'var(--accfg)', fontWeight: 500, fontSize: 12 }}>
                {item.configured ? L('Editar', 'Edit') : L('Configurar', 'Configure')}
              </button>
            )}
            {item.configured && onRemove && (
              <button type="button" className="hv" onClick={() => onRemove(item)} style={{ padding: '6px 10px', borderRadius: 7, border: '1px solid rgba(240,82,82,.4)', color: '#F05252', fontSize: 12 }}>
                {L('Quitar', 'Remove')}
              </button>
            )}
          </div>
        )}
      </div>
      {showTest && (
        <div role={item.last_test.ok ? 'status' : 'alert'} style={{ display: 'flex', alignItems: 'center', gap: 8, padding: '7px 10px', borderRadius: 8, fontSize: 12, border: `1px solid ${item.last_test.ok ? 'rgba(47,182,124,.35)' : 'rgba(240,82,82,.4)'}`, background: item.last_test.ok ? 'rgba(47,182,124,.08)' : 'rgba(240,82,82,.08)', color: item.last_test.ok ? '#2FB67C' : '#F05252' }}>
          <span style={{ flex: 1 }}>{L('Última prueba', 'Last test')}: {item.last_test.detail}</span>
          {!item.last_test.ok && onTest && (
            <button type="button" className="hv" disabled={testing} onClick={() => onTest(item)} style={{ padding: '3px 8px', borderRadius: 6, border: '1px solid rgba(240,82,82,.4)', color: '#F05252', fontSize: 11.5 }}>
              {L('Reintentar', 'Retry')}
            </button>
          )}
          <button
            type="button"
            className="hv"
            aria-label={L('Cerrar aviso', 'Dismiss notice')}
            title={L('Cerrar', 'Dismiss')}
            onClick={() => setDismissedTest(testKey)}
            style={{ width: 22, height: 22, borderRadius: 5, display: 'grid', placeItems: 'center', color: 'inherit', opacity: 0.75, flex: 'none' }}
          >
            <Icon name="close" size={12} stroke={2} />
          </button>
        </div>
      )}
    </div>
  )
}

// ── Consola de resultado reutilizable (Acciones nativas + Acciones propias) ──

export function ResultConsole({ cmd, result, running, onCopy, onClose, onOpenArtifact, prefix = '$', idleHint }) {
  const { L } = useT()
  const hint = idleHint ?? L('# pulsa «Ejecutar» para lanzar la acción', '# click “Run” to execute this action')
  const timedOut = result && result.exit_code === null && /tiempo l[ií]mite|timed out/i.test(result.stderr || '')
  const ok = !!result?.ok
  const statusLabel = running ? L('Ejecutando…', 'Running…') : !result ? L('Sin ejecutar', 'Not run') : timedOut ? L('Tiempo agotado', 'Timed out') : ok ? L('Correcto', 'Success') : L('Falló', 'Failed')
  const statusColor = running ? 'var(--muted)' : !result ? 'var(--muted)' : timedOut ? '#D29922' : ok ? '#2FB67C' : '#F05252'
  const statusBg = running ? 'var(--card)' : !result ? 'var(--card)' : timedOut ? 'rgba(210,153,34,.14)' : ok ? 'rgba(47,182,124,.14)' : 'rgba(240,82,82,.14)'

  const summary = result ? Object.fromEntries(Object.entries(result).filter(([k]) => !['stdout', 'stderr', 'command', 'id', 'type', 'at', 'ok', 'exit_code', 'duration_ms', 'artifact'].includes(k))) : null
  const json = summary && Object.keys(summary).length ? JSON.stringify(summary, null, 2).split('\n') : []
  const text = result ? [result.stdout, result.stderr].filter(Boolean).join('\n').split('\n').filter((l, i, a) => l || i < a.length - 1) : []
  const duration = result?.duration_ms != null ? (result.duration_ms >= 1000 ? `${(result.duration_ms / 1000).toFixed(1)} s` : `${result.duration_ms} ms`) : null

  return (
    <div style={{ border: '1px solid var(--line)', borderRadius: 9, overflow: 'hidden', background: 'var(--bg)' }}>
      <div className="mono" style={{ display: 'flex', alignItems: 'center', gap: 10, padding: '8px 12px', borderBottom: '1px solid var(--line)', background: 'var(--elev)', fontSize: 11, color: 'var(--muted)', flexWrap: 'wrap' }}>
        <span style={{ padding: '2px 7px', borderRadius: 4, background: statusBg, color: statusColor, fontWeight: 600 }}>{statusLabel}</span>
        {result && !running && result.exit_code != null && <span>{L('código', 'exit')} {result.exit_code}</span>}
        {duration && !running && <span>{duration}</span>}
        {cmd && <span className="trunc" style={{ flex: 1, minWidth: 120, color: 'var(--muted)' }} title={cmd}>{prefix} {cmd}</span>}
        {result?.artifact && onOpenArtifact && !running && (
          <button type="button" className="hv" onClick={() => onOpenArtifact(result.artifact)} style={{ padding: '3px 9px', borderRadius: 6, border: '1px solid rgba(124,124,240,.45)', color: 'var(--acc)', fontWeight: 500 }}>
            {L('Ver artefacto ↗', 'View artifact ↗')}
          </button>
        )}
        {result && !running && onCopy && (
          <CopyBtn onClick={() => onCopy([...text, ...json].join('\n'))} style={{ padding: '2px 8px', borderRadius: 5, border: '1px solid var(--line)' }} />
        )}
        {onClose && (
          <button type="button" className="hv" onClick={onClose} aria-label={L('Cerrar resultado', 'Close output')} style={{ width: 22, height: 22, borderRadius: 5, display: 'grid', placeItems: 'center' }}>
            <Icon name="close" size={12} stroke={2} />
          </button>
        )}
      </div>
      {running && <div className="pbar-indeterminate" aria-hidden="true" />}
      <div className="mono" style={{ padding: '10px 14px', fontSize: 12, lineHeight: 1.65, maxHeight: 300, overflow: 'auto', whiteSpace: 'pre-wrap', wordBreak: 'break-word' }}>
        {running && <div style={{ color: 'var(--muted)' }}>{L('ejecutando…', 'running…')}</div>}
        {!running && !result && <div style={{ color: 'var(--muted)' }}>{hint}</div>}
        {!running && result && <>
          {text.map((l, i) => <div key={`t${i}`} style={{ color: result.stderr && !result.stdout ? '#F05252' : 'var(--fg)' }}>{l || ' '}</div>)}
          {text.length > 0 && json.length > 0 && <div>&nbsp;</div>}
          {json.map((l, i) => <div key={`j${i}`}>{jsonToks(l).map((tk, j) => <span key={j} style={{ color: tk.c }}>{tk.t}</span>)}</div>)}
          {!text.length && !json.length && <div style={{ color: 'var(--muted)' }}>{L('(sin salida)', '(no output)')}</div>}
        </>}
      </div>
    </div>
  )
}

// ── Fila de regla «palabras → grupo» y chips de exclusión ───────────────────

export function ChipInput({ chips, onChange, placeholder, danger = false }) {
  const { L } = useT()
  const [draft, setDraft] = useState('')
  const add = () => {
    const v = draft.trim()
    if (!v) return
    if (!chips.some((c) => c.toLowerCase() === v.toLowerCase())) onChange([...chips, v])
    setDraft('')
  }
  const onKey = (e) => {
    if (e.key === 'Enter' || e.key === ',') { e.preventDefault(); add() }
    else if (e.key === 'Backspace' && !draft && chips.length) onChange(chips.slice(0, -1))
  }
  const chipBg = danger ? 'rgba(240,82,82,.12)' : 'var(--elev)'
  const chipFg = danger ? '#F05252' : 'var(--fg)'
  const chipBorder = danger ? 'rgba(240,82,82,.35)' : 'var(--line)'
  return (
    <div style={{ display: 'flex', flexWrap: 'wrap', alignItems: 'center', gap: 5, padding: '5px 8px', borderRadius: 7, border: '1px solid var(--line)', background: 'var(--bg)', minHeight: 34 }}>
      {chips.map((c) => (
        <span key={c} className="mono" style={{ display: 'inline-flex', alignItems: 'center', gap: 5, fontSize: 11.5, padding: '2px 7px', borderRadius: 5, background: chipBg, color: chipFg, border: `1px solid ${chipBorder}` }}>
          {c}
          <button type="button" onClick={() => onChange(chips.filter((x) => x !== c))} aria-label={L(`Quitar ${c}`, `Remove ${c}`)} style={{ color: 'inherit', opacity: 0.75, fontSize: 13, lineHeight: 1 }}>×</button>
        </span>
      ))}
      <input value={draft} onChange={(e) => setDraft(e.target.value)} onKeyDown={onKey} onBlur={add} placeholder={placeholder ?? L('palabra + Enter', 'word + Enter')}
        style={{ flex: '1 1 110px', minWidth: 90, border: 0, outline: 'none', background: 'transparent', fontSize: 12, padding: '2px 3px' }} />
    </div>
  )
}
