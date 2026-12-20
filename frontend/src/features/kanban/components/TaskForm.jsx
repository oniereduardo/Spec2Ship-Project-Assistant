import { useEffect, useState } from 'react'
import { api, qs } from '@/core/api'
import { useToast } from '@/core/live'
import { COMPLEXITY, PRIORITY, STATUS, TASK_TYPE, complexityHoursWarning } from '@/shared/utils/util'
import { complexityLabel, priorityLabel, statusLabel, taskTypeLabel, useT } from '@/core/i18n'
import { useConfirm } from '@/shared/components/Confirm'
import { useTaskPatch } from '@/features/kanban/utils/useTaskPatch'
import { Btn, Field, Modal, Seg, inputStyle, tagsToList } from '@/shared/components/Form'
import Icon from '@/shared/components/Icons'

const AGENTS = ['Claude Code', 'Antigravity', 'OpenCode']

/** Crear (task = null) o editar una tarea desde el panel. */
export default function TaskForm({ task, projects, agentsList = AGENTS, defaultProject, onClose, onSaved, onDeleted }) {
  const { lang, L } = useT()
  const editing = !!task
  const toast = useToast()
  const confirm = useConfirm()
  const patchTask = useTaskPatch()
  const [f, setF] = useState(() => ({
    project_id: task?.project_id ?? defaultProject ?? projects[0]?.id ?? '',
    title: task?.title ?? '',
    code: task?.code ?? '',
    description: task?.description ?? '',
    priority: task?.priority ?? 'medium',
    complexity: task?.complexity ?? 'medium',
    task_type: task?.task_type ?? 'feature',
    status: task?.status ?? 'pending',
    agent: task?.agent ?? '',
    required_role: task?.required_role ?? '',
    sprint: task?.sprint ?? '',
    estimated_hours: task?.estimated_hours != null ? String(task.estimated_hours) : '',
    prerequisites: task?.prerequisites ?? '',
    out_of_scope: task?.out_of_scope ?? '',
    validation_strategy: task?.validation_strategy ?? '',
    tags: (task?.tags ?? []).join(', '),
  }))
  const [suggested, setSuggested] = useState('')
  const [sprints, setSprints] = useState([])
  const [roles, setRoles] = useState([])
  const [similar, setSimilar] = useState([])
  const [busy, setBusy] = useState(false)
  const [err, setErr] = useState({})
  const [errSeq, setErrSeq] = useState(0)
  const set = (k) => (v) => setF((o) => ({ ...o, [k]: v?.target ? v.target.value : v }))

  useEffect(() => {
    let alive = true
    api.get('/api/tasks/sprints').then((list) => { if (alive && Array.isArray(list)) setSprints(list) }).catch(() => {})
    api.get('/api/agents/roles').then((d) => { if (alive) setRoles(Array.isArray(d) ? d : d?.roles ?? []) }).catch(() => {})
    return () => { alive = false }
  }, [])

  useEffect(() => {
    if (editing || !f.project_id) return
    let alive = true
    api.get(`/api/tasks/next-code${qs({ project_id: f.project_id })}`).then((r) => {
      if (!alive) return
      setF((o) => ({ ...o, code: !o.code || o.code === suggested ? r.code : o.code }))
      setSuggested(r.code)
    }).catch(() => {})
    return () => { alive = false }
  }, [f.project_id]) // eslint-disable-line react-hooks/exhaustive-deps

  useEffect(() => {
    if (editing) return
    const q = f.title.trim()
    if (q.length < 4) { setSimilar([]); return }
    let alive = true
    const tm = setTimeout(() => {
      api.get(`/api/tasks/similar${qs({ q, project_id: f.project_id, limit: 4 })}`)
        .then((r) => { if (alive) setSimilar(Array.isArray(r?.items) ? r.items : []) })
        .catch(() => { if (alive) setSimilar([]) })
    }, 350)
    return () => { alive = false; clearTimeout(tm) }
  }, [editing, f.title, f.project_id])

  const hoursRange = (cx) => {
    const [lo, hi] = COMPLEXITY[cx]?.hours ?? [0, 0]
    return lo ? `${lo}–${hi} h` : `≤ ${hi} h`
  }
  const hoursWarn = complexityHoursWarning(f.complexity, f.estimated_hours.trim() === '' ? null : Number(f.estimated_hours.replace(',', '.')))

  const save = async (e) => {
    e?.preventDefault()
    const errors = {}
    if (!f.title.trim()) errors.title = L('Escribe un título', 'Enter a title')
    if (!f.project_id) errors.project_id = L('Elige un proyecto', 'Select a project')
    const estNum = f.estimated_hours.trim() === '' ? null : Number(f.estimated_hours.replace(',', '.'))
    if (estNum !== null && (Number.isNaN(estNum) || estNum < 0 || estNum > 2000)) {
      errors.estimated_hours = L('Introduce un número válido de horas', 'Enter a valid number of hours')
    }
    setErr(errors)
    if (Object.keys(errors).length) { setErrSeq((n) => n + 1); return }
    setBusy(true)
    const body = { title: f.title.trim(), code: f.code.trim() || null, description: f.description, priority: f.priority, complexity: f.complexity, task_type: f.task_type, status: f.status, agent: f.agent, required_role: f.required_role || null, sprint: f.sprint.trim(), estimated_hours: estNum, prerequisites: f.prerequisites.trim(), out_of_scope: f.out_of_scope.trim(), validation_strategy: f.validation_strategy.trim(), tags: tagsToList(f.tags) }
    try {
      let t
      if (editing) {
        const changes = Object.fromEntries(Object.entries(body).filter(([k, v]) => JSON.stringify(v ?? '') !== JSON.stringify(task[k] ?? (k === 'tags' ? [] : ''))))
        if (!Object.keys(changes).length) { onClose(); return }
        t = await patchTask(task.id, { ...changes, note: L('Editada desde el panel', 'Edited from dashboard') })
        if (!t) return
        toast(L('Tarea guardada', 'Task saved'), t.code || `#${t.id}`)
      } else {
        t = await api.post('/api/tasks', { ...body, project_id: f.project_id })
        toast(L('Tarea creada', 'Task created'), `${t.code || '#' + t.id} · ${t.agent || L('sin agente', 'unassigned')}`)
      }
      onSaved?.(t)
      onClose()
    } catch (e2) {
      if (/Ya existe/i.test(e2.message)) { setErr({ code: e2.message }); setErrSeq((n) => n + 1) }
      else toast(editing ? L('No se pudo guardar', 'Could not save') : L('No se pudo crear', 'Could not create'), e2.message, true)
    } finally { setBusy(false) }
  }

  const remove = async () => {
    const ok = await confirm({
      always: true, danger: true, ok: L('Mover a la papelera', 'Move to trash'),
      title: L(`¿Mover ${task.code || '#' + task.id} a la papelera?`, `Move ${task.code || '#' + task.id} to trash?`),
      detail: L('Se guardará 30 días junto con sus subtareas. Podrás restaurarla desde Ajustes › Papelera.', 'It will be kept for 30 days along with its subtasks. You can restore it in Settings › Trash.'),
      prefix: '✕', command: task.title,
    })
    if (!ok) return
    try { await api.del(`/api/tasks/${task.id}`); toast(L('Tarea movida a la papelera', 'Task moved to trash'), task.code || `#${task.id}`); onDeleted?.(); onClose() } catch (e) { toast(L('No se pudo eliminar', 'Could not delete'), e.message, true) }
  }

  return (
    <Modal title={editing ? L(`Editar ${task.code || '#' + task.id}`, `Edit ${task.code || '#' + task.id}`) : L('Nueva tarea', 'New task')} kicker={editing ? L('Tarea', 'Task') : L('Tablero de tareas', 'Task board')} onClose={onClose} width={640}
      footer={<>
        {editing && <Btn danger type="button" onClick={remove}><Icon name="trash" size={13} />{L('Eliminar', 'Delete')}</Btn>}
        <span className="mono" style={{ marginLeft: 'auto', fontSize: 10.5, color: 'var(--muted)' }}>{L('⌘↵ para guardar', '⌘↵ to save')}</span>
        <Btn type="button" onClick={onClose}>{L('Cancelar', 'Cancel')}</Btn>
        <Btn primary type="submit" form="task-form" loading={busy}>{editing ? L('Guardar', 'Save') : L('Crear tarea', 'Create task')}</Btn>
      </>}>
      <form id="task-form" onSubmit={save} onKeyDown={(e) => { if ((e.metaKey || e.ctrlKey) && e.key === 'Enter') save(e) }} style={{ display: 'flex', flexDirection: 'column', gap: 14 }}>
        <div style={{ display: 'grid', gridTemplateColumns: 'minmax(0, 1fr) 150px', gap: 12 }}>
          {editing
            ? <Field label={L('Proyecto', 'Project')}><span className="mono" style={{ ...inputStyle, color: 'var(--muted)' }}>{projects.find((p) => p.id === f.project_id)?.name ?? f.project_id}</span></Field>
            : <Field label={L('Proyecto', 'Project')} error={err.project_id} errorKey={errSeq}>
                <select value={f.project_id} onChange={set('project_id')} style={inputStyle}>
                  {projects.map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}
                </select>
              </Field>}
          <Field label={L('Código', 'Code')} error={err.code} errorKey={errSeq} hint={!editing && suggested ? L('sugerido', 'suggested') : undefined}>
            <input className="mono" value={f.code} onChange={set('code')} placeholder={suggested || 'PRJ-001'} style={inputStyle} />
          </Field>
        </div>
        <Field label={L('Título', 'Title')} error={err.title} errorKey={errSeq}>
          <input value={f.title} onChange={set('title')} placeholder={L('Qué hay que conseguir', 'What needs to be accomplished')} style={inputStyle} />
          {!editing && similar.length > 0 && (
            <div role="status" style={{ marginTop: 6, padding: '7px 10px', borderRadius: 7, border: '1px solid rgba(240,180,41,.45)', background: 'rgba(240,180,41,.08)', fontSize: 11.5, display: 'flex', flexDirection: 'column', gap: 3 }}>
              <span style={{ fontWeight: 600, color: '#F0B429' }}>
                {L('Posibles tareas duplicadas (puedes crearla igualmente):', 'Possible duplicate tasks (you can still create it):')}
              </span>
              {similar.map((s) => (
                <span key={s.id} className="mono" style={{ color: 'var(--fg)' }}>
                  {s.code} · {s.title} <span style={{ color: 'var(--muted)' }}>({statusLabel(s.status, lang)})</span>
                </span>
              ))}
            </div>
          )}
        </Field>
        <Field label={L('Descripción', 'Description')} hint={L('Admite Markdown. El agente la usará como objetivo de la tarea.', 'Supports Markdown. The agent will use it as the task goal.')}>
          <textarea value={f.description} onChange={set('description')} rows={6} placeholder={L('Contexto, criterios de aceptación, enlaces…', 'Context, acceptance criteria, links…')} style={{ ...inputStyle, resize: 'vertical', minHeight: 110 }} />
        </Field>
        <Field group label={L('Tipo', 'Type')}>
          <Seg label={L('Tipo', 'Type')} value={f.task_type} onChange={set('task_type')} options={Object.entries(TASK_TYPE).map(([k, v]) => [k, taskTypeLabel(k, lang), v.color])} />
        </Field>
        <Field group label={L('Prioridad', 'Priority')} hint={L('Decide el orden de implementación (Urgente → Baja).', 'Sets the implementation order (Urgent → Low).')}>
          <Seg label={L('Prioridad', 'Priority')} value={f.priority} onChange={set('priority')} options={Object.entries(PRIORITY).map(([k, v]) => [k, priorityLabel(k, lang), v.color])} />
        </Field>
        <Field group label={L('Complejidad', 'Complexity')} hint={L(
          `Decide el tiempo asignado (${hoursRange(f.complexity)}) y si el plan necesita tu aprobación.`,
          `Sets the allotted time (${hoursRange(f.complexity)}) and whether the plan needs your approval.`,
        )}>
          <Seg label={L('Complejidad', 'Complexity')} value={f.complexity} onChange={set('complexity')} options={Object.entries(COMPLEXITY).map(([k, v]) => [k, complexityLabel(k, lang), v.color])} />
        </Field>
        <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(180px, 1fr))', gap: 12 }}>
          <Field label={L('Fase', 'Phase')}>
            <select value={f.status} onChange={set('status')} style={inputStyle}>
              {Object.entries(STATUS).map(([k]) => <option key={k} value={k}>{statusLabel(k, lang)}</option>)}
            </select>
          </Field>
          <Field label={L('Agente', 'Agent')}>
            <select value={f.agent} onChange={set('agent')} style={inputStyle}>
              <option value="">{editing ? L('Sin asignar', 'Unassigned') : L('Automático (por rol y estado)', 'Automatic (by role and state)')}</option>
              {[...new Set([...agentsList, f.agent].filter(Boolean))].map((a) => <option key={a} value={a}>{a}</option>)}
            </select>
          </Field>
          <Field label={L('Rol requerido', 'Required role')}>
            <select value={f.required_role} onChange={set('required_role')} style={inputStyle} title={L('Decide a qué agente se asigna la tarea', 'Decides which agent gets the task')}>
              <option value="">{L('Deducir del tipo y los archivos', 'Infer from type and files')}</option>
              {[...roles, ...(f.required_role && !roles.some((r) => r.id === f.required_role) ? [{ id: f.required_role }] : [])].map((r) => (
                <option key={r.id} value={r.id}>{(lang === 'en' ? r.name_en : r.name_es) || r.id} · {r.id}</option>
              ))}
            </select>
          </Field>
          <Field label="Sprint">
            <input value={f.sprint} onChange={set('sprint')} list="task-sprints-list" placeholder={L('p. ej. Sprint 12', 'e.g. Sprint 12')} style={inputStyle} />
            <datalist id="task-sprints-list">
              {sprints.map((sp) => <option key={sp} value={sp} />)}
            </datalist>
          </Field>
          <Field label={L('Tiempo estimado (h)', 'Estimated time (h)')} error={err.estimated_hours} errorKey={errSeq}>
            <input type="number" min="0" max="2000" step="0.5" value={f.estimated_hours} onChange={set('estimated_hours')} placeholder={String(COMPLEXITY[f.complexity]?.hours[1] ?? 4)} style={inputStyle} />
            {hoursWarn && (
              <div role="status" style={{ marginTop: 6, fontSize: 11.5, color: '#F0B429' }}>
                {hoursWarn.split
                  ? L('Más de 40 h: divide la tarea.', 'Over 40 h: split the task.')
                  : L(`Fuera del rango de complejidad ${complexityLabel(f.complexity, lang).toLowerCase()} (${hoursRange(f.complexity)}): se guarda igualmente.`,
                    `Outside the ${complexityLabel(f.complexity, lang).toLowerCase()} complexity range (${hoursRange(f.complexity)}): it is saved anyway.`)}
              </div>
            )}
          </Field>
        </div>
        <Field label={L('Etiquetas', 'Tags')} hint={L('Separadas por comas. «blocked» marca la tarea como bloqueada.', 'Comma-separated. “blocked” marks the task as blocked.')}>
          <input value={f.tags} onChange={set('tags')} placeholder="ui, offline, blocked" style={inputStyle} />
        </Field>
        <Field label={L('Prerrequisitos', 'Prerequisites')}>
          <input value={f.prerequisites} onChange={set('prerequisites')} placeholder={L('Tareas previas, variables de entorno o herramientas requeridas', 'Prior tasks, environment variables, or required tools')} style={inputStyle} />
        </Field>
        <Field label={L('Fuera de alcance', 'Out of scope')}>
          <input value={f.out_of_scope} onChange={set('out_of_scope')} placeholder={L('Qué no se modificará en esta tarea', 'What will not be modified in this task')} style={inputStyle} />
        </Field>
        <Field label={L('Estrategia de validación', 'Validation strategy')}>
          <input value={f.validation_strategy} onChange={set('validation_strategy')} placeholder={L('Pruebas automatizadas y suites que deben pasar antes de QA', 'Automated tests and suites that must pass before QA')} style={inputStyle} />
        </Field>
      </form>
    </Modal>
  )
}
