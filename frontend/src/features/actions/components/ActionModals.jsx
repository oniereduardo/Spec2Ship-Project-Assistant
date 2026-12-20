import { useEffect, useMemo, useState } from 'react'
import { api } from '@/core/api'
import { useToast } from '@/core/live'
import { useT } from '@/core/i18n'
import { useShake } from '@/shared/utils/motion'
import Icon, { PlayIcon } from '@/shared/components/Icons'
import PathBrowseButton from '@/shared/components/PathBrowseButton'
import { Btn, Field, Modal, Seg, inputStyle } from '@/shared/components/Form'
import { Switch } from '@/shared/components/Shared'
import InfoNote from '@/shared/components/InfoNote'
import { PairBrowser, usePanelSession } from '@/shared/components/PairBrowser'

const BAD_CMD = /[\s;|&$`<>(){}]/
const PARAM_NAME_RE = /^[a-zA-Z0-9_-]+$/
const ENV_KEY_RE = /^[A-Za-z_][A-Za-z0-9_]*$/

export const splitArgs = (text) =>
  String(text ?? '').trim()
    ? (String(text).trim().match(/(?:[^\s"]+|"[^"]*")+/g) ?? []).map((a) => a.replace(/^"|"$/g, ''))
    : []

export const joinArgs = (args) =>
  (args ?? []).map((x) => (/\s/.test(x) ? `"${x}"` : x)).join(' ')

const envToText = (env) => Object.entries(env ?? {}).map(([k, v]) => `${k}=${v}`).join('\n')
// Nombres de variable que suelen guardar credenciales (mismo criterio que el backend al compartir).
const SENSITIVE_ENV = /(token|secret|passw|pwd|api[_-]?key|apikey|auth|credential|private|cookie|session)/i
const isSecretRef = (v) => typeof v === 'string' && v.trim().startsWith('secret:')
/** Variables que se pueden compartir: sin valores en claro de nombres sensibles. */
export function shareableEnv(env = {}) {
  const keep = {}
  const omitted = []
  for (const [k, v] of Object.entries(env ?? {})) {
    if (!isSecretRef(v) && SENSITIVE_ENV.test(k)) omitted.push(k)
    else keep[k] = v
  }
  return { keep, omitted }
}

function parseEnvText(text, L) {
  const env = {}
  for (const raw of String(text ?? '').split('\n')) {
    const line = raw.trim()
    if (!line || line.startsWith('#')) continue
    const eq = line.indexOf('=')
    if (eq < 1) return { error: L(`Formato inválido (usa CLAVE=valor): ${line}`, `Invalid format (use KEY=value): ${line}`) }
    const k = line.slice(0, eq).trim()
    const v = line.slice(eq + 1).trim()
    if (!ENV_KEY_RE.test(k)) return { error: L(`Variable no válida: ${k}`, `Invalid variable name: ${k}`) }
    env[k] = v
  }
  return { env }
}

/** Crear o editar una acción propia (con parámetros dinámicos, subcarpeta y env). */
export function CustomActionModal({ action, projects, onClose, onSaved }) {
  const { L } = useT()
  const editing = !!(action && action.id && action.source !== 'preset')
  const toast = useToast()
  const [name, setName] = useState(action?.name ?? '')
  const [description, setDescription] = useState(action?.description ?? '')
  const [command, setCommand] = useState(action?.command ?? '')
  const [argsText, setArgsText] = useState(joinArgs(action?.args))
  const [projMode, setProjMode] = useState(() => (action?.needs_project ? 'ask' : action?.project_id ? 'fixed' : 'none'))
  const [projectId, setProjectId] = useState(action?.project_id ?? projects[0]?.id ?? '')
  const [cwd, setCwd] = useState(action?.cwd ?? 'project')
  const [subdir, setSubdir] = useState(action?.subdir ?? '')
  const [timeout, setTimeoutVal] = useState(String(action?.timeout ?? 120))
  const [external, setExternal] = useState(!!action?.external)
  const [saveArtifact, setSaveArtifact] = useState(!!action?.save_artifact)
  const [params, setParams] = useState(() => (action?.params ?? []).map((p) => ({
    name: p.name ?? '',
    label: p.label ?? '',
    type: p.type ?? 'text',
    required: !!p.required,
    default: p.default ?? '',
    optionsText: (p.options ?? []).join(', '),
    placeholder: p.placeholder ?? '',
    flag: p.flag ?? '',
  })))
  const [envText, setEnvText] = useState(() => envToText(action?.env))
  const [showEnv, setShowEnv] = useState(() => Object.keys(action?.env ?? {}).length > 0)
  const [err, setErr] = useState({})
  const [errSeq, setErrSeq] = useState(0)
  const [busy, setBusy] = useState(false)
  const formShake = useShake(err.form, errSeq)

  const insertVar = (token) => setArgsText((t) => (t ? `${t.trim()} ${token}` : token))
  const addParam = () => setParams((p) => [...p, { name: '', label: '', type: 'text', required: false, default: '', optionsText: '', placeholder: '', flag: '' }])
  const patchParam = (idx, patch) => setParams((list) => list.map((it, i) => (i === idx ? { ...it, ...patch } : it)))
  const removeParam = (idx) => setParams((list) => list.filter((_, i) => i !== idx))

  const save = async (e) => {
    e?.preventDefault()
    const er = {}
    if (!name.trim()) er.name = L('Escribe un nombre', 'Enter a name')
    if (!command.trim()) er.command = L('Indica el programa ejecutable', 'Enter an executable program')
    else if (BAD_CMD.test(command.trim())) er.command = L('Debe ser un único ejecutable (los argumentos van en el campo siguiente, sin ; | & $ …)', 'Must be a single executable (put arguments in the next field, no ; | & $ …)')
    const tNum = Number(timeout)
    if (Number.isNaN(tNum) || tNum < 5 || tNum > 600) er.timeout = L('Entre 5 y 600 segundos', 'Between 5 and 600 seconds')
    if (projMode === 'fixed' && !projectId) er.project = L('Elige un proyecto', 'Select a project')
    if (subdir.trim() && (subdir.trim().startsWith('/') || subdir.includes('..'))) {
      er.subdir = L('Debe ser una ruta relativa al proyecto sin «..»', 'Must be a project-relative path without “..”')
    }

    const cleanParams = []
    const seen = new Set()
    for (const p of params) {
      const pname = p.name.trim()
      if (!pname) { er.params = L('Todos los parámetros necesitan un identificador', 'Every parameter needs an identifier'); break }
      if (!PARAM_NAME_RE.test(pname)) { er.params = L(`Identificador no válido: ${pname}`, `Invalid identifier: ${pname}`); break }
      if (seen.has(pname)) { er.params = L(`Parámetro duplicado: ${pname}`, `Duplicate parameter: ${pname}`); break }
      seen.add(pname)
      const options = p.type === 'select' ? p.optionsText.split(',').map((x) => x.trim()).filter(Boolean) : []
      if (p.type === 'select' && !options.length) {
        er.params = L(`El parámetro «${pname}» de tipo lista necesita opciones separadas por comas`, `Select parameter “${pname}” needs comma-separated options`)
        break
      }
      cleanParams.push({
        name: pname,
        label: p.label.trim() || pname,
        type: p.type,
        required: !!p.required,
        default: p.type === 'bool' ? (p.default === true || p.default === 'true') : String(p.default ?? ''),
        options,
        placeholder: p.placeholder.trim(),
        flag: p.type === 'bool' ? p.flag.trim() : '',
      })
    }

    const parsedEnv = parseEnvText(envText, L)
    if (parsedEnv.error) er.env = parsedEnv.error

    setErr(er)
    if (Object.keys(er).length) { setErrSeq((n) => n + 1); return }

    const payload = {
      name: name.trim(),
      description: description.trim(),
      command: command.trim(),
      args: splitArgs(argsText),
      needs_project: projMode === 'ask',
      project_id: projMode === 'fixed' ? projectId : null,
      cwd,
      subdir: cwd === 'project' ? subdir.trim() : '',
      params: cleanParams,
      env: parsedEnv.env ?? {},
      external,
      save_artifact: saveArtifact,
      timeout: Math.round(tNum),
    }

    setBusy(true)
    try {
      if (editing) await api.put(`/api/custom-actions/${encodeURIComponent(action.id)}`, payload)
      else await api.post('/api/custom-actions', payload)
      toast(editing ? L('Acción actualizada', 'Action updated') : L('Acción creada', 'Action created'), payload.name)
      onSaved?.()
      onClose()
    } catch (e2) {
      setErr({ form: e2.message })
      setErrSeq((n) => n + 1)
    } finally { setBusy(false) }
  }

  return (
    <Modal title={editing ? L(`Editar ${action.name}`, `Edit ${action.name}`) : L('Nueva acción', 'New action')} kicker={L('Acciones propias', 'Custom actions')} onClose={onClose} width={700}
      footer={<>
        <span style={{ marginLeft: 'auto' }} />
        <Btn type="button" onClick={onClose}>{L('Cancelar', 'Cancel')}</Btn>
        <Btn primary type="submit" form="custom-action-form" loading={busy}>{editing ? L('Guardar cambios', 'Save changes') : L('Crear acción', 'Create action')}</Btn>
      </>}>
      <form id="custom-action-form" onSubmit={save} style={{ display: 'flex', flexDirection: 'column', gap: 13 }}>
        <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(220px, 1fr))', gap: 12 }}>
          <Field label={L('Nombre', 'Name')} error={err.name} errorKey={errSeq}>
            <input value={name} onChange={(e) => setName(e.target.value)} placeholder={L('publicar-pruebas', 'deploy-staging')} style={inputStyle} />
          </Field>
          <Field label={L('Descripción', 'Description')}>
            <input value={description} onChange={(e) => setDescription(e.target.value)} placeholder={L('Qué hace, en una frase', 'What it does, in one line')} style={inputStyle} />
          </Field>
        </div>

        <div style={{ display: 'grid', gridTemplateColumns: 'minmax(150px, .7fr) minmax(220px, 1.3fr)', gap: 12 }}>
          <Field label={L('Programa', 'Program')} error={err.command} errorKey={errSeq}>
            <input className="mono" value={command} onChange={(e) => setCommand(e.target.value)} placeholder="python3" style={inputStyle} />
          </Field>
          <Field label={L('Argumentos', 'Arguments')} hint={L('usa comillas si un argumento lleva espacios', 'quote arguments containing spaces')}>
            <input className="mono" value={argsText} onChange={(e) => setArgsText(e.target.value)} placeholder="scripts/deploy.py --env {param:env}" style={inputStyle} />
          </Field>
        </div>

        <div style={{ display: 'flex', alignItems: 'center', gap: 6, flexWrap: 'wrap', fontSize: 11.5 }}>
          <span style={{ color: 'var(--muted)' }}>{L('Insertar:', 'Insert:')}</span>
          {['{PROJECT_ROOT}', '{PROJECT_ID}', '{ORCH_ROOT}', ...params.filter((p) => p.name.trim()).map((p) => `{param:${p.name.trim()}}`)].map((tok) => (
            <button key={tok} type="button" className="hv mono" onClick={() => insertVar(tok)} style={{ padding: '2px 7px', borderRadius: 5, border: '1px solid rgba(124,124,240,.4)', color: 'var(--acc)', fontSize: 11 }}>
              {tok}
            </button>
          ))}
        </div>

        <div className="mono" style={{ padding: '8px 11px', borderRadius: 8, border: '1px solid var(--line)', background: 'var(--bg)', fontSize: 11.5, color: 'var(--muted)' }}>
          $ {command.trim() || L('programa', 'program')} {argsText.trim()}
        </div>

        {/* Parámetros dinámicos */}
        <div style={{ border: '1px solid var(--line)', borderRadius: 9, padding: 12, display: 'flex', flexDirection: 'column', gap: 10, background: 'var(--bg)' }}>
          <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
            <span style={{ fontSize: 12, fontWeight: 600 }}>{L('Parámetros al ejecutar', 'Runtime parameters')}</span>
            <span style={{ fontSize: 11.5, color: 'var(--muted)', flex: 1 }}>{L('opcionales; se insertan como {param:nombre}', 'optional; inserted as {param:name}')}</span>
            <button type="button" className="hv" onClick={addParam} style={{ display: 'inline-flex', alignItems: 'center', gap: 5, padding: '4px 9px', borderRadius: 6, border: '1px solid var(--line)', fontSize: 11.5 }}>
              <Icon name="plus" size={11} stroke={2.2} />{L('Añadir parámetro', 'Add parameter')}
            </button>
          </div>
          {params.map((p, idx) => (
            <div key={idx} style={{ border: '1px solid var(--line)', borderRadius: 8, padding: 10, background: 'var(--card)', display: 'flex', flexDirection: 'column', gap: 8 }}>
              <div style={{ display: 'grid', gridTemplateColumns: 'minmax(110px, 1fr) minmax(130px, 1.2fr) 110px auto', gap: 8, alignItems: 'center' }}>
                <input className="mono" value={p.name} onChange={(e) => patchParam(idx, { name: e.target.value })} placeholder={L('nombre (ej. env)', 'name (e.g. env)')} style={{ ...inputStyle, padding: '5px 8px', fontSize: 12 }} />
                <input value={p.label} onChange={(e) => patchParam(idx, { label: e.target.value })} placeholder={L('Etiqueta visible', 'Visible label')} style={{ ...inputStyle, padding: '5px 8px', fontSize: 12 }} />
                <select value={p.type} onChange={(e) => patchParam(idx, { type: e.target.value })} style={{ ...inputStyle, padding: '5px 8px', fontSize: 12 }}>
                  <option value="text">{L('Texto', 'Text')}</option>
                  <option value="select">{L('Lista', 'Select')}</option>
                  <option value="bool">{L('Sí / No', 'Boolean')}</option>
                </select>
                <button type="button" className="hv" onClick={() => removeParam(idx)} aria-label={L('Quitar parámetro', 'Remove parameter')} style={{ width: 28, height: 28, borderRadius: 6, display: 'grid', placeItems: 'center', color: '#F05252' }}>
                  <Icon name="trash" size={13} />
                </button>
              </div>
              <div style={{ display: 'grid', gridTemplateColumns: 'minmax(0, 1fr) minmax(0, 1fr) auto', gap: 8, alignItems: 'center' }}>
                {p.type === 'select' ? (
                  <input className="mono" value={p.optionsText} onChange={(e) => patchParam(idx, { optionsText: e.target.value })} placeholder={L('Opciones: dev, staging, prod', 'Options: dev, staging, prod')} style={{ ...inputStyle, padding: '5px 8px', fontSize: 12 }} />
                ) : p.type === 'bool' ? (
                  <input className="mono" value={p.flag} onChange={(e) => patchParam(idx, { flag: e.target.value })} placeholder={L('Flag si está activo (ej. --release)', 'Flag when enabled (e.g. --release)')} style={{ ...inputStyle, padding: '5px 8px', fontSize: 12 }} />
                ) : (
                  <input value={p.placeholder} onChange={(e) => patchParam(idx, { placeholder: e.target.value })} placeholder={L('Placeholder (opcional)', 'Placeholder (optional)')} style={{ ...inputStyle, padding: '5px 8px', fontSize: 12 }} />
                )}
                {p.type === 'bool' ? (
                  <label style={{ display: 'inline-flex', alignItems: 'center', gap: 6, fontSize: 12, color: 'var(--muted)' }}>
                    <input type="checkbox" checked={p.default === true || p.default === 'true'} onChange={(e) => patchParam(idx, { default: e.target.checked })} />
                    {L('Activado por defecto', 'Enabled by default')}
                  </label>
                ) : (
                  <input className="mono" value={String(p.default ?? '')} onChange={(e) => patchParam(idx, { default: e.target.value })} placeholder={L('Valor por defecto', 'Default value')} style={{ ...inputStyle, padding: '5px 8px', fontSize: 12 }} />
                )}
                {p.type !== 'bool' && (
                  <label style={{ display: 'inline-flex', alignItems: 'center', gap: 6, fontSize: 12, color: 'var(--muted)', whiteSpace: 'nowrap' }}>
                    <input type="checkbox" checked={p.required} onChange={(e) => patchParam(idx, { required: e.target.checked })} />
                    {L('Obligatorio', 'Required')}
                  </label>
                )}
              </div>
            </div>
          ))}
          {err.params && <span style={{ fontSize: 11.5, color: '#F05252' }}>{err.params}</span>}
        </div>

        <Field group label={L('Proyecto', 'Project')} error={err.project}>
          <div style={{ display: 'flex', alignItems: 'center', gap: 10, flexWrap: 'wrap' }}>
            <Seg label={L('Proyecto', 'Project')} value={projMode} onChange={setProjMode} options={[['none', L('Ninguno', 'None')], ['ask', L('Preguntar al ejecutar', 'Ask on run')], ['fixed', L('Siempre este', 'Always this')]]} />
            {projMode === 'fixed' && (
              <select aria-label={L('Proyecto fijo', 'Fixed project')} value={projectId} onChange={(e) => setProjectId(e.target.value)} style={{ ...inputStyle, width: 'auto', minWidth: 180 }}>
                {projects.map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}
              </select>
            )}
          </div>
        </Field>

        <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(170px, 1fr))', gap: 12, alignItems: 'start' }}>
          <Field group label={L('Carpeta de trabajo', 'Working directory')}>
            <Seg label={L('Carpeta de trabajo', 'Working directory')} value={cwd} onChange={setCwd} options={[['project', L('Proyecto', 'Project')], ['orch', 'Spec2Ship']]} />
          </Field>
          {cwd === 'project' && (
            <Field label={L('Subcarpeta', 'Subfolder')} hint={L('opcional (ej. frontend)', 'optional (e.g. frontend)')} error={err.subdir}>
              <div style={{ display: 'flex', gap: 6 }}>
                <input className="mono" value={subdir} onChange={(e) => setSubdir(e.target.value)} placeholder="frontend" style={{ ...inputStyle, flex: 1 }} />
                <PathBrowseButton
                  mode="dir"
                  value={subdir}
                  projectId={projMode === 'fixed' ? projectId : ''}
                  relativeToProject={projMode === 'fixed'}
                  onSelect={(selected) => setSubdir(selected)}
                  title={L('Selecciona la subcarpeta de trabajo', 'Select working subfolder')}
                />
              </div>
            </Field>
          )}
          <Field label={L('Tiempo límite (s)', 'Timeout (s)')} error={err.timeout}>
            <input type="number" min={5} max={600} value={timeout} onChange={(e) => setTimeoutVal(e.target.value)} style={inputStyle} />
          </Field>
        </div>

        <div>
          <button type="button" className="hv" onClick={() => setShowEnv((v) => !v)} style={{ fontSize: 12, color: 'var(--muted)', padding: '3px 6px', borderRadius: 6 }}>
            {showEnv ? '▾' : '▸'} {L('Variables de entorno y secretos (opcional)', 'Environment variables & secrets (optional)')}
          </button>
          {showEnv && (
            <div style={{ marginTop: 8 }}>
              <Field label={L('Variables (CLAVE=valor, una por línea)', 'Variables (KEY=value, one per line)')} hint={L('Usa secret:<clave> para leer un secreto del llavero sin guardarlo aquí.', 'Use secret:<key> to read a secret from the keychain without storing it here.')} error={err.env}>
                <textarea rows={3} className="mono" value={envText} onChange={(e) => setEnvText(e.target.value)} placeholder={'NODE_ENV=production\nAPI_TOKEN=secret:my_api_token'} style={{ ...inputStyle, resize: 'vertical' }} />
              </Field>
            </div>
          )}
        </div>

        <div style={{ display: 'flex', flexDirection: 'column', gap: 10, paddingTop: 4 }}>
          <label style={{ display: 'flex', alignItems: 'center', gap: 10, cursor: 'pointer' }}>
            <Switch on={external} label={L('Usa servicios externos', 'Uses external services')} onToggle={() => setExternal((v) => !v)} />
            <span style={{ fontSize: 12.5 }}>{L('Usa servicios externos (pide confirmación al ejecutar)', 'Uses external services (asks confirmation before running)')}</span>
          </label>
          <label style={{ display: 'flex', alignItems: 'center', gap: 10, cursor: 'pointer' }}>
            <Switch on={saveArtifact} label={L('Guardar salida como artefacto', 'Save output as artifact')} onToggle={() => setSaveArtifact((v) => !v)} />
            <span style={{ fontSize: 12.5 }}>{L('Guardar la salida como artefacto', 'Save output as artifact')}</span>
          </label>
        </div>

        {err.form && <div role="alert" className={formShake || undefined} style={{ padding: '8px 10px', borderRadius: 8, border: '1px solid rgba(240,82,82,.45)', background: 'rgba(240,82,82,.08)', color: 'var(--bad)', fontSize: 12 }}>{err.form}</div>}
      </form>
    </Modal>
  )
}

/** Modal unificado de ejecución: pide proyecto, parámetros tipados y confirmación con vista previa del comando. */
export function RunActionModal({ action, projects, defaultProject, onClose, onRun }) {
  const { L } = useT()
  const isRepo = action.source === 'repo'
  const needsProj = !isRepo && (action.needs_project || (action.requires_project && !action.project_id))
  const [pid, setPid] = useState(isRepo ? action.repo_project_id : (action.project_id || defaultProject || projects[0]?.id || ''))
  const [values, setValues] = useState(() => Object.fromEntries((action.params ?? []).map((p) => [p.name, p.type === 'bool' ? Boolean(p.default) : String(p.default ?? '')])))
  const [confirmed, setConfirmed] = useState(!(isRepo || action.external))
  const session = usePanelSession()
  const needsPair = (isRepo || action.external) && session.loaded && !session.paired
  const [err, setErr] = useState('')

  const proj = projects.find((p) => p.id === pid)
  const preview = useMemo(() => {
    const vars = {
      PROJECT_ROOT: proj?.path ?? '<PROJECT_ROOT>',
      PROJECT_ID: proj?.id ?? '<PROJECT_ID>',
      ORCH_ROOT: '~/.ai-orchestrator',
    }
    const pvals = Object.fromEntries((action.params ?? []).map((p) => {
      const v = values[p.name]
      if (p.type === 'bool') return [p.name, v ? (p.flag || 'true') : '']
      return [p.name, String(v ?? '').trim()]
    }))
    const resolvedArgs = []
    for (const raw of action.args ?? []) {
      const pure = /^\{param:([a-zA-Z0-9_-]+)\}$/.test(raw.trim())
      let out = raw
      for (const [k, v] of Object.entries(vars)) out = out.replaceAll(`{${k}}`, v)
      out = out.replace(/\{param:([a-zA-Z0-9_-]+)\}/g, (_, k) => pvals[k] ?? '')
      if (pure && out === '') continue
      resolvedArgs.push(/\s/.test(out) ? `"${out}"` : out)
    }
    return `${action.command} ${resolvedArgs.join(' ')}`.trim()
  }, [action, proj, values])

  const submit = (e) => {
    e?.preventDefault()
    if (needsProj && !pid) { setErr(L('Elige un proyecto', 'Select a project')); return }
    for (const p of action.params ?? []) {
      if (p.type !== 'bool' && p.required && !String(values[p.name] ?? '').trim()) {
        setErr(L(`Falta el parámetro obligatorio «${p.label || p.name}»`, `Missing required parameter “${p.label || p.name}”`))
        return
      }
    }
    if (needsPair) { setErr(L('Empareja este navegador antes de ejecutar', 'Pair this browser before running')); return }
    if ((isRepo || action.external) && !confirmed) {
      setErr(L('Confirma antes de ejecutar', 'Confirm before running'))
      return
    }
    onRun({ project_id: pid || null, params: values, confirm: !!(isRepo || action.external), fingerprint: action.fingerprint })
  }

  return (
    <Modal title={L(`Ejecutar ${action.name}`, `Run ${action.name}`)} kicker={isRepo ? L('Acción del repositorio', 'Repository action') : L('Acción propia', 'Custom action')} onClose={onClose} width={540}
      footer={<>
        <span style={{ marginLeft: 'auto' }} />
        <Btn type="button" onClick={onClose}>{L('Cancelar', 'Cancel')}</Btn>
        <Btn primary type="submit" form="run-action-form" disabled={((isRepo || action.external) && !confirmed) || needsPair}><PlayIcon />{L('Ejecutar', 'Run')}</Btn>
      </>}>
      <form id="run-action-form" onSubmit={submit} style={{ display: 'flex', flexDirection: 'column', gap: 12 }}>
        {(isRepo || action.external) && (
          <InfoNote compact tone="warn" title={isRepo ? L('Acción declarada en el repositorio', 'Action declared in the repository') : L('Acción con servicios externos', 'Action touching external services')}>
            {isRepo
              ? L('Proviene de .spec2ship/actions.json del proyecto. Revisa el comando exacto antes de ejecutarla.', 'Comes from the project .spec2ship/actions.json. Review the exact command before running.')
              : L('Esta acción está marcada como externa y puede producir cambios fuera de tu equipo.', 'This action is marked external and may produce changes outside your machine.')}
          </InfoNote>
        )}
        {needsProj && (
          <Field label={L('Proyecto', 'Project')}>
            <select value={pid} onChange={(e) => { setPid(e.target.value); setErr('') }} style={inputStyle}>
              {projects.map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}
            </select>
          </Field>
        )}
        {(action.params ?? []).map((p) => (
          p.type === 'bool' ? (
            <label key={p.name} style={{ display: 'flex', alignItems: 'center', gap: 10, cursor: 'pointer' }}>
              <Switch on={!!values[p.name]} label={p.label || p.name} onToggle={() => setValues((x) => ({ ...x, [p.name]: !x[p.name] }))} />
              <span style={{ fontSize: 12.5 }}>{p.label || p.name}{p.flag ? <span className="mono" style={{ marginLeft: 6, fontSize: 11, color: 'var(--muted)' }}>{p.flag}</span> : null}</span>
            </label>
          ) : (
            <Field key={p.name} label={`${p.label || p.name}${p.required ? ' *' : ''}`}>
              {p.type === 'select' ? (
                <select value={String(values[p.name] ?? '')} onChange={(e) => { setValues((x) => ({ ...x, [p.name]: e.target.value })); setErr('') }} style={inputStyle}>
                  {!p.required && <option value="">{L('— ninguno —', '— none —')}</option>}
                  {(p.options ?? []).map((opt) => <option key={opt} value={opt}>{opt}</option>)}
                </select>
              ) : (
                <input className="mono" value={String(values[p.name] ?? '')} onChange={(e) => { setValues((x) => ({ ...x, [p.name]: e.target.value })); setErr('') }} placeholder={p.placeholder || ''} style={inputStyle} />
              )}
            </Field>
          )
        ))}
        <div style={{ display: 'flex', flexDirection: 'column', gap: 4 }}>
          <span style={{ fontSize: 11.5, color: 'var(--muted)' }}>{L('Comando que se ejecutará (sin shell)', 'Command to run (without shell)')}</span>
          <div className="mono" style={{ padding: '9px 11px', borderRadius: 8, border: '1px solid var(--line)', background: 'var(--bg)', fontSize: 11.5, wordBreak: 'break-all' }}>
            $ {preview}
          </div>
          <span className="mono" style={{ fontSize: 11, color: 'var(--muted)' }}>cwd: {action.cwd === 'orch' ? '~/.ai-orchestrator' : `${proj?.short ?? pid ?? '—'}${action.subdir ? '/' + action.subdir : ''}`}</span>
          {Object.keys(action.env ?? {}).length > 0 && (
            <div className="mono" style={{ display: 'flex', flexDirection: 'column', gap: 2, padding: '7px 10px', borderRadius: 8, border: '1px solid var(--line)', background: 'var(--bg)', fontSize: 11 }}>
              <span style={{ color: 'var(--muted)', fontFamily: 'inherit' }}>{L('Variables de entorno', 'Environment variables')}</span>
              {Object.entries(action.env).map(([k, v]) => (
                <span key={k} style={{ color: isSecretRef(v) ? '#D29922' : 'var(--fg)' }}>
                  {k}={String(v)}{isSecretRef(v) ? L('  ← lee un secreto del llavero', '  ← reads a keychain secret') : ''}
                </span>
              ))}
            </div>
          )}
        </div>
        {(isRepo || action.external) && (
          <label style={{ display: 'flex', alignItems: 'center', gap: 8, padding: '7px 10px', borderRadius: 8, border: '1px solid rgba(210,153,34,.4)', background: 'rgba(210,153,34,.08)', color: '#D29922', fontSize: 12, cursor: 'pointer' }}>
            <input type="checkbox" checked={confirmed} onChange={(e) => { setConfirmed(e.target.checked); setErr('') }} style={{ accentColor: '#D29922' }} />
            {L('He revisado el comando y confirmo su ejecución', 'I reviewed the command and confirm running it')}
          </label>
        )}
        {needsPair && (
          <InfoNote compact tone="warn" title={L('Empareja este navegador para confirmar', 'Pair this browser to confirm')}>
            <PairBrowser onPaired={session.reload} />
          </InfoNote>
        )}
        {err && <div role="alert" style={{ fontSize: 12, color: '#F05252' }}>{err}</div>}
      </form>
    </Modal>
  )
}

/** Selector de plantillas por stack + scripts detectados de package.json y Makefile. */
export function PresetsModal({ projects, defaultProject, existingIds, onClose, onAdded, onCustomize }) {
  const { en, L } = useT()
  const toast = useToast()
  const [pid, setPid] = useState(() => (defaultProject && defaultProject !== 'all' ? defaultProject : ''))
  const [data, setData] = useState(null)
  const [loading, setLoading] = useState(false)
  const [busyId, setBusyId] = useState(null)
  const [err, setErr] = useState('')

  useEffect(() => {
    let alive = true
    setLoading(true); setErr('')
    const q = pid && pid !== 'all' ? `?project_id=${encodeURIComponent(pid)}` : ''
    api.get(`/api/custom-actions/presets${q}`)
      .then((res) => { if (alive) setData(res) })
      .catch((e) => { if (alive) setErr(e.message) })
      .finally(() => { if (alive) setLoading(false) })
    return () => { alive = false }
  }, [pid])

  const addPreset = async (item) => {
    setBusyId(item.id)
    try {
      const payload = {
        name: item.name,
        description: en ? (item.description_en || item.description) : item.description,
        command: item.command,
        args: item.args ?? [],
        needs_project: !!item.needs_project,
        project_id: item.project_id ?? null,
        cwd: item.cwd ?? 'project',
        subdir: item.subdir ?? '',
        params: item.params ?? [],
        env: item.env ?? {},
        external: !!item.external,
        save_artifact: !!item.save_artifact,
        timeout: item.timeout ?? 120,
      }
      const r = await api.post('/api/custom-actions/import', { actions: [payload], overwrite: false })
      if (r.skipped?.length) {
        toast(L('Ya existe una acción con ese nombre', 'An action with that name already exists'), item.name, true)
      } else {
        toast(L('Acción añadida', 'Action added'), item.name)
        onAdded?.()
      }
    } catch (e) {
      toast(L('No se pudo añadir', 'Could not add'), e.message, true)
    } finally { setBusyId(null) }
  }

  const renderRow = (item) => {
    const already = existingIds.has(item.name.toLowerCase().replace(/[^a-z0-9]+/g, '-').replace(/^-|-$/g, ''))
    const cmd = `${item.command} ${joinArgs(item.args)}`.trim()
    return (
      <div key={`${item.origin}-${item.id}`} style={{ display: 'flex', alignItems: 'center', gap: 10, padding: '10px 12px', borderRadius: 8, border: '1px solid var(--line)', background: 'var(--bg)', flexWrap: 'wrap' }}>
        <div style={{ flex: '1 1 220px', minWidth: 180, display: 'flex', flexDirection: 'column', gap: 2 }}>
          <div style={{ display: 'flex', alignItems: 'center', gap: 6, flexWrap: 'wrap' }}>
            <span className="mono" style={{ fontWeight: 600, fontSize: 12.5 }}>{item.name}</span>
            {item.recommended && <span className="mono" style={{ fontSize: 10, padding: '1px 6px', borderRadius: 4, background: 'rgba(47,182,124,.14)', color: '#2FB67C' }}>{L('recomendada', 'recommended')}</span>}
            {!item.available && <span className="mono" style={{ fontSize: 10, padding: '1px 6px', borderRadius: 4, background: 'var(--elev)', color: 'var(--muted)' }}>{L('no instalado', 'not installed')}</span>}
          </div>
          <span style={{ fontSize: 12, color: 'var(--muted)' }}>{en ? (item.description_en || item.description) : item.description}</span>
          <span className="mono trunc" style={{ fontSize: 11, color: 'var(--subtle)' }}>$ {cmd}</span>
        </div>
        <div style={{ display: 'flex', gap: 6, marginLeft: 'auto' }}>
          <button type="button" className="hv" onClick={() => onCustomize({ ...item, source: 'preset', description: en ? (item.description_en || item.description) : item.description })} style={{ padding: '5px 9px', borderRadius: 6, border: '1px solid var(--line)', fontSize: 12 }}>
            {L('Personalizar', 'Customize')}
          </button>
          <Btn primary={!already} type="button" disabled={already} loading={busyId === item.id} onClick={() => addPreset(item)}
            style={{ padding: '5px 10px', borderRadius: 6, ...(already ? { background: 'var(--elev)', color: 'var(--muted)', border: 0 } : {}), fontSize: 12 }}>
            {already ? L('Añadida', 'Added') : L('Añadir', 'Add')}
          </Btn>
        </div>
      </div>
    )
  }

  return (
    <Modal title={L('Añadir acción desde plantilla', 'Add action from template')} kicker={L('Catálogo de presets', 'Presets catalog')} onClose={onClose} width={680}
      footer={<><span style={{ marginLeft: 'auto' }} /><Btn type="button" onClick={onClose}>{L('Cerrar', 'Close')}</Btn></>}>
      {projects.length > 0 && (
        <div style={{ display: 'flex', alignItems: 'center', gap: 10, flexWrap: 'wrap' }}>
          <span style={{ fontSize: 12, color: 'var(--muted)' }}>{L('Detectar stack en:', 'Detect stack in:')}</span>
          <select value={pid} onChange={(e) => setPid(e.target.value)} style={{ ...inputStyle, width: 'auto', minWidth: 200 }}>
            <option value="">{L('Ninguno (todos los presets)', 'None (all presets)')}</option>
            {projects.map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}
          </select>
          {data?.analyzer && <span className="mono" style={{ fontSize: 11, padding: '2px 7px', borderRadius: 5, background: 'var(--elev)', color: 'var(--acc)' }}>{data.analyzer}</span>}
          {loading && data && <span className="mono" style={{ fontSize: 11, color: 'var(--muted)' }}>{L('actualizando…', 'updating…')}</span>}
        </div>
      )}
      {err && <div role="alert" style={{ fontSize: 12, color: '#F05252' }}>{err}</div>}
      {!data && !err && <div className="skel" style={{ height: 120 }} />}
      {data && (
        <div style={{ opacity: loading ? 0.65 : 1, transition: 'opacity 140ms ease', display: 'flex', flexDirection: 'column', gap: 14 }}>
          {data.suggestions?.length > 0 && (
            <div style={{ display: 'flex', flexDirection: 'column', gap: 8 }}>
              <span style={{ fontSize: 12, fontWeight: 600 }}>{L('Scripts detectados en el proyecto', 'Detected project scripts')}</span>
              {data.suggestions.map(renderRow)}
            </div>
          )}
          <div style={{ display: 'flex', flexDirection: 'column', gap: 8 }}>
            <span style={{ fontSize: 12, fontWeight: 600 }}>{L('Plantillas por tecnología', 'Stack presets')}</span>
            {(data.presets ?? []).map(renderRow)}
          </div>
        </div>
      )}
    </Modal>
  )
}

/** Comparte una acción local en <proyecto>/.spec2ship/actions.json previa confirmación. */
export function ShareToRepoModal({ action, projects, defaultProject, onClose, onShared }) {
  const { L } = useT()
  const toast = useToast()
  const [pid, setPid] = useState(action.project_id || (defaultProject && defaultProject !== 'all' ? defaultProject : '') || projects[0]?.id || '')
  const [overwrite, setOverwrite] = useState(false)
  const [busy, setBusy] = useState(false)
  const [err, setErr] = useState('')

  const share = async () => {
    if (!pid) return
    setBusy(true); setErr('')
    try {
      const r = await api.post(`/api/custom-actions/${encodeURIComponent(action.id)}/export-to-repo`, { project_id: pid, confirm: true, overwrite })
      toast(L('Acción exportada al repositorio', 'Action exported to repository'),
        r.omitted_env?.length ? L(`${r.relative} · sin ${r.omitted_env.join(', ')} (credenciales)`, `${r.relative} · without ${r.omitted_env.join(', ')} (credentials)`) : r.relative)
      onShared?.()
      onClose()
    } catch (e) {
      setErr(e.message)
    } finally { setBusy(false) }
  }

  return (
    <Modal title={L(`Compartir «${action.name}» en el repo`, `Share “${action.name}” to repo`)} kicker=".spec2ship/actions.json" onClose={onClose} width={500}
      footer={<>
        <span style={{ marginLeft: 'auto' }} />
        <Btn type="button" onClick={onClose}>{L('Cancelar', 'Cancel')}</Btn>
        <Btn primary type="button" disabled={!pid} loading={busy} onClick={share}>{L('Escribir en el repo', 'Write to repo')}</Btn>
      </>}>
      <InfoNote compact>
        {L('Se escribirá en .spec2ship/actions.json dentro del proyecto elegido para que puedas versionarla con git. No se copian las variables con nombre de credencial (TOKEN, PASSWORD…) ni las referencias secret: (en el repo no se permiten).', 'Writes to .spec2ship/actions.json inside the chosen project so your team can commit it. Variables named like credentials (TOKEN, PASSWORD…) and secret: references are not copied (they are not allowed in the repo).')}
        {(() => { const all = Object.keys(action.env ?? {}); const { omitted } = shareableEnv(action.env); const refs = all.filter((k) => isSecretRef(action.env[k])); const out = [...omitted, ...refs]; return out.length ? <><br /><strong>{L('Se omitirán:', 'Will be left out:')}</strong> <span className="mono">{out.join(', ')}</span></> : null })()}
      </InfoNote>
      <Field label={L('Proyecto destino', 'Target project')}>
        <select value={pid} onChange={(e) => setPid(e.target.value)} style={inputStyle}>
          {projects.map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}
        </select>
      </Field>
      <label style={{ display: 'flex', alignItems: 'center', gap: 8, fontSize: 12, cursor: 'pointer' }}>
        <input type="checkbox" checked={overwrite} onChange={(e) => setOverwrite(e.target.checked)} />
        {L('Sobrescribir si ya existe una acción con el mismo id en el repo', 'Overwrite if an action with the same id already exists in the repo')}
      </label>
      {err && <div role="alert" style={{ fontSize: 12, color: '#F05252' }}>{err}</div>}
    </Modal>
  )
}

/** Importar o exportar acciones propias en formato JSON. */
export function ImportExportModal({ actions, onClose, onImported }) {
  const { L } = useT()
  const toast = useToast()
  const [tab, setTab] = useState('export')
  const [text, setText] = useState('')
  const [overwrite, setOverwrite] = useState(false)
  const [busy, setBusy] = useState(false)
  const [err, setErr] = useState('')

  const [exportedJson, omittedEnv] = useMemo(() => {
    const omitted = []
    const clean = actions.filter((a) => a.source !== 'repo').map(({ id, name, description, command, args, needs_project, project_id, cwd, subdir, params, env, external, save_artifact, timeout }) => {
      const { keep, omitted: o } = shareableEnv(env)
      o.forEach((k) => omitted.push(`${id}.${k}`))
      return { id, name, description, command, args, needs_project, project_id, cwd, subdir, params, env: keep, external, save_artifact, timeout }
    })
    return [JSON.stringify({ actions: clean }, null, 2), omitted]
  }, [actions])

  const copyExport = () => {
    try { navigator.clipboard.writeText(exportedJson) } catch { /* */ }
    toast(L('JSON copiado', 'JSON copied'), L('listo para compartir o guardar en .spec2ship/actions.json', 'ready to share or save to .spec2ship/actions.json'))
  }

  const runImport = async () => {
    setErr('')
    let parsed
    try { parsed = JSON.parse(text) } catch (e) { setErr(L(`JSON no válido: ${e.message}`, `Invalid JSON: ${e.message}`)); return }
    const list = Array.isArray(parsed) ? parsed : parsed?.actions
    if (!Array.isArray(list) || !list.length) {
      setErr(L('Se esperaba una lista de acciones o {"actions": [...]}', 'Expected an actions list or {"actions": [...]}'))
      return
    }
    setBusy(true)
    try {
      const r = await api.post('/api/custom-actions/import', { actions: list, overwrite })
      const notes = [r.skipped?.length ? L(`${r.skipped.length} omitidas`, `${r.skipped.length} skipped`) : '',
        r.marked_external?.length ? L(`${r.marked_external.join(', ')} leen secretos: pedirán confirmación al ejecutarse`, `${r.marked_external.join(', ')} read secrets: they will ask for confirmation when run`) : ''].filter(Boolean)
      toast(L(`${r.imported.length} acción(es) importadas`, `${r.imported.length} action(s) imported`), notes.join(' · '))
      onImported?.()
      onClose()
    } catch (e) {
      setErr(e.message)
    } finally { setBusy(false) }
  }

  return (
    <Modal title={L('Importar y exportar acciones', 'Import & export actions')} kicker="JSON" onClose={onClose} width={600}
      footer={<>
        <span style={{ marginLeft: 'auto' }} />
        <Btn type="button" onClick={onClose}>{L('Cerrar', 'Close')}</Btn>
        {tab === 'export'
          ? <Btn primary type="button" onClick={copyExport}><Icon name="copy" size={13} />{L('Copiar JSON', 'Copy JSON')}</Btn>
          : <Btn primary type="button" disabled={!text.trim()} loading={busy} onClick={runImport}>{L('Importar', 'Import')}</Btn>}
      </>}>
      <Seg label={L('Modo', 'Mode')} value={tab} onChange={setTab} options={[['export', L('Exportar JSON', 'Export JSON')], ['import', L('Importar JSON', 'Import JSON')]]} />
      {tab === 'export' ? (
        <Field label={L('Tus acciones propias (compatible con .spec2ship/actions.json)', 'Your local actions (compatible with .spec2ship/actions.json)')}>
          <textarea readOnly rows={12} className="mono" value={exportedJson} style={{ ...inputStyle, fontSize: 11.5 }} />
          {omittedEnv.length > 0 && <span style={{ fontSize: 11.5, color: '#D29922' }}>{L('Sin valores de credenciales en claro:', 'Without plaintext credential values:')} <span className="mono">{omittedEnv.join(', ')}</span> {L('(usa secret:<clave>)', '(use secret:<key>)')}</span>}
        </Field>
      ) : (
        <>
          <Field label={L('Pega un JSON de acciones', 'Paste an actions JSON')}>
            <textarea rows={10} className="mono" value={text} onChange={(e) => setText(e.target.value)} placeholder={'{\n  "actions": [\n    { "name": "test", "command": "pytest", "args": ["-q"] }\n  ]\n}'} style={{ ...inputStyle, fontSize: 11.5 }} />
          </Field>
          <label style={{ display: 'flex', alignItems: 'center', gap: 8, fontSize: 12, cursor: 'pointer' }}>
            <input type="checkbox" checked={overwrite} onChange={(e) => setOverwrite(e.target.checked)} />
            {L('Sobrescribir acciones existentes con el mismo id', 'Overwrite existing actions with the same id')}
          </label>
          {err && <div role="alert" style={{ fontSize: 12, color: '#F05252' }}>{err}</div>}
        </>
      )}
    </Modal>
  )
}
