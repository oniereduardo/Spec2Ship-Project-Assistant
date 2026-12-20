import { after, before, describe, it } from 'node:test'
import assert from 'node:assert/strict'
import fs from 'node:fs'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
import React from 'react'
import { renderToStaticMarkup } from 'react-dom/server'
import { createServer } from 'vite'

const __dirname = path.dirname(fileURLToPath(import.meta.url))
const frontendRoot = path.resolve(__dirname, '..')

let vite
let mods = {}

const noop = () => {}

const PROJECTS = [
  { id: 'demo', name: 'DemoApp', short: 'DemoApp', path: '/tmp/demo', color: '#4C8DFF', enabled: true, has_git: true, counts: { todo: 2, in_progress: 1, review: 1, done: 3 } },
  { id: 'api', name: 'CoreAPI', short: 'CoreAPI', path: '/tmp/api', color: '#3FB950', enabled: true, has_git: true, counts: { todo: 0, in_progress: 1, review: 0, done: 2 } },
]
const BY_ID = Object.fromEntries(PROJECTS.map((p) => [p.id, p]))

const AGENTS_LIST = [
  {
    name: 'Claude Code',
    role: 'Architecture and planning, Implementation',
    roles: ['architect', 'developer'],
    role_legacy: '',
    color: '#D97757',
    delivery: 'claude-hook',
    auto_delivery: true,
    hook_installed: true,
    enabled: true,
    holder: true,
    presence: 'online',
    unread: 2,
    pending_tasks: 1,
    open_subtasks: 1,
    assigned: [{ id: 1, code: 'DM-1', title: 'Ship OAuth token refresh', status: 'in_progress' }],
    pending_handoffs: [],
    current: { id: 1, code: 'DM-1', title: 'Ship OAuth token refresh', status: 'in_progress' },
    last_seen_age_s: 20,
    last_seen: new Date().toISOString(),
    notes: 'Handles core backend work',
  },
  {
    name: 'Antigravity',
    role: 'Frontend engineer',
    color: '#4C8DFF',
    delivery: 'antigravity-hook',
    auto_delivery: false,
    hook_installed: false,
    enabled: true,
    holder: false,
    presence: 'idle',
    unread: 0,
    pending_tasks: 2,
    open_subtasks: 0,
    assigned: [],
    pending_handoffs: [],
    current: null,
    last_seen_age_s: 3600,
    last_seen: new Date(Date.now() - 3600_000).toISOString(),
  },
  {
    name: 'Cursor',
    role: 'Quick edits',
    color: '#A371F7',
    delivery: 'manual',
    auto_delivery: false,
    hook_installed: false,
    enabled: true,
    holder: false,
    presence: 'offline',
    unread: 0,
    pending_tasks: 0,
    open_subtasks: 0,
    assigned: [],
    pending_handoffs: [],
    current: null,
    last_seen_age_s: null,
  },
]

const SAMPLE_TASK = {
  id: 1,
  code: 'DM-1',
  ref: 'DM-1',
  project_id: 'demo',
  title: 'Ship OAuth token refresh',
  description: 'Implement silent token refresh with retry backoff',
  status: 'in_progress',
  priority: 'high',
  agent: 'Claude Code',
  assignee: 'Claude Code',
  sprint: 'Sprint 12',
  tags: ['auth', 'backend'],
  estimate_hours: 4,
  review_state: 'pending_review',
  files: ['src/auth.py', 'tests/test_auth.py'],
  created_at: new Date(Date.now() - 7200_000).toISOString(),
  updated_at: new Date(Date.now() - 600_000).toISOString(),
  plan: '## Plan\n\n- Add refresh endpoint\n- Write unit tests\n',
  subtasks: [
    { id: 101, title: 'Add refresh endpoint', status: 'done', agent: 'Claude Code' },
    { id: 102, title: 'Write unit tests', status: 'pending', agent: 'Antigravity' },
  ],
  blocked_by: [],
  blocks: [],
  logs: [
    { id: 10, kind: 'status', level: 'info', agent: 'Claude Code', message: 'Moved to implementation', data: { files: ['src/auth.py'] }, created_at: new Date(Date.now() - 300_000).toISOString() },
  ],
  messages: [
    { id: 11, sender: 'Claude Code', recipient: 'Usuario', kind: 'reply', body: 'Ready for review', created_at: new Date(Date.now() - 120_000).toISOString() },
  ],
  tests: [
    { id: 20, suite: 'pytest auth', command: 'pytest -q', passed: 12, failed: 0, total: 12, status: 'passed', created_at: new Date(Date.now() - 200_000).toISOString() },
  ],
}

const SAMPLE_ARTIFACT = {
  id: 'demo/report.md',
  project_id: 'demo',
  name: 'report.md',
  title: 'Monthly summary 2026-11',
  type: 'monthly',
  tags: ['2026-11', 'summary'],
  path: '/tmp/demo/report.md',
  updated_at: new Date(Date.now() - 1800_000).toISOString(),
  size: 1240,
  content: '# Monthly summary\n\n> [!NOTE]\n> Key metrics included.\n\n```js\nconsole.log("ok")\n```\n',
}

const SAMPLE_INTEGRATIONS = [
  {
    id: 'basecamp',
    name: 'Basecamp',
    description: 'Publish monthly reports to Basecamp',
    status: 'connected',
    configured: true,
    fields: [
      { key: 'account_id', label: 'Account ID', required: true, value: '12345' },
      { key: 'token', label: 'Access token', secret: true, required: true, has_value: true },
    ],
  },
  {
    id: 'gitlab',
    name: 'GitLab',
    description: 'Read merge requests and pipelines',
    status: 'unconfigured',
    configured: false,
    fields: [
      { key: 'host', label: 'Host', required: true, value: '' },
      { key: 'token', label: 'Personal token', secret: true, required: true, has_value: false },
    ],
  },
]

const SAMPLE_NODES = [
  { id: 'project:demo', type: 'project', project_id: 'demo', label: 'DemoApp', title: 'DemoApp', x: 120, y: 120, status: 'tested', tags: ['core'] },
  { id: 'uc:demo:login', type: 'use_case', project_id: 'demo', label: 'User Login', title: 'User Login', description: 'Authenticate user via SSO', x: 320, y: 200, status: 'implemented', tags: ['auth'] },
]

const SAMPLE_EDGES = [
  { id: 'e1', source: 'project:demo', target: 'uc:demo:login', kind: 'contains', label: 'owns' },
]

function buildMockData(overrides = {}) {
  const now = new Date().toISOString()
  return {
    '/api/projects': PROJECTS,
    '/api/dashboard': {
      kpis: {
        active: 4,
        total: 9,
        columns: { planning: 2, implementation: 1, testing: 1, done: 5 },
        failing: [],
        uc_done: 3,
        uc_total: 5,
        oldest_open: new Date(Date.now() - 86400_000).toISOString(),
      },
      projects: [
        {
          id: 'demo',
          name: 'DemoApp',
          path: '/tmp/demo',
          stack: 'React + FastAPI',
          total: 7,
          columns: { planning: 2, implementation: 1, testing: 1, done: 3 },
          uc_done: 2,
          uc_total: 3,
          failing: 0,
          urgent: 1,
          blocked: 0,
          integrations: 2,
          current: { id: 1, code: 'DM-1', title: 'Ship OAuth token refresh', status: 'in_progress' },
          last_activity: now,
          docs: 2,
          artifacts: 1,
        },
      ],
      attention: [
        { kind: 'APROBAR', task_id: 1, project_id: 'demo', title: 'Approve OAuth rollout plan', sub: 'DemoApp · waiting review' },
        { kind: 'MENSAJE', task_id: 1, project_id: 'demo', title: 'Unread reply from Claude Code', sub: 'Retry logic verified' },
      ],
      events: [
        { task_id: 1, project_id: 'demo', code: 'DM-1', message: 'Updated OAuth flow', created_at: now },
      ],
      history: {
        weeks: [
          { week: '2026-W47', label: 'W47', created: 3, completed: 2, tests_passed: 10, tests_failed: 0 },
          { week: '2026-W48', label: 'W48', created: 4, completed: 3, tests_passed: 12, tests_failed: 1 },
        ],
        avg_cycle_hours: 14.5,
        test_pass_rate: 92,
      },
    },
    '/api/tasks': [
      SAMPLE_TASK,
      { ...SAMPLE_TASK, id: 2, code: 'DM-2', ref: 'DM-2', title: 'Audit rate limiter', status: 'pending', priority: 'medium', agent: 'Antigravity', assignee: 'Antigravity', tags: ['security'] },
      { ...SAMPLE_TASK, id: 3, code: 'DM-3', ref: 'DM-3', title: 'Fix sidebar focus ring', status: 'testing', priority: 'low', agent: 'Cursor', assignee: 'Cursor', tags: ['ui'] },
      { ...SAMPLE_TASK, id: 4, code: 'DM-4', ref: 'DM-4', title: 'Upgrade Vite to v6', status: 'done', priority: 'low', agent: 'Antigravity', assignee: 'Antigravity', tags: ['build'] },
    ],
    '/api/tasks/1': SAMPLE_TASK,
    '/api/tasks/1/commits': {
      commits: [
        { hash: 'a1b2c3d', sha: 'a1b2c3d', short: 'a1b2c3d', subject: 'feat: add silent token refresh', author: 'Dev', date: now },
      ],
    },
    '/api/agents': { agents: AGENTS_LIST },
    '/api/messages': [
      { id: 1, sender: 'user', recipient: 'Claude Code', kind: 'order', body: 'Check the retry logic', created_at: now, status: 'delivered', read_at: now },
      { id: 2, sender: 'Claude Code', recipient: 'user', kind: 'reply', body: 'Retry logic verified', created_at: now, status: 'read' },
    ],
    '/api/integrations': { items: SAMPLE_INTEGRATIONS, integrations: SAMPLE_INTEGRATIONS },
    '/api/basecamp/status': { configured: true, connected: true, account_id: '12345', projects: [{ id: 1, name: 'Engineering' }] },
    '/api/system': {
      os: 'macOS',
      python: '3.12.4',
      secrets_store: 'keyring',
      secrets_label: 'macOS Keychain',
      checks: [
        { id: 'git', label: 'Git', ok: true, detail: 'git 2.46.0' },
        { id: 'credentials', label: 'Credentials', ok: true, detail: 'macOS Keychain' },
      ],
      agents: [
        { name: 'Claude Code', delivery: 'claude-hook', installed: true, files: ['~/.claude/settings.json'] },
        { name: 'Antigravity', delivery: 'antigravity-hook', installed: false, files: ['~/.gemini/settings.json'] },
      ],
    },
    '/api/trash': {
      items: [
        { id: 't1', kind: 'task', name: 'Obsolete migration task', project_id: 'demo', deleted_at: now },
      ],
    },
    '/api/backup': {
      dir: '/Users/dev/.ai-orchestrator/backups',
      retention: 14,
      auto_daily: true,
      last_backup: now,
      backups: [
        { name: 'orchestrator-2026-12-01.db', size: 409600, created_at: now, mtime: now },
      ],
    },
    '/api/custom-actions': {
      actions: [
        { id: 'act1', name: 'Run smoke tests', command: 'pytest -q', args: [], project_id: 'demo', description: 'Quick API check', scope: 'project', external: false },
      ],
    },
    '/api/actions/cleanup-plan': {
      total_items: 1,
      projects: [
        { project_id: 'demo', name: 'DemoApp', items: [{ path: '/tmp/demo/TEAM_WORKFLOW.md', kind: 'legacy_file', size: 1024 }] },
      ],
    },
    '/api/repo/demo': {
      branch: 'main',
      upstream: 'origin/main',
      ahead: 1,
      behind: 0,
      dirty: true,
      last_fetch: now,
      remotes: [{ name: 'origin', url: 'https://gitlab.example.com/team/demo.git' }],
      task_codes: { 'DM-1': { id: 1, code: 'DM-1' } },
      changes: [
        { path: 'src/auth.py', code: 'M', kind: 'modified' },
      ],
      commits: [
        { hash: 'a1b2c3d4', sha: 'a1b2c3d4', short: 'a1b2c3d', subject: 'feat(DM-1): token refresh', author: 'Dev', date: now, refs: ['HEAD -> main'] },
      ],
      branches: [
        { name: 'main', current: true, upstream: 'origin/main', track: 'ahead 1', date: now },
        { name: 'feat/oauth', current: false, upstream: '', track: '', date: now },
      ],
    },
    '/api/repo/demo/hosting': {
      provider: 'gitlab',
      configured: true,
      web_url: 'https://gitlab.example.com/team/demo',
      fetched_at: now,
      merge_requests: [],
      pipelines: [],
    },
    '/api/docs': [
      { path: 'ORCHESTRATOR.md', name: 'ORCHESTRATOR.md', scope: 'global', size: 1200 },
      { path: 'projects/demo/PROJECT_MAP.md', name: 'PROJECT_MAP.md', scope: 'project', project_id: 'demo', size: 2400 },
    ],
    '/api/docs/file': {
      id: 'ORCHESTRATOR.md',
      name: 'ORCHESTRATOR.md',
      content: '# Orchestrator guide\n\n> [!TIP]\n> Keep specs short.\n',
      editable: true,
    },
    '/api/skills': [
      { id: 'code-review', name: 'code-review', description: 'Structured PR review checklist', source: 'global', triggers: ['review', 'pr'], path: '/tmp/skills/code-review/SKILL.md', files: ['SKILL.md'] },
    ],
    '/api/skills/detail': {
      id: 'code-review',
      name: 'code-review',
      description: 'Structured PR review checklist',
      source: 'global',
      triggers: ['review', 'pr'],
      path: '/tmp/skills/code-review/SKILL.md',
      content: '# Code review\n\nCheck edge cases.',
      files: ['SKILL.md'],
    },
    '/api/mcps': {
      servers: [
        { id: 'github', name: 'github', command: 'npx', args: ['-y', '@modelcontextprotocol/server-github'], enabled: true, scope: 'global', agents: ['Claude Code'], env_keys: ['GITHUB_TOKEN'], status: 'ready' },
      ],
    },
    '/api/artifacts': [SAMPLE_ARTIFACT],
    '/api/artifacts/demo/report.md': SAMPLE_ARTIFACT,
    '/api/graph': { nodes: SAMPLE_NODES, edges: SAMPLE_EDGES, stats: { nodes: SAMPLE_NODES.length, edges: SAMPLE_EDGES.length } },
    '/api/onboarding/rule-packs': {
      packs: [
        { id: 'flutter', name: 'Flutter', description: 'Widget & state guidelines', files: ['flutter.md'] },
      ],
    },
    ...overrides,
  }
}

function decodeHtmlEntities(str) {
  return str
    .replace(/&nbsp;/g, ' ')
    .replace(/&amp;/g, '&')
    .replace(/&lt;/g, '<')
    .replace(/&gt;/g, '>')
    .replace(/&quot;/g, '"')
    .replace(/&#x27;|&#39;|&apos;/g, "'")
    .replace(/&#(\d+);/g, (_, n) => String.fromCharCode(Number(n)))
    .replace(/&#x([0-9a-fA-F]+);/g, (_, h) => String.fromCharCode(parseInt(h, 16)))
}

function extractVisibleAndAccessibleStrings(html) {
  const cleaned = html
    .replace(/<script\b[^>]*>[\s\S]*?<\/script>/gi, ' ')
    .replace(/<style\b[^>]*>[\s\S]*?<\/style>/gi, ' ')
    .replace(/<svg\b[^>]*>[\s\S]*?<\/svg>/gi, ' ')

  const chunks = []
  // Extract UI attributes: placeholder, aria-label, title
  const attrRe = /\b(?:placeholder|aria-label|title)="([^"]*)"/gi
  let m
  while ((m = attrRe.exec(cleaned)) !== null) {
    const val = decodeHtmlEntities(m[1]).trim()
    if (val) chunks.push(val)
  }

  // Extract visible inner text
  const textOnly = decodeHtmlEntities(cleaned.replace(/<[^>]+>/g, ' '))
    .replace(/\s+/g, ' ')
    .trim()
  if (textOnly) chunks.push(textOnly)
  return chunks.join(' | ')
}

// Allowed non-UI literals (e.g., native language name in language selector)
const ALLOWLIST_PATTERNS = [
  /Usar el panel en español/g,
  /\bEspañol\b/g,
  /«Español»/g,
  /\bES\s*·\s*Español\b/g,
]

// Spanish diacritics and inverted punctuation never belong in English UI chrome
const SPANISH_CHARS_RE = /[¿¡áéíóúÁÉÍÓÚñÑüÜ]/

// Unaccented Spanish UI vocabulary (carefully chosen to avoid English cognates)
const SPANISH_WORDS_RE = new RegExp(
  '\\b(?:' +
    [
      'ajustes', 'tablero', 'tareas', 'tarea', 'agentes', 'agente',
      'proyecto', 'proyectos', 'guardar', 'guardando', 'cancelar',
      'eliminar', 'eliminando', 'editar', 'cerrar', 'buscar',
      'filtros', 'filtro', 'todos', 'todas', 'ninguno', 'ninguna',
      'nuevo', 'nueva', 'nuevos', 'nuevas', 'crear', 'creando',
      'copiar', 'copiado', 'ejecutar', 'ejecutando', 'instalar', 'instalando',
      'retirar', 'retirando', 'pendiente', 'pendientes', 'completada', 'completadas',
      'artefactos', 'artefacto', 'habilidades', 'habilidad', 'conectores', 'conector',
      'repositorio', 'papelera', 'copias', 'copia', 'acciones', 'reglas', 'regla',
      'asistente', 'mensajes', 'mensaje', 'enviar', 'enviando',
      'conectado', 'desconectado', 'activo', 'activos', 'inactivo', 'inactivos',
      'volver', 'siguiente', 'anterior', 'omitir', 'terminar', 'finalizar',
      'probar', 'probando', 'recargar', 'actualizar', 'actualizando',
      'abrir', 'abierto', 'abierta', 'cerrado', 'cerrada',
      'habilitar', 'deshabilitar', 'restaurar', 'vaciar', 'limpiar',
      'descargar', 'subir', 'publicar', 'publicando', 'sincronizar',
      'confirmar', 'aceptar', 'rechazar', 'bloquear', 'bloqueado', 'bloqueada',
      'reintentar', 'detalles', 'detalle', 'resumen', 'historial', 'actividad',
      'estado', 'prioridad', 'etiquetas', 'etiqueta', 'carpeta', 'carpetas',
      'archivo', 'archivos', 'nombre', 'idioma', 'tema', 'oscuro', 'claro',
      'notificaciones', 'entrega', 'ejemplo', 'ejemplos', 'ayuda',
      'disponible', 'indisponible', 'servidor', 'servidores',
      'herramientas', 'herramienta', 'nodos', 'nodo', 'enlaces', 'enlace',
      'ramas', 'rama', 'cambios', 'cambio', 'origen', 'destino',
      'reporte', 'mensual', 'horas', 'semana', 'meses', 'hoy', 'ayer', 'ahora',
      'cargando', 'esperando', 'conectando', 'reconectando',
      'usuario', 'usuarios', 'cuenta', 'cuentas', 'clave', 'claves',
      'pantalla', 'ventana', 'arrastra', 'doble', 'clic', 'panel\\s+lateral',
      'sin\\s+datos', 'sin\\s+tareas', 'sin\\s+agentes', 'sin\\s+mensajes',
      'sin\\s+cambios', 'sin\\s+resultados', 'sin\\s+copias', 'sin\\s+elementos',
      'sin\\s+proyecto', 'sin\\s+asignar', 'sin\\s+etiquetas', 'sin\\s+archivos',
      'hace\\s+\\d+', 'hace\\s+un', 'ver\\s+todo', 'ver\\s+mas',
      'elige', 'selecciona', 'escribe', 'anadir', 'quitar', 'borrar',
      'puedes', 'debes', 'necesitas', 'quieres', 'donde', 'cuando', 'porque',
      'tambien', 'ademas', 'aunque', 'mientras', 'despues', 'antes',
      'primero', 'ultimo', 'ultimas', 'ultimos', 'cada', 'solo', 'aqui', 'alli',
    ].join('|') +
    ')\\b',
  'i',
)

function findSpanishLeaks(text) {
  let scrubbed = text
  for (const rx of ALLOWLIST_PATTERNS) scrubbed = scrubbed.replace(rx, ' ')

  const leaks = []
  const charMatch = scrubbed.match(new RegExp(`.{0,24}${SPANISH_CHARS_RE.source}.{0,24}`, 'g'))
  if (charMatch) {
    for (const snippet of charMatch.slice(0, 6)) leaks.push(`Spanish diacritic/punct: "${snippet.trim()}"`)
  }
  const wordRe = new RegExp(`.{0,20}(?:${SPANISH_WORDS_RE.source}).{0,20}`, 'gi')
  let m
  while ((m = wordRe.exec(scrubbed)) !== null && leaks.length < 10) {
    leaks.push(`Spanish word: "${m[0].trim()}"`)
  }
  return leaks
}

function renderWithProviders(element, { language = 'en', mockData } = {}) {
  const { SettingsProvider } = mods.settings
  const { LiveProvider, ToastProvider } = mods.live
  const { ConfirmProvider } = mods.confirm
  mods.i18n.setCurrentLang(language)
  const tree = React.createElement(
    SettingsProvider,
    {
      initialSettings: {
        language,
        onboarding_completed: true,
        compact: false,
        desktop_notifications: false,
        default_report_hours: 160,
        default_agent: 'Claude Code',
      },
    },
    React.createElement(
      ToastProvider,
      null,
      React.createElement(
        LiveProvider,
        { mockData: mockData ?? buildMockData() },
        React.createElement(ConfirmProvider, null, element),
      ),
    ),
  )
  return renderToStaticMarkup(tree)
}

before(async () => {
  vite = await createServer({
    root: frontendRoot,
    server: { middlewareMode: true },
    appType: 'custom',
    logLevel: 'silent',
    optimizeDeps: { noDiscovery: true },
  })
  const load = (p) => vite.ssrLoadModule(p)
  mods = {
    i18n: await load('/src/core/i18n.js'),
    settings: await load('/src/core/settings.jsx'),
    live: await load('/src/core/live.jsx'),
    confirm: await load('/src/shared/components/Confirm.jsx'),
    pair: await load('/src/shared/components/PairBrowser.jsx'),
    app: await load('/src/app/App.jsx'),
    dashboard: await load('/src/pages/DashboardPage.jsx'),
    tasks: await load('/src/pages/TasksPage.jsx'),
    agents: await load('/src/pages/AgentsPage.jsx'),
    repo: await load('/src/pages/RepoPage.jsx'),
    docs: await load('/src/pages/DocsPage.jsx'),
    artifacts: await load('/src/pages/ArtifactsPage.jsx'),
    skills: await load('/src/pages/SkillsPage.jsx'),
    mcps: await load('/src/pages/McpsPage.jsx'),
    network: await load('/src/pages/NetworkPage.jsx'),
    actions: await load('/src/pages/ActionsPage.jsx'),
    settingsView: await load('/src/pages/SettingsPage.jsx'),
    onboarding: await load('/src/pages/OnboardingWizard.jsx'),
    palette: await load('/src/shared/components/Palette.jsx'),
    agentModals: await load('/src/features/agents/components/AgentModals.jsx'),
    connectorModal: await load('/src/features/integrations/components/ConnectorModal.jsx'),
    egressFields: await load('/src/features/integrations/components/EgressFields.jsx'),
    egressUtils: await load('/src/features/integrations/utils/egress.js'),
    taskForm: await load('/src/features/kanban/components/TaskForm.jsx'),
    artifactEditor: await load('/src/features/artifacts/components/ArtifactEditor.jsx'),
    basecampModal: await load('/src/features/artifacts/components/BasecampModal.jsx'),
    mcpForm: await load('/src/features/integrations/components/McpForm.jsx'),
    moduleTemplates: await load('/src/features/rules-skills/components/ModuleTemplates.jsx'),
    graphForms: await load('/src/features/memory-graph/components/GraphForms.jsx'),
    enterpriseGraph: await load('/src/features/memory-graph/components/EnterpriseMemoryGraph.jsx'),
    contextPreviewModal: await load('/src/features/memory-graph/components/ContextPreviewModal.jsx'),
    chat: await load('/src/features/task-chat/components/Chat.jsx'),
    markdown: await load('/src/shared/components/Markdown.jsx'),
    shared: await load('/src/shared/components/Shared.jsx'),
  }
})

after(async () => {
  await vite?.close()
})

describe('English UI coverage across all views and components', () => {
  const cases = () => [
    ['Shell (sidebar & header)', () => React.createElement(mods.app.Shell)],
    ['Dashboard (populated)', () => React.createElement(mods.dashboard.default, { project: 'all', projects: PROJECTS, byId: BY_ID, go: noop, setCrumb: noop })],
    ['Dashboard (empty)', () => React.createElement(mods.dashboard.default, { project: 'all', projects: [], byId: {}, go: noop, setCrumb: noop }), buildMockData({ '/api/projects': [], '/api/tasks': [], '/api/dashboard': { kpis: { active: 0, total: 0, columns: { planning: 0, implementation: 0, testing: 0, done: 0 }, failing: [], uc_done: 0, uc_total: 0, oldest_open: null }, projects: [], attention: [], events: [], history: { weeks: [] } } })],
    ...['plan', 'files', 'commits', 'tests', 'chat', 'activity'].map((tab) => [
      `Tasks (board + drawer:${tab})`,
      () => React.createElement(mods.tasks.default, { project: 'all', projects: PROJECTS, byId: BY_ID, configuredAgents: AGENTS_LIST, arg: `1:${tab}`, go: noop, setCrumb: noop }),
    ]),
    ['Tasks (empty)', () => React.createElement(mods.tasks.default, { project: 'all', projects: PROJECTS, byId: BY_ID, configuredAgents: AGENTS_LIST, arg: '', go: noop, setCrumb: noop }), buildMockData({ '/api/tasks': [] })],
    ['Agents (list + chat)', () => React.createElement(mods.agents.default, { byId: BY_ID, go: noop, arg: 'Claude Code', setCrumb: noop })],
    ['Repo', () => React.createElement(mods.repo.default, { project: 'demo', projects: PROJECTS, byId: BY_ID, go: noop, setCrumb: noop })],
    ['Docs', () => React.createElement(mods.docs.default, { project: 'demo', projects: PROJECTS, arg: 'ORCHESTRATOR.md', go: noop, setCrumb: noop })],
    ['Artifacts', () => React.createElement(mods.artifacts.default, { project: 'all', projects: PROJECTS, byId: BY_ID, arg: 'demo/report.md', go: noop, setCrumb: noop })],
    ['Skills', () => React.createElement(mods.skills.default, { arg: 'code-review', go: noop, setCrumb: noop })],
    ['Mcps', () => React.createElement(mods.mcps.default, { projects: PROJECTS, configuredAgents: AGENTS_LIST, arg: '', setCrumb: noop })],
    ['Mcps (expanded HTTP MCP)', () => React.createElement(mods.mcps.default, { projects: PROJECTS, configuredAgents: AGENTS_LIST, arg: 'spec2ship-memory-graph', setCrumb: noop }), buildMockData({
      '/api/mcps': {
        servers: [
          { id: 'spec2ship-memory-graph', name: 'Spec2Ship Memory Graph', type: 'http', url: 'http://127.0.0.1:8000/api/mcp', clients: ['Claude Code'], status: 'ok', status_detail: 'ready', description: 'Neural memory graph MCP' },
        ],
      },
    })],
    ['Mcps (empty)', () => React.createElement(mods.mcps.default, { projects: PROJECTS, arg: '', setCrumb: noop }), buildMockData({ '/api/mcps': { servers: [] } })],
    ['Network (graph + inspector)', () => React.createElement(mods.network.default, { project: 'all', projects: PROJECTS, byId: BY_ID, arg: 'uc:demo:login', go: noop, setCrumb: noop })],
    ['EnterpriseMemoryGraph (recalculating context)', () => React.createElement(mods.enterpriseGraph.EnterpriseMemoryGraph, { project: 'all', projects: PROJECTS, recalculatingContext: true, onOpenContext: noop, onSwitchMode: noop })],
    ['ContextPreviewModal', () => React.createElement(mods.contextPreviewModal.ContextPreviewModal, { projects: PROJECTS, initialProject: 'demo', onClose: noop, onSelectNode: noop, onRecalculate: noop })],
    ['Actions', () => React.createElement(mods.actions.default, { projects: PROJECTS, project: 'demo', go: noop, setCrumb: noop })],
    ...['general', 'agents', 'configure-agents', 'integrations', 'report', 'system', 'trash', 'backup'].map((tab) => [
      `Settings (${tab})`,
      () => React.createElement(mods.settingsView.default, { allProjects: PROJECTS, setCrumb: noop, openOnboarding: noop, theme: 'dark', setTheme: noop, arg: tab, go: noop }),
    ]),
    ...[0, 1, 2, 3, 4, 5].map((step) => [
      `Onboarding (step ${step})`,
      () => React.createElement(mods.onboarding.default, { onClose: noop, projects: PROJECTS, go: noop, initialStep: step }),
    ]),
    ['Palette', () => React.createElement(mods.palette.default, { onClose: noop, go: noop, byId: BY_ID })],
    ['AgentModal (edit Claude Code)', () => React.createElement(mods.agentModals.AgentModal, { agent: AGENTS_LIST[0], existingNames: ['Claude Code'], onClose: noop, onSaved: noop, onOpenHook: noop })],
    ['AgentModal (new Cursor preset)', () => React.createElement(mods.agentModals.AgentModal, { preset: mods.shared.AGENT_PRESETS.find((p) => p.id === 'cursor'), existingNames: ['Claude Code'], onClose: noop, onSaved: noop, onOpenHook: noop })],
    ['HookPreviewModal (install)', () => React.createElement(mods.agentModals.HookPreviewModal, {
      agentName: 'Claude Code',
      action: 'install',
      onClose: noop,
      onApplied: noop,
      initialPlan: { agent: 'Claude Code', delivery: 'claude-hook', target: '/Users/dev/.claude/settings.json', already_installed: false, diff: '+ "UserPromptSubmit": [...] ' },
    })],
    ['HookPreviewModal (uninstall)', () => React.createElement(mods.agentModals.HookPreviewModal, {
      agentName: 'Claude Code',
      action: 'uninstall',
      onClose: noop,
      onApplied: noop,
      initialPlan: { agent: 'Claude Code', delivery: 'claude-hook', target: '/Users/dev/.claude/settings.json', already_installed: true, diff: '- "UserPromptSubmit": [...] ' },
    })],
    ['ConnectorModal', () => React.createElement(mods.connectorModal.default, { item: SAMPLE_INTEGRATIONS[0], onClose: noop, onSaved: noop })],
    // S2S-126: ruta de salida de una conexión de GitLab (proxy Digest por la Ethernet)
    ['ConnectorModal (GitLab, proxy route)', () => React.createElement(mods.connectorModal.default, {
      item: {
        id: 'gitlab-corp', provider: 'gitlab', name: 'Company GitLab', primary: false, url: 'https://gitlab.corp.test',
        url_example: 'https://gitlab.com', fields: ['name', 'url', 'token'], configured: true, store: 'keyring', keys: [],
        egress: { mode: 'proxy', proxy: { host: 'proxy.corp', port: 8080, auth: 'digest', user: 'ana', via_interface: 'en7', has_password: true } },
      },
      onClose: noop, onSaved: noop,
    })],
    ['EgressFields (network down, VPN warning, failed test)', () => React.createElement(mods.egressFields.default, {
      value: mods.egressUtils.routeForm({ mode: 'interface', interface: 'en7' }),
      onChange: noop, onPassword: noop, password: '', onTest: noop,
      initialInterfaces: [
        { id: 'utun4', label: 'VPN (utun4)', kind: 'vpn', up: true, ipv4: ['10.8.0.2'], ipv6: [] },
        { id: 'en7', label: 'Ethernet', kind: 'ethernet', up: false, ipv4: [], ipv6: [] },
      ],
      errors: { interface: 'Network “wlan9” is not on this computer (VPN disconnected?)' },
      testResult: { ok: false, stage: 'route', code: 'interface-down', host: 'gitlab.corp.test', port: 443, error: 'Connection “Company GitLab”, route network en7: that network is down' },
    })],
    ['EgressFields (route OK)', () => React.createElement(mods.egressFields.default, {
      value: mods.egressUtils.routeForm({ mode: 'proxy', proxy: { host: 'proxy.corp', port: 3128, auth: 'none' } }),
      onChange: noop, onPassword: noop, password: '', onTest: noop, initialInterfaces: [],
      testResult: { ok: true, stage: 'route', host: 'gitlab.corp.test', port: 443, latency_ms: 12, local_ip: '10.0.0.4', proxy_auth: 'none', api: null },
    })],
    ['TaskForm (edit)', () => React.createElement(mods.taskForm.default, { task: SAMPLE_TASK, projects: PROJECTS, agentsList: ['Claude Code', 'Antigravity'], defaultProject: 'demo', onClose: noop, onSaved: noop, onDeleted: noop })],
    ['ArtifactEditor (edit)', () => React.createElement(mods.artifactEditor.default, { artifact: SAMPLE_ARTIFACT, projects: PROJECTS, defaultProject: 'demo', onClose: noop, onSaved: noop })],
    ['BasecampModal', () => React.createElement(mods.basecampModal.default, { artifact: SAMPLE_ARTIFACT, onClose: noop })],
    ['McpForm (edit)', () => React.createElement(mods.mcpForm.default, { server: { id: 'github', name: 'github', command: 'npx', args: ['-y', 'server'], enabled: true, scope: 'global', agents: ['Claude Code'], env: {} }, onClose: noop })],
    ['ModuleTemplates', () => React.createElement(mods.moduleTemplates.default, {
      templates: [{ id: 'flutter-clean', name: 'Flutter Clean Architecture', description: 'Scaffold a Clean Architecture feature', files: 15, analyzers: ['flutter'], variables: [{ name: 'name', label: 'Module name', example: 'wallet_history' }] }],
      projects: PROJECTS,
      dir: '/Users/dev/.ai-orchestrator/templates',
    })],
    ['NodeForm', () => React.createElement(mods.graphForms.NodeForm, { node: SAMPLE_NODES[1], projects: PROJECTS, defaultProject: 'demo', onClose: noop, onSaved: noop })],
    ['EdgeForm', () => React.createElement(mods.graphForms.EdgeForm, { source: SAMPLE_NODES[0], edge: SAMPLE_EDGES[0], nodes: SAMPLE_NODES, pOf: (n) => BY_ID[n?.project_id] ?? { short: n?.project_id ?? '' }, onClose: noop, onSaved: noop })],
    ['PairBrowser', () => React.createElement(mods.pair.PairBrowser, { onPaired: noop })],
    ['CustomActionModal', () => React.createElement(mods.actions.CustomActionModal, { action: null, projects: PROJECTS, onClose: noop, onSaved: noop })],
    ['RunActionModal (repo + params)', () => React.createElement(mods.actions.RunActionModal, {
      action: {
        id: 'repo:demo:deploy', name: 'deploy', source: 'repo', repo_project_id: 'demo', command: 'npm',
        args: ['run', 'deploy', '--', '--env', '{param:env}', '{param:dry}'],
        params: [
          { name: 'env', label: 'Environment', type: 'select', required: true, default: 'staging', options: ['staging', 'prod'] },
          { name: 'dry', label: 'Dry run', type: 'bool', default: false, flag: '--dry-run' },
        ],
        subdir: 'frontend', external: true,
      },
      projects: PROJECTS, defaultProject: 'demo', onClose: noop, onRun: noop,
    })],
    ['PresetsModal', () => React.createElement(mods.actions.PresetsModal, { projects: PROJECTS, defaultProject: 'demo', existingIds: new Set(), onClose: noop, onAdded: noop, onCustomize: noop })],
    ['ShareToRepoModal', () => React.createElement(mods.actions.ShareToRepoModal, { action: { id: 'build', name: 'build', project_id: 'demo' }, projects: PROJECTS, defaultProject: 'demo', onClose: noop, onShared: noop })],
    ['ImportExportModal', () => React.createElement(mods.actions.ImportExportModal, { actions: [], onClose: noop, onImported: noop })],
    ['Chat', () => React.createElement(mods.chat.default, {
      messages: [
        { id: 1, sender: 'Usuario', recipient: 'Claude Code', kind: 'comment', body: 'Run integration suite', created_at: new Date().toISOString(), read_at: new Date().toISOString(), read_by: 'Claude Code' },
        { id: 2, sender: 'Claude Code', recipient: 'Usuario', kind: 'answer', body: 'All green', created_at: new Date().toISOString(), read_at: new Date().toISOString(), read_by: 'Usuario' },
      ],
      onSend: noop,
      onEdit: noop,
      onDelete: noop,
      recipients: ['Claude Code', 'Antigravity'],
      defaultRecipient: 'Claude Code',
    })],
    ['Markdown (callouts + code)', () => React.createElement(mods.markdown.default, {
      source: '> [!NOTE]\n> Info\n\n> [!TIP]\n> Tip\n\n> [!IMPORTANT]\n> Key\n\n> [!WARNING]\n> Careful\n\n> [!CAUTION]\n> Danger\n\n```sh\necho ok\n```',
      onCopy: noop,
    })],
    ['ResultConsole', () => React.createElement(mods.shared.ResultConsole, {
      cmd: 'pytest -q',
      result: { ok: true, returncode: 0, stdout: '62 passed', stderr: '', duration_ms: 420 },
      running: false,
      onCopy: noop,
      onClose: noop,
    })],
  ]

  it('renders every view and component in English with zero Spanish UI text', () => {
    const failures = []
    for (const [name, factory, customMock] of cases()) {
      const html = renderWithProviders(factory(), { language: 'en', mockData: customMock })
      assert.ok(html.length > 0, `${name} rendered empty HTML`)
      const text = extractVisibleAndAccessibleStrings(html)
      const leaks = findSpanishLeaks(text)
      if (leaks.length > 0) {
        failures.push(`${name}:\n  - ${leaks.join('\n  - ')}`)
      }
    }
    assert.equal(
      failures.length,
      0,
      `Found Spanish UI text while language='en':\n\n${failures.join('\n\n')}`,
    )
  })

  it('includes the three required copy strings in ES and EN', () => {
    // 1. Retirar entrega automática
    const hookEs = extractVisibleAndAccessibleStrings(
      renderWithProviders(
        React.createElement(mods.agentModals.HookPreviewModal, {
          agentName: 'Claude Code',
          action: 'uninstall',
          onClose: noop,
          onApplied: noop,
          initialPlan: { agent: 'Claude Code', delivery: 'claude-hook', target: '/Users/dev/.claude/settings.json', already_installed: true, diff: '- hook' },
        }),
        { language: 'es' },
      ),
    )
    assert.match(hookEs, /Retirar entrega automática/)

    const hookEn = extractVisibleAndAccessibleStrings(
      renderWithProviders(
        React.createElement(mods.agentModals.HookPreviewModal, {
          agentName: 'Claude Code',
          action: 'uninstall',
          onClose: noop,
          onApplied: noop,
          initialPlan: { agent: 'Claude Code', delivery: 'claude-hook', target: '/Users/dev/.claude/settings.json', already_installed: true, diff: '- hook' },
        }),
        { language: 'en' },
      ),
    )
    assert.match(hookEn, /Remove automatic delivery/)

    // 2. Modal de agente en ES y EN (copy de comunicación actualizado)
    const customPreset = { id: 'custom', name: 'CustomBot', role: '', color: '#8B93A1', autoDelivery: null }
    const agentModalEs = extractVisibleAndAccessibleStrings(
      renderWithProviders(
        React.createElement(mods.agentModals.AgentModal, {
          preset: customPreset,
          existingNames: [],
          onClose: noop,
          onSaved: noop,
          onOpenHook: noop,
        }),
        { language: 'es' },
      ),
    )
    assert.match(agentModalEs, /¿Cómo se comunica con Spec2Ship\?/)
    assert.match(agentModalEs, /No recibe mensajes\. Solo aparece en el tablero y filtros\./)

    const agentModalEn = extractVisibleAndAccessibleStrings(
      renderWithProviders(
        React.createElement(mods.agentModals.AgentModal, {
          preset: customPreset,
          existingNames: [],
          onClose: noop,
          onSaved: noop,
          onOpenHook: noop,
        }),
        { language: 'en' },
      ),
    )
    assert.match(agentModalEn, /How does it communicate with Spec2Ship\?/)
    assert.match(agentModalEn, /Does not receive messages\. Only appears on the board and filters\./)

    // 3. Se hace una copia automática al día y se guardan las 14 últimas
    const backupEs = extractVisibleAndAccessibleStrings(
      renderWithProviders(
        React.createElement(mods.settingsView.default, {
          allProjects: PROJECTS,
          setCrumb: noop,
          openOnboarding: noop,
          theme: 'dark',
          setTheme: noop,
          arg: 'backup',
          go: noop,
        }),
        { language: 'es' },
      ),
    )
    assert.match(backupEs, /Se hace una copia automática al día y se guardan las 14 últimas/)

    const backupEn = extractVisibleAndAccessibleStrings(
      renderWithProviders(
        React.createElement(mods.settingsView.default, {
          allProjects: PROJECTS,
          setCrumb: noop,
          openOnboarding: noop,
          theme: 'dark',
          setTheme: noop,
          arg: 'backup',
          go: noop,
        }),
        { language: 'en' },
      ),
    )
    assert.match(backupEn, /An automatic backup is made once a day and the last 14 are kept/)
  })

  it('preserves user data verbatim without translating task titles or artifact content', () => {
    const spanishUserTask = { ...SAMPLE_TASK, id: 99, title: 'Revisar facturación mensual de clientes' }
    const html = renderWithProviders(
      React.createElement(mods.tasks.default, {
        project: 'all',
        projects: PROJECTS,
        byId: BY_ID,
        configuredAgents: AGENTS_LIST,
        arg: '',
        go: noop,
        setCrumb: noop,
      }),
      { language: 'en', mockData: buildMockData({ '/api/tasks': [spanishUserTask] }) },
    )
    assert.match(html, /Revisar facturación mensual de clientes/)
  })

  it('keeps the main production JS bundle under 500 KB when built', () => {
    const assetsDir = path.join(frontendRoot, 'dist', 'assets')
    if (!fs.existsSync(assetsDir)) return
    const entry = fs.readdirSync(assetsDir).find((f) => /^index-.*\.js$/.test(f))
    assert.ok(entry, 'Expected built dist/assets/index-*.js chunk')
    const size = fs.statSync(path.join(assetsDir, entry)).size
    assert.ok(size < 500 * 1024, `Main JS bundle ${entry} is ${(size / 1024).toFixed(1)} KB (expected < 500 KB)`)
  })
})
