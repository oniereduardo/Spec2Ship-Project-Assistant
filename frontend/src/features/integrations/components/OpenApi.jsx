import { useState } from 'react'
import { api } from '@/core/api'
import { useToast } from '@/core/live'
import { useT } from '@/core/i18n'
import { useConfirm } from '@/shared/components/Confirm'
import { Btn, Field, Modal, Seg, inputStyle } from '@/shared/components/Form'
import PathBrowseButton from '@/shared/components/PathBrowseButton'

/* Conector «Contrato OpenAPI → tareas»: formulario (con secretos que nunca vuelven del backend) y panel de
   análisis: vista previa de endpoints por etiqueta y creación de tareas con subtareas por capa. */

const list = (s) => [...new Set(String(s ?? '').split(/[,\n]/).map((x) => x.trim()).filter(Boolean))]
const lines = (s) => String(s ?? '').split('\n').map((x) => x.trim()).filter(Boolean)
const AGENTS = ['Claude Code', 'Antigravity', 'OpenCode']
const SECRET_LABELS = { token: 'Token', username: 'Usuario', password: 'Contraseña', client_id: 'Client ID', client_secret: 'Client secret' }

function secretsFor(kind, mode) {
  if (kind === 'wso2') return ['username', 'password', 'client_id', 'client_secret']
  if (kind !== 'url') return []
  return { bearer: ['token'], basic: ['username', 'password'], client_credentials: ['client_id', 'client_secret'] }[mode] ?? []
}

export const sourceOf = (s) => {
  const src = s.source ?? {}
  if (src.kind === 'file') return src.file || '—'
  if (src.kind === 'wso2') return `WSO2 ${s.wso2?.am_url ?? ''}${s.wso2?.api_id ? ` · ${s.wso2.api_id.slice(0, 8)}…` : ''}`
  return src.url || '—'
}

export function OpenApiForm({ server, projects, agents = [], onClose }) {
  const { L } = useT()
  const toast = useToast()
  const editing = !!server
  const s = server ?? {}
  const [f, setF] = useState({
    name: s.name ?? '', description: s.description ?? '', project_id: s.project_id ?? '',
    kind: s.source?.kind ?? 'url', url: s.source?.url ?? '', file: s.source?.file ?? '', verify_tls: s.source?.verify_tls ?? true,
    mode: s.auth?.mode ?? 'none', token_url: s.auth?.token_url ?? '', scope: s.auth?.scope ?? '',
    am_url: s.wso2?.am_url ?? '', is_url: s.wso2?.is_url ?? '', token_path: s.wso2?.token_path ?? '/oauth2/token', api_id: s.wso2?.api_id ?? '',
    w_scope: s.wso2?.scope ?? 'openid apim:subscribe apim:api_view profile email', environment: s.wso2?.environment ?? 'Default',
    dirs: (s.scan?.dirs ?? []).join(', '), strip: (s.scan?.strip_prefixes ?? []).join(', '), ignore: (s.scan?.ignore ?? []).join('\n'),
    agent: s.plan?.agent ?? '', priority: s.plan?.priority ?? 'medium',
    subtasks: (s.plan?.subtasks ?? []).map((x) => (x.agent ? `${x.title} | ${x.agent}` : x.title)).join('\n'),
  })
  const [sec, setSec] = useState({})
  const [clear, setClear] = useState([])
  const [busy, setBusy] = useState(false)
  const set = (k) => (v) => setF((o) => ({ ...o, [k]: v?.target ? (v.target.type === 'checkbox' ? v.target.checked : v.target.value) : v }))
  const stored = s.secrets ?? {}
  const fields = secretsFor(f.kind, f.mode)

  const save = async (e) => {
    e?.preventDefault()
    if (!f.project_id) { toast(L('Elige el proyecto', 'Choose the project'), '', true); return }
    const body = {
      name: f.name.trim() || undefined, description: f.description, project_id: f.project_id,
      source: { kind: f.kind, url: f.url.trim(), file: f.file.trim(), verify_tls: !!f.verify_tls },
      auth: { mode: f.kind === 'url' ? f.mode : 'none', token_url: f.token_url.trim(), scope: f.scope.trim() },
      wso2: { am_url: f.am_url.trim(), is_url: f.is_url.trim(), token_path: f.token_path.trim() || '/oauth2/token', api_id: f.api_id.trim(),
        scope: f.w_scope.trim(), fallback_scope: s.wso2?.fallback_scope ?? 'openid profile email', environment: f.environment.trim() || 'Default' },
      scan: { dirs: list(f.dirs), strip_prefixes: list(f.strip), ignore: lines(f.ignore) },
      plan: { agent: f.agent.trim(), priority: f.priority,
        subtasks: lines(f.subtasks).map((l) => { const [title, agent] = l.split('|').map((x) => x.trim()); return { title, agent: agent ?? '' } }) },
      secrets: Object.fromEntries(Object.entries(sec).filter(([k, v]) => v && fields.includes(k))),
      clear_secrets: clear,
    }
    setBusy(true)
    try {
      if (editing) await api.put(`/api/openapi/${s.id}`, body)
      else await api.post('/api/openapi', body)
      toast(editing ? L('Conector guardado', 'Connector saved') : L('Conector añadido', 'Connector added'), L('credenciales en el llavero del sistema', 'credentials in the system keychain'))
      onClose()
    } catch (e2) { toast(L('No se pudo guardar', 'Could not save'), e2.message, true) } finally { setBusy(false) }
  }

  const grid2 = { display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(220px, 1fr))', gap: 10 }
  return (
    <Modal title={editing ? L(`Editar ${s.name}`, `Edit ${s.name}`) : L('Nuevo contrato OpenAPI', 'New OpenAPI contract')} kicker={L('Contrato OpenAPI → tareas', 'OpenAPI contract → tasks')} onClose={onClose} width={680}
      footer={<>
        <span className="mono" style={{ fontSize: 10.5, color: 'var(--muted)' }}>{L('Las credenciales van al llavero y no se vuelven a mostrar', 'Credentials go to the keychain and are never shown again')}</span>
        <span style={{ marginLeft: 'auto' }} />
        <Btn type="button" onClick={onClose}>{L('Cancelar', 'Cancel')}</Btn>
        <Btn primary type="submit" form="openapi-form" loading={busy}>{editing ? L('Guardar', 'Save') : L('Añadir', 'Add')}</Btn>
      </>}>
      <form id="openapi-form" onSubmit={save} style={{ display: 'flex', flexDirection: 'column', gap: 12 }}>
        <div style={grid2}>
          <Field label={L('Proyecto', 'Project')}>
            <select value={f.project_id} onChange={set('project_id')} style={inputStyle}>
              <option value="">{L('elige…', 'choose…')}</option>
              {projects.map((p) => <option key={p.id} value={p.id}>{p.short ?? p.name ?? p.id}</option>)}
            </select>
          </Field>
          <Field label={L('Nombre', 'Name')} hint={L('opcional', 'optional')}><input value={f.name} onChange={set('name')} placeholder={L('Contrato OpenAPI · proyecto', 'OpenAPI contract · project')} style={inputStyle} /></Field>
        </div>
        <Field group label={L('Origen del contrato', 'Contract source')}>
          <Seg label={L('Origen', 'Source')} value={f.kind} onChange={set('kind')} options={[['url', 'URL'], ['file', L('Archivo', 'File')], ['wso2', 'WSO2 API Manager']]} />
        </Field>
        {f.kind === 'url' && <>
          <Field label="URL" hint={L('p. ej. http://localhost:8080/v3/api-docs (springdoc) o /swagger.json', 'e.g. http://localhost:8080/v3/api-docs (springdoc) or /swagger.json')}><input className="mono" value={f.url} onChange={set('url')} style={inputStyle} /></Field>
          <Field group label={L('Autenticación', 'Authentication')}>
            <Seg label={L('Autenticación', 'Authentication')} value={f.mode} onChange={set('mode')} options={[['none', L('Ninguna', 'None')], ['bearer', 'Bearer'], ['basic', 'Basic'], ['client_credentials', 'Client credentials']]} />
          </Field>
          {f.mode === 'client_credentials' && <div style={grid2}>
            <Field label={L('URL del token', 'Token URL')}><input className="mono" value={f.token_url} onChange={set('token_url')} style={inputStyle} /></Field>
            <Field label="Scope" hint={L('opcional', 'optional')}><input className="mono" value={f.scope} onChange={set('scope')} style={inputStyle} /></Field>
          </div>}
        </>}
        {f.kind === 'file' && (
          <Field label={L('Archivo', 'File')} hint={L('ruta absoluta o relativa al proyecto; JSON o YAML', 'absolute or project-relative path; JSON or YAML')}>
            <div style={{ display: 'flex', gap: 6 }}>
              <input className="mono" value={f.file} onChange={set('file')} placeholder="docs/openapi.json" style={{ ...inputStyle, flex: 1 }} />
              <PathBrowseButton
                mode="file"
                value={f.file}
                projectId={f.project_id}
                relativeToProject={!!f.project_id}
                extensions={['json', 'yaml', 'yml']}
                onSelect={(selected) => set('file')(selected)}
                title={L('Selecciona el archivo OpenAPI / Swagger', 'Select OpenAPI / Swagger file')}
              />
            </div>
          </Field>
        )}
        {f.kind === 'wso2' && <>
          <div style={grid2}>
            <Field label="API Manager" hint="https://am…"><input className="mono" value={f.am_url} onChange={set('am_url')} style={inputStyle} /></Field>
            <Field label="Identity Server" hint={L('opcional; si no, el API Manager', 'optional; defaults to the API Manager')}><input className="mono" value={f.is_url} onChange={set('is_url')} style={inputStyle} /></Field>
            <Field label="API id"><input className="mono" value={f.api_id} onChange={set('api_id')} style={inputStyle} /></Field>
            <Field label={L('Ruta del token', 'Token path')}><input className="mono" value={f.token_path} onChange={set('token_path')} style={inputStyle} /></Field>
          </div>
          <div style={grid2}>
            <Field label="Scope"><input className="mono" value={f.w_scope} onChange={set('w_scope')} style={inputStyle} /></Field>
            <Field label={L('Entorno', 'Environment')}><input className="mono" value={f.environment} onChange={set('environment')} style={inputStyle} /></Field>
          </div>
          <Field label="URL" hint={L('opcional: enlace directo de descarga del DevPortal', 'optional: direct DevPortal download link')}><input className="mono" value={f.url} onChange={set('url')} style={inputStyle} /></Field>
        </>}
        {f.kind !== 'file' && (
          <label style={{ display: 'flex', gap: 8, alignItems: 'center', fontSize: 12 }}>
            <input type="checkbox" checked={!f.verify_tls} onChange={(e) => setF((o) => ({ ...o, verify_tls: !e.target.checked }))} />
            {L('No verificar el certificado TLS (solo servidores de desarrollo con certificado propio)', 'Skip TLS certificate verification (development servers with self-signed certificates only)')}
          </label>
        )}
        {fields.length > 0 && (
          <div style={grid2}>
            {fields.map((k) => (
              <Field key={k} label={L(SECRET_LABELS[k], SECRET_LABELS[k].replace('Usuario', 'User').replace('Contraseña', 'Password'))}
                hint={stored[k] && !clear.includes(k) ? <span>{L('guardado en el llavero', 'stored in the keychain')} · <button type="button" className="hv" onClick={() => setClear((c) => [...c, k])} style={{ color: '#F05252', fontSize: 11.5 }}>{L('quitar', 'remove')}</button></span> : clear.includes(k) ? L('se quitará al guardar', 'will be removed on save') : null}>
                <input type={k === 'username' || k === 'client_id' ? 'text' : 'password'} autoComplete="off" className="mono" value={sec[k] ?? ''}
                  onChange={(e) => { setSec((o) => ({ ...o, [k]: e.target.value })); setClear((c) => c.filter((x) => x !== k)) }}
                  placeholder={stored[k] ? '••••••••  ' + L('(sin cambios)', '(unchanged)') : ''} style={inputStyle} />
              </Field>
            ))}
          </div>
        )}
        <div style={grid2}>
          <Field label={L('Carpetas a revisar', 'Folders to scan')} hint={L('relativas al proyecto, separadas por comas; vacío = las del analizador', 'project-relative, comma-separated; empty = analyzer folders')}><input className="mono" value={f.dirs} onChange={set('dirs')} placeholder="frontend/src" style={inputStyle} /></Field>
          <Field label={L('Prefijos a quitar', 'Prefixes to strip')} hint={L('además de /api/vN y la ruta del servidor', 'besides /api/vN and the server path')}><input className="mono" value={f.strip} onChange={set('strip')} placeholder="/gateway/v1" style={inputStyle} /></Field>
        </div>
        <Field label={L('Ignorar', 'Ignore')} hint={L('una expresión regular por línea sobre «MÉTODO /ruta»', 'one regular expression per line over “METHOD /path”')}><textarea rows={2} className="mono" value={f.ignore} onChange={set('ignore')} placeholder={'^GET /actuator\n/health$'} style={{ ...inputStyle, resize: 'vertical' }} /></Field>
        <div style={grid2}>
          <Field label={L('Agente de la tarea', 'Task agent')} hint={L('opcional', 'optional')}>
            <select value={f.agent} onChange={set('agent')} style={inputStyle}>
              <option value="">{L('Sin asignar', 'Unassigned')}</option>
              {[...new Set([...(agents.length ? agents : AGENTS), f.agent].filter(Boolean))].map((a) => <option key={a} value={a}>{a}</option>)}
            </select>
          </Field>
          <Field group label={L('Prioridad', 'Priority')}><Seg label={L('Prioridad', 'Priority')} value={f.priority} onChange={set('priority')} options={[['low', L('Baja', 'Low')], ['medium', L('Media', 'Medium')], ['high', L('Alta', 'High')]]} /></Field>
        </div>
        <Field label={L('Subtareas por capa', 'Subtasks per layer')} hint={L('una por línea: «Título | Agente»; usa {tag}, {endpoints} y {n}. Vacío = modelos, cliente de API, lógica, interfaz y pruebas', 'one per line: “Title | Agent”; use {tag}, {endpoints} and {n}. Empty = models, API client, logic, UI and tests')}>
          <textarea rows={4} className="mono" value={f.subtasks} onChange={set('subtasks')} placeholder={'Modelos y DTO de {tag} | Claude Code\nCliente de API: {endpoints}\nInterfaz de {tag} | Antigravity\nPruebas de {tag} | OpenCode'} style={{ ...inputStyle, resize: 'vertical' }} />
        </Field>
      </form>
    </Modal>
  )
}

const STATE = {
  missing: ['pendiente', 'missing', '#D29922'], implemented: ['implementado', 'implemented', '#2FB67C'],
  planned: ['planificado', 'planned', '#7C7CF0'], ignored: ['ignorado', 'ignored', '#8B93A1'],
}

export function OpenApiPanel({ server, go }) {
  const { L } = useT()
  const toast = useToast()
  const confirm = useConfirm()
  const [busy, setBusy] = useState(null)
  const [pv, setPv] = useState(null)
  const [err, setErr] = useState('')
  const [pick, setPick] = useState(null)
  const [done, setDone] = useState(null)
  const [dcr, setDcr] = useState(false)
  const [showLog, setShowLog] = useState(false)
  const wso2 = server.source?.kind === 'wso2'
  const last = server.last_run

  const analyze = async () => {
    setBusy('preview'); setErr(''); setDone(null)
    try {
      const r = await api.post(`/api/openapi/${server.id}/preview`, { allow_dcr: dcr })
      setPv(r)
      setPick(new Set(r.groups.filter((g) => g.missing > 0).map((g) => g.tag)))
    } catch (e) { setErr(e.message); setPv(null) } finally { setBusy(null) }
  }
  const tags = pv ? pv.groups.filter((g) => g.missing > 0 && pick?.has(g.tag)) : []
  const nEndpoints = tags.reduce((n, g) => n + g.missing, 0)
  const apply = async () => {
    const ok = await confirm({
      title: L(`Crear ${tags.length} tarea${tags.length === 1 ? '' : 's'} en ${server.project_id}`, `Create ${tags.length} task${tags.length === 1 ? '' : 's'} in ${server.project_id}`),
      detail: L(`Una tarea por etiqueta (${nEndpoints} endpoints), con sus subtareas por capa. Los endpoints quedan registrados para no planificarlos dos veces.`, `One task per tag (${nEndpoints} endpoints), with subtasks per layer. Endpoints are recorded so they are never planned twice.`),
      command: tags.map((g) => g.tag).join(', '),
    })
    if (!ok) return
    setBusy('apply')
    try {
      const r = await api.post(`/api/openapi/${server.id}/apply`, { tags: tags.map((g) => g.tag) })
      setDone(r)
      toast(L(`${r.created.length} tareas creadas`, `${r.created.length} tasks created`), r.created.map((t) => t.code).join(', '))
      setPv(null)
    } catch (e) { toast(L('No se pudieron crear las tareas', 'Could not create tasks'), e.message, true) } finally { setBusy(null) }
  }
  const toggle = (tag) => setPick((p) => { const n = new Set(p); n.has(tag) ? n.delete(tag) : n.add(tag); return n })

  const chip = (state, extra) => { const [es, en, c] = STATE[state]; return <span className="mono" style={{ fontSize: 10.5, padding: '1px 6px', borderRadius: 4, color: c, border: `1px solid ${c}55`, whiteSpace: 'nowrap' }}>{L(es, en)}{extra ? ` · ${extra}` : ''}</span> }
  const counts = pv?.counts ?? last?.counts
  return (
    <div style={{ border: '1px solid var(--line)', borderRadius: 9, background: 'var(--bg)', padding: 12, display: 'flex', flexDirection: 'column', gap: 10 }}>
      <div style={{ display: 'flex', gap: 10, alignItems: 'center', flexWrap: 'wrap' }}>
        <Btn primary type="button" onClick={analyze} disabled={!!busy} loading={busy === 'preview'}>{L('Analizar contrato', 'Analyze contract')}</Btn>
        {wso2 && (
          <label style={{ display: 'flex', alignItems: 'center', gap: 6, fontSize: 12, color: dcr ? '#D29922' : 'var(--muted)' }} title={L('Solo si no hay uno guardado; queda en el llavero para las siguientes ejecuciones', 'Only if none is stored; it is kept in the keychain for later runs')}>
            <input type="checkbox" checked={dcr} onChange={(e) => setDcr(e.target.checked)} style={{ accentColor: '#D29922' }} />
            {L('Permitir registrar un cliente en WSO2 (DCR)', 'Allow registering a client in WSO2 (DCR)')}
          </label>
        )}
        {counts && (
          <span className="mono" style={{ marginLeft: 'auto', fontSize: 11.5, color: 'var(--muted)' }}>
            {(pv ?? last).api?.title} · {counts.total} endpoints · <span style={{ color: STATE.implemented[2] }}>{counts.implemented} {L('implementados', 'implemented')}</span> · <span style={{ color: STATE.planned[2] }}>{counts.planned} {L('planificados', 'planned')}</span> · <span style={{ color: STATE.missing[2] }}>{counts.missing} {L('pendientes', 'missing')}</span>
            {!pv && last?.at ? ` · ${L('último análisis', 'last run')} ${last.at.slice(0, 16).replace('T', ' ')}` : ''}
          </span>
        )}
      </div>
      {err && <div style={{ fontSize: 12.5, color: '#F05252' }}>{err}</div>}
      {done && (
        <div style={{ fontSize: 12.5, display: 'flex', gap: 8, flexWrap: 'wrap', alignItems: 'center' }}>
          {done.created.length ? <>
            <span style={{ color: '#2FB67C' }}>✓ {L('Tareas creadas:', 'Tasks created:')}</span>
            {done.created.map((t) => <button key={t.id} type="button" className="hv mono" onClick={() => go?.('tasks', String(t.id))} style={{ fontSize: 11, padding: '2px 7px', borderRadius: 5, border: '1px solid var(--line)', color: 'var(--acc)' }} title={t.title}>{t.code} ↗</button>)}
            {done.artifact && <button type="button" className="hv" onClick={() => go?.('artifacts', `${server.project_id}/${done.artifact}`)} style={{ fontSize: 11.5, color: 'var(--acc)' }}>{L('Ver informe ↗', 'View report ↗')}</button>}
          </> : <span style={{ color: 'var(--muted)' }}>{L('No había endpoints pendientes.', 'There were no missing endpoints.')}</span>}
        </div>
      )}
      {pv && <>
        <div className="mono" style={{ fontSize: 11, color: 'var(--muted)' }}>{L('Código revisado:', 'Scanned code:')} {pv.scanned.map((d) => d.split('/').slice(-2).join('/')).join(', ')} · {pv.code_paths} {L('rutas encontradas', 'paths found')}
          {pv.attempts?.length > 0 && <> · <button type="button" className="hv" onClick={() => setShowLog((x) => !x)} style={{ color: 'var(--acc)', fontSize: 11 }}>{showLog ? L('ocultar intentos', 'hide attempts') : L(`ver ${pv.attempts.length} intentos`, `show ${pv.attempts.length} attempts`)}</button></>}
        </div>
        {showLog && <pre className="mono" style={{ margin: 0, fontSize: 11, maxHeight: 160, overflow: 'auto', padding: 8, background: 'var(--elev)', borderRadius: 6 }}>{pv.attempts.join('\n')}</pre>}
        <div style={{ display: 'flex', flexDirection: 'column', gap: 6, maxHeight: 420, overflow: 'auto' }}>
          {pv.groups.map((g) => (
            <details key={g.tag} open={g.missing > 0 && pv.groups.length <= 6} style={{ border: '1px solid var(--line)', borderRadius: 7, padding: '6px 10px' }}>
              <summary style={{ cursor: 'pointer', display: 'flex', gap: 8, alignItems: 'center', fontSize: 12.5 }}>
                {g.missing > 0 && <input type="checkbox" checked={!!pick?.has(g.tag)} onChange={() => toggle(g.tag)} onClick={(e) => e.stopPropagation()} aria-label={L(`Planificar ${g.tag}`, `Plan ${g.tag}`)} />}
                <strong>{g.tag}</strong>
                <span className="mono" style={{ fontSize: 11, color: 'var(--muted)' }}>{g.endpoints.length} endpoints{g.missing ? ` · ${g.missing} ${L('pendientes', 'missing')}` : ''}</span>
              </summary>
              <div style={{ display: 'flex', flexDirection: 'column', gap: 3, marginTop: 6 }}>
                {g.endpoints.map((e) => (
                  <div key={e.signature} style={{ display: 'grid', gridTemplateColumns: 'minmax(0, 1.3fr) minmax(0, 1fr) auto', gap: 10, fontSize: 12, alignItems: 'center' }}>
                    <span className="mono trunc" title={e.signature} style={{ opacity: e.deprecated ? 0.6 : 1 }}>{e.signature}</span>
                    <span className="trunc" style={{ color: 'var(--muted)' }} title={e.summary}>{e.summary}</span>
                    {chip(e.state, e.task)}
                  </div>
                ))}
              </div>
            </details>
          ))}
        </div>
        <div style={{ display: 'flex', justifyContent: 'flex-end' }}>
          <Btn primary type="button" onClick={apply} disabled={!tags.length || !!busy} loading={busy === 'apply'}>
            {tags.length ? L(`Crear ${tags.length} tarea${tags.length === 1 ? '' : 's'} (${nEndpoints} endpoints)`, `Create ${tags.length} task${tags.length === 1 ? '' : 's'} (${nEndpoints} endpoints)`) : L('Nada pendiente', 'Nothing missing')}
          </Btn>
        </div>
      </>}
    </div>
  )
}
