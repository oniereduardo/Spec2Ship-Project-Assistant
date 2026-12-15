import { useEffect, useMemo, useState } from 'react'
import { api, qs } from '@/core/api'
import { useData, useLive, useToast } from '@/core/live'
import { useSettings } from '@/core/settings'
import { useScrollLock } from '@/shared/utils/scroll'
import { usePresence } from '@/shared/utils/motion'
import { ResizeHandle, usePanelWidth } from '@/shared/components/Resizable'
import { COLUMNS, COLUMN_TARGET, COMPLEXITY, PRIORITY, STATUS, TASK_TYPE, ago, tint } from '@/shared/utils/util'
import { columnLabel, complexityLabel, priorityLabel, statusLabel, taskTypeLabel, useT } from '@/core/i18n'
import { DEFAULT_FILTERS, countActiveFilters, filterTasks } from '@/features/kanban/utils/taskFilters'
import { useTaskPatch } from '@/features/kanban/utils/useTaskPatch'
import Icon from '@/shared/components/Icons'
import OverlayPortal from '@/shared/components/OverlayPortal'
import Markdown from '@/shared/components/Markdown'
import Chat from '@/features/task-chat/components/Chat'
import TaskForm from '@/features/kanban/components/TaskForm'
import TaskGantt from '@/features/kanban/components/TaskGantt'
import { ReservedFiles, assignmentReason, useRoleLabel } from '@/features/kanban/components/TaskLocks'
import { Btn, GlassTabs, inputStyle } from '@/shared/components/Form'
import { CountUp, Empty, ErrorLine, ProjectIcon } from '@/shared/components/Shared'

export { Empty, ErrorLine }

const LIST_COLS = '136px minmax(280px, 1fr) 76px 136px 86px 96px 96px'

function decorate(t, byId) {
  const p = byId[t.project_id] ?? { short: t.project_id, color: '#8B93A1' }
  const pr = PRIORITY[t.priority] ?? PRIORITY.medium
  const total = t.subtask_total ?? 0
  const done = t.subtask_done ?? 0
  return {
    ...t, p, pr, ref: t.code || `#${t.id}`,
    bars: [0, 1, 2].map((i) => ({ h: 5 + i * 3, c: i < pr.n ? pr.color : 'var(--line)' })),
    pct: total ? Math.round((done / total) * 100) : t.status === 'done' ? 100 : 0,
    sub: total ? `${done}/${total}` : '—',
  }
}
const CX_RANK = { critical: 0, high: 1, medium: 2, low: 3 }
const PR_RANK = { critical: 0, high: 1, medium: 2, low: 3 }
// S2S-107: el orden de implementación lo marca la prioridad; a igual prioridad, primero la de mayor complejidad
const sortT = (a, b) => (PR_RANK[a.priority] ?? 2) - (PR_RANK[b.priority] ?? 2)
  || (CX_RANK[a.complexity] ?? 2) - (CX_RANK[b.complexity] ?? 2)
  || new Date(b.updated_at) - new Date(a.updated_at)

export default function Tasks({ project, projects, byId, configuredAgents = [], arg, go, setCrumb }) {
  const { lang, en, L } = useT()
  const [mode, setMode] = useState(() => { try { return localStorage.getItem('taskMode') || 'kanban' } catch { return 'kanban' } })
  const [filters, setFilters] = useState(() => {
    try { return { ...DEFAULT_FILTERS, ...JSON.parse(localStorage.getItem('taskFilters') || '{}') } } catch { return { ...DEFAULT_FILTERS } }
  })
  const [selecting, setSelecting] = useState(false)
  const [selected, setSelected] = useState(() => new Set())
  const [bulkStatus, setBulkStatus] = useState('')
  const [bulkAgent, setBulkAgent] = useState('__keep__')
  const [bulkBusy, setBulkBusy] = useState(false)
  const live = useLive()
  const [form, setForm] = useState(null)
  const { data, error } = useData(`/api/tasks${qs({ project_id: project === 'all' ? '' : project, limit: 2000 })}`, ['task', 'log', 'test'])
  useEffect(() => { setCrumb(`${L('tareas', 'tasks')} / ${mode}`); try { localStorage.setItem('taskMode', mode) } catch { /* */ } }, [mode, setCrumb, en]) // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => { try { localStorage.setItem('taskFilters', JSON.stringify(filters)) } catch { /* */ } }, [filters])

  const allTasks = useMemo(() => (data ?? []).filter((t) => byId[t.project_id]).map((t) => decorate(t, byId)), [data, byId])
  const sprints = useMemo(() => [...new Set(allTasks.map((t) => t.sprint).filter(Boolean))].sort((a, b) => b.localeCompare(a)), [allTasks])
  const tags = useMemo(() => [...new Set(allTasks.flatMap((t) => t.tags ?? []).filter(Boolean))].sort((a, b) => a.localeCompare(b)), [allTasks])
  const configuredNames = useMemo(() => configuredAgents.map((a) => a.name), [configuredAgents])
  const agentsList = useMemo(() => [...new Set([...(configuredNames.length ? configuredNames : AGENTS), ...allTasks.map((t) => t.agent).filter(Boolean)])], [configuredNames, allTasks])
  const tasks = useMemo(() => filterTasks(allTasks, filters), [allTasks, filters])
  const activeFilters = countActiveFilters(filters)
  const setFilter = (k) => (v) => setFilters((o) => ({ ...o, [k]: v?.target ? v.target.value : v }))
  const clearFilters = () => setFilters({ ...DEFAULT_FILTERS })

  const toggleSelect = (id) => setSelected((prev) => {
    const next = new Set(prev)
    if (next.has(id)) next.delete(id); else next.add(id)
    return next
  })
  const toggleSelecting = () => {
    setSelecting((s) => { if (s) setSelected(new Set()); return !s })
  }
  const selectAllVisible = () => setSelected(new Set(tasks.map((t) => t.id)))
  const clearSelection = () => setSelected(new Set())
  const visibleSelectedIds = useMemo(() => tasks.filter((t) => selected.has(t.id)).map((t) => t.id), [tasks, selected])

  const applyBulk = async () => {
    if (!visibleSelectedIds.length || bulkBusy) return
    const body = { ids: visibleSelectedIds }
    if (bulkStatus) body.status = bulkStatus
    if (bulkAgent !== '__keep__') body.agent = bulkAgent
    if (!body.status && body.agent === undefined) return
    setBulkBusy(true)
    try {
      const r = await api.post('/api/tasks/bulk', body)
      toast(L(`${r.updated} tarea${r.updated === 1 ? '' : 's'} actualizada${r.updated === 1 ? '' : 's'}`, `${r.updated} task${r.updated === 1 ? '' : 's'} updated`))
      if (r.skipped?.length) {
        const refs = r.skipped.map((x) => x.code || `#${x.id}`).join(', ')
        toast(L('Sin cerrar por dependencias abiertas', 'Not closed: open dependencies'), L(`${refs}: ciérralas una a una para confirmarlo.`, `${refs}: close them one by one to confirm.`), true)
      }
      setSelected(new Set()); setBulkStatus(''); setBulkAgent('__keep__')
    } catch (e) { toast(L('No se pudo actualizar', 'Could not update'), e.message, true) } finally { setBulkBusy(false) }
  }

  const examples = allTasks.filter((t) => t.tags?.includes('ejemplo')).length
  const toast = useToast()
  const removeExamples = async () => {
    try { const r = await api.del('/api/actions/seed-examples'); toast(L(`${r.deleted} tareas de ejemplo eliminadas`, `${r.deleted} sample tasks removed`)) } catch (e) { toast(L('No se pudieron quitar', 'Could not remove'), e.message, true) }
  }
  const columns = COLUMNS.map((c) => {
    const ts = tasks.filter((t) => c.statuses.includes(t.status))
      .sort(c.id === 'done' ? (a, b) => new Date(b.completed_at || b.updated_at) - new Date(a.completed_at || a.updated_at) : sortT)
    return { ...c, tasks: ts }
  })
  const order = COLUMNS.flatMap((c) => c.statuses)
  const listRows = tasks.slice().sort((a, b) => order.indexOf(a.status) - order.indexOf(b.status) || sortT(a, b))
  const activeN = tasks.filter((t) => t.status !== 'done').length
  const curName = project === 'all' ? L('Todos los proyectos', 'All projects') : byId[project]?.name
  const flashing = (t) => (Date.now() - (live.flash[t.id] ?? 0) < 2500 ? 'flash' : '')
  const open = (t) => (selecting ? toggleSelect(t.id) : go('tasks', String(t.id)))
  // Mantiene el detalle montado durante su animación de salida.
  const [lastDrawerArg, setLastDrawerArg] = useState(null)
  useEffect(() => { if (arg) setLastDrawerArg(arg) }, [arg])
  const { mounted: drawerMounted, state: drawerState } = usePresence(!!arg, 260)
  useEffect(() => {
    const onKey = (e) => {
      if (e.key !== 'n' || e.metaKey || e.ctrlKey || e.altKey || form || arg) return
      if (/^(INPUT|TEXTAREA|SELECT)$/.test(document.activeElement?.tagName) || document.activeElement?.isContentEditable) return
      e.preventDefault(); setForm({})
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [form, arg])

  const [dragId, setDragId] = useState(null)
  const [dragCol, setDragCol] = useState(null)
  const [droppedId, setDroppedId] = useState(null)

  const patchTask = useTaskPatch()
  const drop = async (e, col) => {
    e.preventDefault()
    const id = Number(e.dataTransfer.getData('text/task'))
    setDragId(null)
    setDragCol(null)
    const t = tasks.find((x) => x.id === id)
    if (t && !col.statuses.includes(t.status)) {
      setDroppedId(id)
      setTimeout(() => setDroppedId((cur) => (cur === id ? null : cur)), 380)
      try {
        await patchTask(id, { status: COLUMN_TARGET[col.id], note: L('Movida desde el tablero', 'Moved from board') })
      } catch (err) { toast(L('No se pudo mover', 'Could not move'), err.message, true) }
    }
  }

  const selStyle = { ...inputStyle, width: 'auto', padding: '5px 9px', fontSize: 12, background: 'var(--card)' }
  const listCols = selecting ? `30px ${LIST_COLS}` : LIST_COLS

  return (
    <section style={{ padding: '16px 20px 24px', display: 'flex', flexDirection: 'column', gap: 12, minWidth: 0 }}>
      <div style={{ display: 'flex', alignItems: 'center', gap: 10, flexWrap: 'wrap' }}>
        <GlassTabs
          value={mode}
          onChange={setMode}
          label={L('Vista del tablero', 'Board view')}
          btnStyle={{ padding: '5px 10px' }}
          options={[
            { id: 'kanban', label: 'Kanban', icon: 'kanban' },
            { id: 'list', label: L('Lista', 'List'), icon: 'list' },
            { id: 'gantt', label: 'Gantt', icon: 'gantt' },
          ]}
        />
        <span className="mono" style={{ fontSize: 11.5, color: 'var(--muted)' }}>
          {activeFilters ? L(`${tasks.length} de ${allTasks.length}`, `${tasks.length} of ${allTasks.length}`) : tasks.length} {L('tareas', 'tasks')} · {activeN} {L('activas', 'active')} · {curName}
        </span>
        {examples > 0 && <button className="hv" onClick={removeExamples} style={{ padding: '4px 10px', borderRadius: 999, border: '1px dashed var(--line)', fontSize: 11.5, color: 'var(--muted)' }}>{L(`Quitar ${examples} tareas de ejemplo`, `Remove ${examples} sample tasks`)}</button>}
        <span style={{ marginLeft: 'auto' }} />
        {allTasks.length > 0 && (
          <button className={`hv ${selecting ? 'seg on' : ''}`} onClick={toggleSelecting} style={{ padding: '6px 11px', borderRadius: 7, border: '1px solid var(--line)', fontSize: 12 }}>
            {selecting ? L('Salir de selección', 'Exit selection') : L('Seleccionar', 'Select')}
          </button>
        )}
        <button className="btnp" onClick={() => setForm({})} title={L('Nueva tarea (n)', 'New task (n)')} disabled={!projects.length} style={{ display: 'inline-flex', alignItems: 'center', gap: 6, padding: '6px 12px', borderRadius: 7, background: 'var(--acc)', color: 'var(--accfg)', fontWeight: 500, fontSize: 12.5 }}>
          <Icon name="plus" size={13} stroke={2.2} />{L('Nueva tarea', 'New task')}
        </button>
      </div>

      {allTasks.length > 0 && (
        <div style={{ display: 'flex', alignItems: 'center', gap: 8, flexWrap: 'wrap' }}>
          <label style={{ display: 'flex', alignItems: 'center', gap: 7, padding: '0 9px', height: 30, borderRadius: 7, border: '1px solid var(--line)', background: 'var(--card)', flex: '1 1 200px', maxWidth: 280 }}>
            <Icon name="search" size={13} stroke={2} style={{ color: 'var(--muted)' }} />
            <span className="sr-only">{L('Buscar tareas', 'Search tasks')}</span>
            <input className="bare-input" value={filters.q} onChange={setFilter('q')} placeholder={L('Buscar por texto o código…', 'Search by text or code…')} style={{ flex: 1, border: 0, outline: 'none', background: 'transparent', fontSize: 12 }} />
          </label>
          <select aria-label={L('Filtrar por agente', 'Filter by agent')} value={filters.agent} onChange={setFilter('agent')} style={selStyle}>
            <option value="">{L('Todos los agentes', 'All agents')}</option>
            {agentsList.map((a) => <option key={a} value={a}>{a}</option>)}
            <option value="__none__">{L('Sin asignar', 'Unassigned')}</option>
          </select>
          <select aria-label={L('Filtrar por prioridad', 'Filter by priority')} value={filters.priority} onChange={setFilter('priority')} style={selStyle}>
            <option value="">{L('Todas las prioridades', 'All priorities')}</option>
            {Object.entries(PRIORITY).map(([k]) => <option key={k} value={k}>{priorityLabel(k, lang)}</option>)}
          </select>
          <select aria-label={L('Filtrar por complejidad', 'Filter by complexity')} value={filters.complexity} onChange={setFilter('complexity')} style={selStyle}>
            <option value="">{L('Todas las complejidades', 'All complexities')}</option>
            {Object.entries(COMPLEXITY).map(([k]) => <option key={k} value={k}>{complexityLabel(k, lang)}</option>)}
          </select>
          {tags.length > 0 && (
            <select aria-label={L('Filtrar por etiqueta', 'Filter by tag')} value={filters.tag} onChange={setFilter('tag')} style={selStyle}>
              <option value="">{L('Todas las etiquetas', 'All tags')}</option>
              {tags.map((tg) => <option key={tg} value={tg}>#{tg}</option>)}
            </select>
          )}
          {sprints.length > 0 && (
            <select aria-label={L('Filtrar por sprint', 'Filter by sprint')} value={filters.sprint} onChange={setFilter('sprint')} style={selStyle}>
              <option value="">{L('Todos los sprints', 'All sprints')}</option>
              {sprints.map((sp) => <option key={sp} value={sp}>{sp}</option>)}
              <option value="__none__">{L('Sin sprint', 'No sprint')}</option>
            </select>
          )}
          {activeFilters > 0 && (
            <button className="hv" onClick={clearFilters} style={{ padding: '4px 10px', borderRadius: 7, border: '1px solid var(--line)', fontSize: 12, color: 'var(--muted)' }}>
              {L('Limpiar', 'Clear')} ({activeFilters})
            </button>
          )}
        </div>
      )}

      {selecting && (
        <div className="fade" style={{ position: 'sticky', top: 8, zIndex: 12, display: 'flex', alignItems: 'center', gap: 10, flexWrap: 'wrap', padding: '9px 12px', borderRadius: 10, border: '1px solid var(--acc)', background: 'var(--card)', boxShadow: '0 10px 30px rgba(0,0,0,.28)' }}>
          <span className="mono" style={{ fontSize: 12, fontWeight: 500 }}>{L(`${visibleSelectedIds.length} seleccionada${visibleSelectedIds.length === 1 ? '' : 's'}`, `${visibleSelectedIds.length} selected`)}</span>
          <button type="button" className="hv" onClick={selectAllVisible} style={{ padding: '4px 8px', borderRadius: 6, border: '1px solid var(--line)', fontSize: 11.5 }}>{L('Todas', 'All')} ({tasks.length})</button>
          {visibleSelectedIds.length > 0 && <button type="button" className="hv" onClick={clearSelection} style={{ padding: '4px 8px', borderRadius: 6, border: '1px solid var(--line)', fontSize: 11.5, color: 'var(--muted)' }}>{L('Ninguna', 'None')}</button>}
          <span style={{ marginLeft: 'auto' }} />
          <select aria-label={L('Mover a fase', 'Move to phase')} value={bulkStatus} onChange={(e) => setBulkStatus(e.target.value)} style={selStyle}>
            <option value="">{L('Mover a…', 'Move to…')}</option>
            {Object.entries(STATUS).map(([k]) => <option key={k} value={k}>{statusLabel(k, lang)}</option>)}
          </select>
          <select aria-label={L('Asignar a agente', 'Assign to agent')} value={bulkAgent} onChange={(e) => setBulkAgent(e.target.value)} style={selStyle}>
            <option value="__keep__">{L('Asignar a…', 'Assign to…')}</option>
            <option value="">{L('Sin asignar', 'Unassigned')}</option>
            {agentsList.map((a) => <option key={a} value={a}>{a}</option>)}
          </select>
          <button type="button" className="btnp" onClick={applyBulk} disabled={!visibleSelectedIds.length || bulkBusy || (!bulkStatus && bulkAgent === '__keep__')}
            style={{ padding: '5px 12px', borderRadius: 7, background: 'var(--acc)', color: 'var(--accfg)', fontWeight: 500, fontSize: 12 }}>
            {bulkBusy ? L('Aplicando…', 'Applying…') : L('Aplicar', 'Apply')}
          </button>
          <button type="button" className="hv" onClick={toggleSelecting} style={{ padding: '5px 9px', borderRadius: 7, color: 'var(--muted)', fontSize: 12 }}>{L('Cancelar', 'Cancel')}</button>
        </div>
      )}

      {error && <ErrorLine text={error} />}

      {data && allTasks.length === 0 ? <EmptyBoard project={project} projects={projects} go={go} onNew={() => setForm({})} /> : data && tasks.length === 0 ? (
        <div style={{ border: '1px dashed var(--line)', borderRadius: 12, padding: 36, textAlign: 'center', display: 'flex', flexDirection: 'column', alignItems: 'center', gap: 10 }}>
          <span style={{ fontWeight: 500 }}>{L('Ninguna tarea coincide con los filtros', 'No tasks match the current filters')}</span>
          <button className="hv" onClick={clearFilters} style={{ padding: '6px 12px', borderRadius: 7, border: '1px solid var(--line)', fontSize: 12.5 }}>{L('Limpiar filtros', 'Clear filters')}</button>
        </div>
      ) : mode === 'kanban' ? (
        <div style={{ overflowX: 'auto', overscrollBehaviorY: 'auto', paddingBottom: 4 }}>
          <div style={{ display: 'grid', gridTemplateColumns: 'repeat(4, minmax(250px, 1fr))', gap: 12, minWidth: 1040, alignItems: 'start' }}>
            {columns.map((col) => (
              <div
                key={col.id}
                className={`kanban-col ${dragCol === col.id ? 'drop-over' : ''}`}
                onDragOver={(e) => { e.preventDefault(); if (dragCol !== col.id) setDragCol(col.id) }}
                onDragLeave={(e) => { if (!e.currentTarget.contains(e.relatedTarget)) setDragCol((c) => (c === col.id ? null : c)) }}
                onDrop={(e) => drop(e, col)}
                style={{ background: 'var(--card)', border: '1px solid var(--line)', borderRadius: 10, display: 'flex', flexDirection: 'column', minHeight: 420 }}
              >
                <div style={{ display: 'flex', alignItems: 'center', gap: 8, padding: '10px 12px', borderBottom: '1px solid var(--line)' }}>
                  <span style={{ width: 8, height: 8, borderRadius: '50%', background: col.color }} />
                  <span className="mono" style={{ fontSize: 11, letterSpacing: '.05em', textTransform: 'uppercase', fontWeight: 500 }}>{columnLabel(col.id, lang)}</span>
                  <span className="mono tnum" style={{ fontSize: 11, color: 'var(--muted)', marginLeft: 'auto', padding: '0 6px', borderRadius: 4, background: 'var(--elev)' }}>{data ? <CountUp value={col.tasks.length} duration={280} /> : '–'}</span>
                </div>
                <div className="scroll-shadows" style={{ padding: 8, display: 'flex', flexDirection: 'column', gap: 8, maxHeight: 'calc(100vh - 230px)', overflowY: 'auto' }}>
                  {!data && Array.from({ length: 3 }).map((_, i) => <div key={i} className="skel" style={{ height: 92 }} />)}
                  {col.tasks.map((t, idx) => {
                    const isChecked = selected.has(t.id)
                    const stagger = tasks.length <= 60 ? 'stagger-item' : ''
                    return (
                      <button
                        key={t.id}
                        draggable={!selecting}
                        onDragStart={(e) => { e.dataTransfer.setData('text/task', String(t.id)); setDragId(t.id) }}
                        onDragEnd={() => { setDragId(null); setDragCol(null) }}
                        className={`card ${stagger} ${flashing(t)} ${dragId === t.id ? 'is-dragging' : ''} ${droppedId === t.id ? 'just-dropped' : ''} ${parseInt(arg, 10) === t.id || isChecked ? 'is-selected' : ''}`}
                        aria-current={parseInt(arg, 10) === t.id || undefined}
                        onClick={() => open(t)}
                        style={{ '--i': idx, textAlign: 'left', width: '100%', background: 'var(--bg)', border: `1px solid ${isChecked ? 'var(--acc)' : 'var(--line)'}`, borderRadius: 8, padding: '10px 12px', display: 'flex', flexDirection: 'column', gap: 8 }}
                      >
                        <span style={{ display: 'flex', alignItems: 'center', flexWrap: 'wrap', columnGap: 8, rowGap: 5, minWidth: 0 }}>
                          {selecting && <input type="checkbox" checked={isChecked} onChange={() => {}} aria-label={L(`Seleccionar ${t.ref}`, `Select ${t.ref}`)} style={{ accentColor: 'var(--acc)', pointerEvents: 'none' }} />}
                          <ProjectIcon project={t.p} size={18} />
                          {t.sprint && <span className="mono" style={{ fontSize: 10, padding: '1px 6px', borderRadius: 4, background: 'var(--elev)', color: 'var(--muted)', flex: 'none', whiteSpace: 'nowrap' }}>{t.sprint}</span>}
                          <CxBadge t={t} lang={lang} />
                          {t.estimated_hours != null && <span className="mono" style={{ fontSize: 10, padding: '1px 6px', borderRadius: 4, background: 'var(--elev)', color: 'var(--muted)', flex: 'none', whiteSpace: 'nowrap' }}>{t.estimated_hours} h</span>}
                          {(t.blocked_by?.length > 0 || t.tags?.includes('blocked')) && (
                            <span role="img" aria-label={L('Bloqueada', 'Blocked')} title={t.blocked_by?.length ? `${L('Bloqueada por', 'Blocked by')}: ${t.blocked_by.map((d) => `${d.code || '#' + d.id} ${d.title}`).join(', ')}` : L('Bloqueada', 'Blocked')}
                              style={{ display: 'inline-flex', color: 'var(--bad)', flex: 'none' }}>
                              <Icon name="lock" size={13} stroke={2} />
                            </span>
                          )}
                          {t.reopened_deps?.length > 0 && <ReopenedDepsBadge deps={t.reopened_deps} L={L} />}
                          {t.review_state === 'pending_review' && (
                            <span role="img" aria-label={L('Plan pendiente de aprobación', 'Plan awaiting approval')} title={L('Plan pendiente de tu aprobación', 'Plan awaiting your approval')}
                              style={{ display: 'inline-flex', color: '#F0883E', flex: 'none' }}>
                              <Icon name="warning" size={13} stroke={2} />
                            </span>
                          )}
                          {/* barras y código van juntos a la derecha; si no caben, bajan a la línea siguiente (nunca se recortan) */}
                          <span style={{ marginLeft: 'auto', display: 'flex', alignItems: 'center', gap: 8, flex: 'none' }}>
                            <PrioBars t={t} lang={lang} />
                            <span className="mono" style={{ fontSize: 10.5, color: 'var(--muted)', whiteSpace: 'nowrap' }}>{t.code || `#${t.id}`}</span>
                          </span>
                        </span>
                        <span style={{ fontSize: 13, fontWeight: 500, lineHeight: 1.4 }}>{t.title}</span>
                        <span style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
                          <span className="pbar-track" style={{ flex: 1, height: 4 }}><span className="pbar-fill" style={{ background: col.color, transform: `scaleX(${Math.max(0, Math.min(1, (t.pct ?? 0) / 100))})` }} /></span>
                          <span className="mono" style={{ fontSize: 10.5, color: 'var(--muted)' }}>{t.sub}</span>
                          <span className="mono" style={{ fontSize: 10.5, color: 'var(--muted)' }}>{ago(t.updated_at, Date.now(), lang)}</span>
                        </span>
                      </button>
                    )
                  })}
                  {data && !col.tasks.length && <div style={{ border: '1px dashed var(--line)', borderRadius: 8, padding: 20, textAlign: 'center', color: 'var(--muted)', fontSize: 12 }}>{L('Sin tareas en esta fase', 'No tasks in this phase')}</div>}
                </div>
              </div>
            ))}
          </div>
        </div>
      ) : mode === 'gantt' ? (
        <TaskGantt
          tasks={tasks}
          arg={arg}
          selecting={selecting}
          selected={selected}
          onOpen={open}
        />
      ) : (
        <div style={{ overflowX: 'auto', overscrollBehaviorY: 'auto', border: '1px solid var(--line)', borderRadius: 10, background: 'var(--card)' }}>
          <div style={{ minWidth: 980 }}>
            <div className="mono" style={{ display: 'grid', gridTemplateColumns: listCols, gap: 14, padding: '10px 16px', fontSize: 10.5, letterSpacing: '.05em', textTransform: 'uppercase', color: 'var(--muted)', borderBottom: '1px solid var(--line)', alignItems: 'center' }}>
              {selecting && <input type="checkbox" aria-label={L('Seleccionar todas', 'Select all')} checked={tasks.length > 0 && visibleSelectedIds.length === tasks.length} onChange={(e) => (e.target.checked ? selectAllVisible() : clearSelection())} style={{ accentColor: 'var(--acc)' }} />}
              <span>ID</span><span>{L('Tarea', 'Task')}</span><span>{L('Proyecto', 'Project')}</span><span>{L('Fase', 'Phase')}</span><span>{L('Prioridad', 'Priority')}</span><span>{L('Subtareas', 'Subtasks')}</span><span style={{ textAlign: 'right' }}>{L('Actualizada', 'Updated')}</span>
            </div>
            {!data && <div style={{ padding: 12 }}>{Array.from({ length: 8 }).map((_, i) => <div key={i} className="skel" style={{ height: 30, marginBottom: 6 }} />)}</div>}
            {listRows.map((t) => {
              const isChecked = selected.has(t.id)
              return (
                <button key={t.id} className={`hv ${flashing(t)} ${parseInt(arg, 10) === t.id || isChecked ? 'is-selected' : ''}`} aria-current={parseInt(arg, 10) === t.id || undefined} onClick={() => open(t)} style={{ width: '100%', display: 'grid', gridTemplateColumns: listCols, gap: 14, padding: '11px 16px', textAlign: 'left', alignItems: 'center', borderBottom: '1px solid var(--line)' }}>
                  {selecting && <input type="checkbox" checked={isChecked} onChange={() => {}} aria-label={L(`Seleccionar ${t.ref}`, `Select ${t.ref}`)} style={{ accentColor: 'var(--acc)', pointerEvents: 'none' }} />}
                  <span className="mono trunc" style={{ fontSize: 11.5, color: 'var(--muted)', minWidth: 0 }}>{t.code ? <>{t.code} <span style={{ opacity: 0.65 }}>· #{t.id}</span></> : `#${t.id}`}</span>
                  <span style={{ fontWeight: 500, display: 'inline-flex', alignItems: 'center', gap: 7, minWidth: 0 }}>
                    <span className="trunc">{t.title}</span>
                    <CxBadge t={t} lang={lang} />
                    {t.estimated_hours != null && <span className="mono" style={{ fontSize: 10, padding: '1px 6px', borderRadius: 4, background: 'var(--elev)', color: 'var(--muted)', flex: 'none' }}>{t.estimated_hours} h</span>}
                    {t.blocked_by?.length > 0 && <span className="mono" style={{ fontSize: 10, padding: '1px 5px', borderRadius: 4, color: 'var(--bad)', border: '1px solid rgba(240,82,82,.35)', flex: 'none' }}>{L('bloqueada por', 'blocked by')} {t.blocked_by.map((d) => d.code || `#${d.id}`).join(', ')}</span>}
                    {t.reopened_deps?.length > 0 && <ReopenedDepsBadge deps={t.reopened_deps} L={L} />}
                  </span>
                  <span style={{ display: 'inline-flex', alignItems: 'center', justifyContent: 'center' }}><ProjectIcon project={t.p} size={22} /></span>
                  <span className="mono" style={{ display: 'inline-flex', alignItems: 'center', gap: 6, fontSize: 11, minWidth: 0 }}><Dot c={STATUS[t.status].color} /><span className="trunc">{statusLabel(t.status, lang)}</span></span>
                  <span style={{ fontSize: 12, color: t.pr.color, whiteSpace: 'nowrap' }}>{priorityLabel(t.priority, lang)}</span>
                  <span className="mono tnum" style={{ fontSize: 11, color: 'var(--muted)', whiteSpace: 'nowrap' }}>{t.sub} · {t.pct}%</span>
                  <span className="mono tnum" style={{ fontSize: 11, color: 'var(--muted)', whiteSpace: 'nowrap', textAlign: 'right' }}>{ago(t.updated_at, Date.now(), lang)}</span>
                </button>
              )
            })}
            {data && !listRows.length && <div style={{ padding: 32, textAlign: 'center', color: 'var(--muted)' }}>{L('Sin tareas para este proyecto', 'No tasks for this project')}</div>}
          </div>
        </div>
      )}

      {drawerMounted && lastDrawerArg && <TaskDrawer id={parseInt(lastDrawerArg, 10)} initialTab={lastDrawerArg.split(':')[1]} state={drawerState} byId={byId} allTasks={allTasks} agentsList={agentsList} onOpenTask={(tid) => go('tasks', String(tid))} onClose={() => go('tasks')} onEdit={(task) => { go('tasks'); setForm({ task }) }} go={go} />}
      {form && <TaskForm task={form.task} projects={projects} agentsList={agentsList} defaultProject={project !== 'all' ? project : undefined}
        onClose={() => setForm(null)} onSaved={(t) => { if (!form.task) go('tasks', String(t.id)) }} onDeleted={() => go('tasks')} />}
    </section>
  )
}

function EmptyBoard({ project, projects, go, onNew }) {
  const { L } = useT()
  const toast = useToast()
  const { settings } = useSettings()
  const [busy, setBusy] = useState(false)
  const target = project !== 'all' ? project : projects[0]?.id
  const cmd = `~/.ai-orchestrator/bin/orch task new "${L('Añadir biometría al pago', 'Add biometric payment')}" -p ${target ?? 'mi-proyecto'}`
  const agents = Object.entries(settings.agents_seen ?? {})
  const seed = async () => {
    if (!target) { toast(L('Registra antes un proyecto', 'Register a project first'), L('Ajustes · Añadir proyecto', 'Settings · Add project'), true); return }
    setBusy(true)
    try { const r = await api.post('/api/actions/seed-examples', { project_id: target }); toast(L(`${r.created.length} tareas cargadas`, `${r.created.length} sample tasks loaded`), L('datos de ejemplo · etiqueta «ejemplo»', 'sample data · tag “ejemplo”')) }
    catch (e) { toast(L('No se pudieron cargar', 'Could not load samples'), e.message, true) } finally { setBusy(false) }
  }
  return (
    <div style={{ border: '1px solid var(--line)', borderRadius: 12, background: 'var(--card)', padding: '56px 24px', display: 'flex', flexDirection: 'column', alignItems: 'center', gap: 18, textAlign: 'center' }}>
      <div aria-hidden="true" style={{ display: 'flex', gap: 8, alignItems: 'flex-start', opacity: 0.9 }}>
        {COLUMNS.map((c, i) => (
          <div key={c.id} style={{ width: 74, height: 92, border: '1.5px dashed var(--line)', borderRadius: 8, padding: 8, display: 'flex', flexDirection: 'column', gap: 6 }}>
            <span style={{ height: 6, width: `${[60, 70, 50, 65][i]}%`, borderRadius: 3, background: c.color, opacity: 0.5 }} />
            {i === 0 && <span style={{ height: 22, borderRadius: 5, background: 'var(--elev)' }} />}
          </div>
        ))}
      </div>
      <div style={{ display: 'flex', flexDirection: 'column', gap: 6, maxWidth: 520 }}>
        <h2 style={{ margin: 0, fontSize: 18, fontWeight: 600, letterSpacing: '-.01em' }}>{L('El agente aún no ha creado tareas', 'No tasks created yet')}</h2>
        <p style={{ margin: 0, color: 'var(--muted)', lineHeight: 1.6 }}>{L('Las tareas aparecen aquí en cuanto un agente empieza a trabajar. Lánzale un encargo desde tu IDE o desde la ventana de chat en la pantalla Agentes y verás cómo se mueve por las cuatro fases.', 'Tasks appear here as soon as an agent starts working. Assign a task from your IDE or chat on Agents screen and watch it move through all four phases.')}</p>
      </div>
    </div>
  )
}

function ReopenedDepsBadge({ deps, L }) {
  const refs = deps.map((d) => d.code || `#${d.id}`)
  return (
    <span className="mono" title={`${L('Cerrada con dependencias reabiertas', 'Closed with reopened dependencies')}: ${deps.map((d) => `${d.code || '#' + d.id} ${d.title}`).join(', ')}`}
      style={{ fontSize: 10, padding: '1px 6px', borderRadius: 4, color: 'var(--warn)', border: '1px solid rgba(210,153,34,.4)', whiteSpace: 'nowrap', overflow: 'hidden', textOverflow: 'ellipsis', minWidth: 0, flex: 'none' }}>
      {L('dep. reabierta', 'dep. reopened')} {refs.slice(0, 2).join(', ')}{refs.length > 2 ? ` +${refs.length - 2}` : ''}
    </span>
  )
}

export function Dot({ c, s = 6 }) {
  return <span style={{ width: s, height: s, borderRadius: '50%', background: c, flex: 'none', display: 'inline-block' }} />
}
export function ProjBadge({ p }) {
  return (
    <span className="mono" title={p.name || p.short} style={{ display: 'inline-flex', alignItems: 'center', gap: 6, fontSize: 10.5, padding: '2px 7px 2px 6px', borderRadius: 5, background: tint(p.color, 0.14), color: 'var(--fg)', whiteSpace: 'nowrap', minWidth: 0, flex: '0 1 auto' }}>
      <Dot c={p.color} /><span style={{ overflow: 'hidden', textOverflow: 'ellipsis', minWidth: 0 }}>{p.short}</span>
    </span>
  )
}
function CxBadge({ t, lang, long = false }) {
  const cx = COMPLEXITY[t.complexity] ? t.complexity : 'medium'
  const c = COMPLEXITY[cx]
  const word = lang === 'en' ? 'Complexity' : 'Complejidad'
  return (
    <span className="mono" title={`${word} ${complexityLabel(cx, lang).toLowerCase()}`}
      style={{ fontSize: 10, padding: '1px 6px', borderRadius: 4, background: tint(c.color, 0.14), color: c.color, flex: 'none', whiteSpace: 'nowrap' }}>
      {long ? `${word}: ${complexityLabel(cx, lang)}` : complexityLabel(cx, lang)}
    </span>
  )
}

function PrioBadge({ t, lang, long = false }) {
  const pr = PRIORITY[t.priority] ? t.priority : 'medium'
  const p = PRIORITY[pr]
  const word = lang === 'en' ? 'Priority' : 'Prioridad'
  return (
    <span className="mono" title={`${word} ${priorityLabel(pr, lang).toLowerCase()}`}
      style={{ fontSize: 10, padding: '1px 6px', borderRadius: 4, background: tint(p.color, 0.14), color: p.color, flex: 'none', whiteSpace: 'nowrap' }}>
      {long ? `${word}: ${priorityLabel(pr, lang)}` : priorityLabel(pr, lang)}
    </span>
  )
}

function PrioBars({ t, lang }) {
  return (
    <span style={{ marginLeft: 'auto', flex: 'none', display: 'flex', alignItems: 'flex-end', gap: 2, height: 11 }} role="img" aria-label={`${lang === 'en' ? 'Priority' : 'Prioridad'} ${priorityLabel(t.priority, lang).toLowerCase()}`}>
      {t.bars.map((b, i) => <span key={i} style={{ width: 3, height: b.h, borderRadius: 1, background: b.c }} />)}
    </span>
  )
}

// ===================== Drawer =====================
const EV = {
  handoff: { icon: 'handoff', label: 'relevo', en: 'handoff', fg: '#7C7CF0', bg: 'rgba(124,124,240,.14)' },
  status: { icon: 'check', label: 'estado', en: 'status', fg: '#4C8DFF', bg: 'rgba(76,141,255,.12)' },
  plan: { icon: 'list', label: 'plan', en: 'plan', fg: '#8B93A1', bg: 'var(--elev)' },
  decision: { icon: 'info', label: 'decisión', en: 'decision', fg: '#D29922', bg: 'rgba(210,153,34,.12)' },
  // S2S-099: entrega del contexto de la memoria a un agente (Memory-First)
  context: { icon: 'network', label: 'memoria', en: 'memory', fg: '#22B8CF', bg: 'rgba(34,184,207,.12)' },
}
function evStyle(l, en) {
  if (l.kind === 'test') return l.level === 'success' ? { icon: 'flask', label: 'test', fg: '#2FB67C', bg: 'rgba(47,182,124,.12)' } : { icon: 'flask', label: 'test', fg: '#F05252', bg: 'rgba(240,82,82,.12)' }
  if (l.level === 'error') return { icon: 'info', label: l.kind, fg: '#F05252', bg: 'rgba(240,82,82,.12)' }
  const hit = EV[l.kind]
  if (hit) return { ...hit, label: en ? hit.en : hit.label }
  return { icon: 'info', label: l.kind, fg: 'var(--muted)', bg: 'var(--elev)' }
}
function splitFiles(f) {
  if (!f) return []
  const arr = Array.isArray(f) ? f : String(f).split(',')
  return arr.map((x) => x.replace(/[`*]/g, '').trim()).filter((x) => x && x.length < 200)
}

function planMarkdown(t, en) {
  if (t.plan) return t.plan
  return en
    ? `> [!NOTE]\n> No technical plan recorded yet for this task. Showing the goal instead.\n\n## Goal\n\n${t.description || 'No description.'}`
    : `> [!NOTE]\n> El agente aún no registró un plan técnico para esta tarea. Se muestra el objetivo.\n\n## Objetivo\n\n${t.description || 'Sin descripción.'}`
}

function Subtasks({ t }) {
  const { lang, L } = useT()
  const toast = useToast()
  const [title, setTitle] = useState('')
  const [busy, setBusy] = useState(false)
  const add = async (e) => {
    e.preventDefault()
    if (!title.trim() || busy) return
    setBusy(true)
    try { await api.post(`/api/tasks/${t.id}/subtasks`, { title: title.trim() }); setTitle('') } catch (e2) { toast(L('No se pudo añadir', 'Could not add'), e2.message, true) } finally { setBusy(false) }
  }
  const patchTask = useTaskPatch()
  const toggle = (s) => patchTask(s.id, { status: s.status === 'done' ? 'pending' : 'done', note: L('Marcada desde el panel', 'Toggled from dashboard') }).catch((e) => toast(L('No se pudo cambiar', 'Could not update'), e.message, true))
  const done = t.subtasks.filter((s) => s.status === 'done').length
  return (
    <section aria-label={L('Subtareas', 'Subtasks')} style={{ display: 'flex', flexDirection: 'column', gap: 4, marginBottom: 18, paddingBottom: 14, borderBottom: '1px solid var(--line)' }}>
      <span style={{ fontSize: 10.5, color: 'var(--muted)', letterSpacing: '.06em', textTransform: 'uppercase', marginBottom: 2 }}>{L('Subtareas', 'Subtasks')} <span className="mono">{done}/{t.subtasks.length}</span></span>
      {t.subtasks.map((s) => (
        <label key={s.id} className="hv" style={{ display: 'flex', alignItems: 'center', gap: 9, padding: '5px 6px', margin: '0 -6px', borderRadius: 6, cursor: 'pointer' }}>
          <input type="checkbox" checked={s.status === 'done'} onChange={() => toggle(s)} style={{ accentColor: 'var(--acc)', width: 15, height: 15, flex: 'none' }} />
          <span style={{ flex: 1, minWidth: 0, display: 'flex', flexDirection: 'column', gap: 2 }}>
            <span style={{ textDecoration: s.status === 'done' ? 'line-through' : 'none', color: s.status === 'done' ? 'var(--muted)' : 'var(--fg)' }}>{s.title}</span>
            {s.validation && !s.title?.includes('Validación rápida:') && <span className="mono" style={{ fontSize: 10.5, color: 'var(--muted)' }}>→ {L('Validación rápida', 'Quick validation')}: {s.validation}</span>}
          </span>
          {s.agent && <span className="mono" style={{ fontSize: 10.5, color: 'var(--muted)' }}>{s.agent}</span>}
          {s.status !== 'done' && s.status !== 'pending' && <span className="mono" style={{ fontSize: 10.5, color: STATUS[s.status]?.color }}>{statusLabel(s.status, lang)}</span>}
        </label>
      ))}
      <form onSubmit={add} style={{ display: 'flex', gap: 6, marginTop: 4 }}>
        <label className="sr-only" htmlFor={`sub-${t.id}`}>{L('Nueva subtarea', 'New subtask')}</label>
        <input id={`sub-${t.id}`} value={title} onChange={(e) => setTitle(e.target.value)} placeholder={L('Añadir subtarea…', 'Add subtask…')} style={{ ...inputStyle, padding: '5px 9px', fontSize: 12.5 }} />
        <Btn type="submit" disabled={!title.trim()} loading={busy} style={{ padding: '4px 10px', borderRadius: 6, fontSize: 12, flex: 'none' }}>{L('Añadir', 'Add')}</Btn>
      </form>
    </section>
  )
}

function Dependencies({ t, allTasks, onOpenTask }) {
  const { lang, L } = useT()
  const toast = useToast()
  const [pick, setPick] = useState('')
  const [busy, setBusy] = useState(false)
  const [depError, setDepError] = useState('')
  const blockedBy = t.blocked_by ?? []
  const blocks = t.blocks ?? []
  const existing = new Set([t.id, ...blockedBy.map((d) => d.id)])
  const candidates = (allTasks ?? []).filter((x) => !existing.has(x.id))

  const add = async (e) => {
    e.preventDefault()
    if (!pick || busy) return
    setBusy(true)
    setDepError('')
    try {
      await api.post(`/api/tasks/${t.id}/deps`, { depends_on_id: Number(pick) })
      setPick('')
      toast(L('Dependencia añadida', 'Dependency added'))
    } catch (e2) {
      setDepError(e2.message)
      toast(L('No se pudo añadir', 'Could not add'), e2.message, true)
    } finally { setBusy(false) }
  }
  const remove = async (depId) => {
    try { await api.del(`/api/tasks/${t.id}/deps/${depId}`); toast(L('Dependencia quitada', 'Dependency removed')) }
    catch (e2) { toast(L('No se pudo quitar', 'Could not remove'), e2.message, true) }
  }

  return (
    <section aria-label={L('Dependencias', 'Dependencies')} style={{ display: 'flex', flexDirection: 'column', gap: 6, marginBottom: 18, paddingBottom: 14, borderBottom: '1px solid var(--line)' }}>
      <span style={{ fontSize: 10.5, color: 'var(--muted)', letterSpacing: '.06em', textTransform: 'uppercase' }}>
        {t.status === 'done' ? L('Depende de', 'Depends on') : L('Bloqueada por', 'Blocked by')} <span className="mono">{blockedBy.filter((d) => d.status !== 'done').length}/{blockedBy.length}</span>
      </span>
      {blockedBy.map((d) => (
        <div key={d.id} style={{ display: 'flex', alignItems: 'center', gap: 8, padding: '4px 6px', margin: '0 -6px', borderRadius: 6 }}>
          <Dot c={STATUS[d.status]?.color ?? '#8B93A1'} />
          <button type="button" className="hv" onClick={() => onOpenTask(d.id)} style={{ flex: 1, minWidth: 0, textAlign: 'left', display: 'flex', alignItems: 'center', gap: 8, padding: '2px 4px', borderRadius: 4 }}>
            <span className="mono" style={{ fontSize: 11, color: 'var(--muted)', flex: 'none' }}>{d.code || `#${d.id}`}</span>
            <span className="trunc" style={{ textDecoration: d.status === 'done' ? 'line-through' : 'none', color: d.status === 'done' ? 'var(--muted)' : 'var(--fg)' }}>{d.title}</span>
          </button>
          <span className="mono" style={{ fontSize: 10, color: d.status === 'done' ? '#2FB67C' : '#F05252' }}>{d.status === 'done' ? L('resuelta', 'resolved') : statusLabel(d.status, lang)}</span>
          <button type="button" className="hv" aria-label={L(`Quitar dependencia ${d.code || d.id}`, `Remove dependency ${d.code || d.id}`)} onClick={() => remove(d.id)} style={{ padding: '2px 6px', borderRadius: 4, color: 'var(--muted)', fontSize: 12 }}>×</button>
        </div>
      ))}
      <form onSubmit={add} style={{ display: 'flex', gap: 6, marginTop: 2 }}>
        <select aria-label={L('Añadir tarea bloqueante', 'Add blocking task')} value={pick} onChange={(e) => { setPick(e.target.value); setDepError('') }} style={{ ...inputStyle, padding: '5px 8px', fontSize: 12 }}>
          <option value="">{L('Añadir «bloqueada por»…', 'Add “blocked by”…')}</option>
          {candidates.map((c) => <option key={c.id} value={c.id}>{c.ref} · {c.title}</option>)}
        </select>
        <Btn type="submit" disabled={!pick} loading={busy} style={{ padding: '4px 10px', borderRadius: 6, fontSize: 12, flex: 'none' }}>{L('Añadir', 'Add')}</Btn>
      </form>
      {depError && (
        <div role="alert" style={{ padding: '7px 10px', borderRadius: 7, border: '1px solid rgba(210,153,34,.45)', background: 'rgba(210,153,34,.09)', color: 'var(--warn)', fontSize: 12 }}>
          {depError}
        </div>
      )}
      {blocks.length > 0 && (
        <div style={{ display: 'flex', alignItems: 'center', gap: 6, flexWrap: 'wrap', marginTop: 4 }}>
          <span style={{ fontSize: 11, color: 'var(--muted)' }}>{L('Bloquea a:', 'Blocks:')}</span>
          {blocks.map((b) => (
            <button key={b.id} type="button" className="hv mono" onClick={() => onOpenTask(b.id)} style={{ fontSize: 11, padding: '2px 7px', borderRadius: 5, border: '1px solid var(--line)', color: 'var(--fg)' }}>
              {b.code || `#${b.id}`} ↗
            </button>
          ))}
        </div>
      )}
    </section>
  )
}

const AGENTS = ['Claude Code', 'Antigravity', 'OpenCode']

// Ancho mínimo del detalle: por debajo, las pestañas (Plan, Archivos, Commits…) no caben en una línea.
const DRAWER_MIN_WIDTH = 600

export function TaskTabBadge({ tabKey, value }) {
  if (value === '' || value == null) return null
  if (tabKey === 'chat') {
    return (
      <span
        className="mono tnum"
        style={{
          minWidth: 17,
          height: 17,
          padding: '0 4.5px',
          borderRadius: 999,
          background: '#F05252',
          color: '#FFFFFF',
          fontSize: 10,
          fontWeight: 700,
          lineHeight: 1,
          display: 'inline-flex',
          alignItems: 'center',
          justifyContent: 'center',
        }}
      >
        {value}
      </span>
    )
  }
  return <span className="mono" style={{ fontSize: 10.5, color: 'var(--muted)' }}>{value}</span>
}

function TaskDrawer({ id, initialTab, state = 'open', byId, allTasks, agentsList = AGENTS, onOpenTask, onClose, onEdit, go }) {
  const { lang, en, L } = useT()
  const [tab, setTab] = useState(initialTab || 'plan')
  const [review, setReview] = useState(null)
  const [comment, setComment] = useState('')
  const [reviewing, setReviewing] = useState(false)
  const toast = useToast()
  const roleLabel = useRoleLabel()
  const { data: t, error } = useData(`/api/tasks/${id}`, ['task', 'log', 'test', 'message'])
  const assignedWhy = assignmentReason(t)
  const { data: commitsData, error: commitsError } = useData(`/api/tasks/${id}/commits`, ['task', 'repo'])
  useScrollLock()
  const panel = usePanelWidth('task-drawer', { initial: 580, min: DRAWER_MIN_WIDTH, max: () => window.innerWidth - 80 })
  useEffect(() => {
    const onKey = (e) => e.key === 'Escape' && !document.querySelector('[role=dialog][aria-modal=true]') && onClose()
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [onClose])

  const p = t ? byId[t.project_id] ?? { short: t.project_id, color: '#8B93A1' } : null
  const files = t ? [...new Set([...splitFiles(t.files), ...t.logs.flatMap((l) => splitFiles(l.data?.files)), ...(commitsData?.files ?? [])])] : []
  const doneSubs = t ? t.subtasks.filter((s) => s.status === 'done').length : 0
  const last = t?.tests?.[0]
  const unread = t ? t.messages.filter((m) => m.recipient === 'Usuario' && !m.read_at).length : 0
  const sendReview = async (decision) => {
    setReviewing(true)
    try {
      await api.post(`/api/tasks/${id}/review`, { decision, comment })
      toast(
        decision === 'approve' ? L('Plan aprobado', 'Plan approved') : L('Cambios enviados al agente', 'Changes sent to agent'),
        decision === 'approve' ? L('la tarea pasa a Implementación', 'task moved to Implementation') : L(`${t.agent || 'el agente'} lo verá al revisar sus mensajes`, `${t.agent || 'the agent'} will see it in its inbox`)
      )
      setReview(null); setComment('')
    } catch (e) { toast(L('No se pudo enviar la revisión', 'Could not submit review'), e.message, true) } finally { setReviewing(false) }
  }
  const sendMessage = (body, recipient, extra = {}) => {
    const payload = { body, recipient, ...extra, task_id: id }
    if (extra?.reply_to && !payload.kind) payload.kind = 'answer'
    return api.post('/api/messages', payload).then(() => toast(
      extra?.reply_to ? L('Respuesta enviada', 'Reply sent') : L('Mensaje enviado', 'Message sent'),
      `${L('para', 'to')} ${recipient === '*' ? L('cualquier agente', 'any agent') : recipient}`
    ))
  }
  const tabs = [
    ['plan', L('Plan técnico', 'Technical plan'), ''],
    ['files', L('Archivos', 'Files'), files.length],
    ['commits', 'Commits', commitsData ? (commitsData.commits?.length ?? 0) : ''],
    ['tests', 'Tests', t?.tests.length ?? ''],
    ['chat', L('Conversación', 'Chat'), unread ? (unread > 99 ? '99+' : unread) : ''],
    ['activity', L('Actividad', 'Activity'), t?.logs.length ?? ''],
  ]

  return (
    <OverlayPortal>
      <div className="panel-backdrop panel-backdrop--fixed" data-state={state} onClick={onClose} style={{ zIndex: 50 }} />
      <aside className="liquid-glass panel-overlay panel-overlay--flush" data-state={state} role="dialog" aria-label={L('Detalle de tarea', 'Task details')} style={{ position: 'fixed', top: 0, right: 0, bottom: 0, width: `min(${panel.width}px, 100vw)`, minWidth: `min(${DRAWER_MIN_WIDTH}px, 100vw)`, zIndex: 51, display: 'flex', flexDirection: 'column', overflow: 'hidden' }}>
        <ResizeHandle panel={panel} label={L('Cambiar el ancho del detalle de la tarea', 'Resize task drawer')} />
        <div style={{ padding: '16px 20px 0', display: 'flex', flexDirection: 'column', gap: 10 }}>
          <div style={{ display: 'flex', alignItems: 'center', gap: 8, flexWrap: 'wrap' }}>
            {t && <>
              <span className="mono" style={{ fontSize: 11.5, color: 'var(--muted)' }}>{t.code || `#${t.id}`}</span>
              <ProjectIcon project={p} size={18} />
              <span className="mono" style={{ display: 'inline-flex', alignItems: 'center', gap: 6, fontSize: 10.5, padding: '2px 7px', borderRadius: 5, border: '1px solid var(--line)' }}><Dot c={STATUS[t.status].color} />{statusLabel(t.status, lang)}</span>
              {t.task_type && TASK_TYPE[t.task_type] && <span className="mono" style={{ fontSize: 10.5, padding: '2px 7px', borderRadius: 5, background: tint(TASK_TYPE[t.task_type].color, 0.14), color: TASK_TYPE[t.task_type].color }}>{taskTypeLabel(t.task_type, lang)}</span>}
              <PrioBadge t={t} lang={lang} long />
              <CxBadge t={t} lang={lang} long />
            </>}
            <div style={{ display: 'flex', alignItems: 'center', gap: 6, marginLeft: 'auto', flexShrink: 0 }}>
              {t && <button className="hv" onClick={() => onEdit(t)} style={{ display: 'inline-flex', alignItems: 'center', gap: 6, padding: '4px 10px', borderRadius: 7, border: '1px solid var(--line)', fontSize: 12, whiteSpace: 'nowrap' }}><Icon name="edit" size={13} />{L('Editar', 'Edit')}</button>}
              <button className="hv" onClick={onClose} aria-label={L('Cerrar', 'Close')} style={{ width: 30, height: 30, borderRadius: 7, display: 'grid', placeItems: 'center', flexShrink: 0 }}><Icon name="close" size={15} stroke={2} /></button>
            </div>
          </div>
          {t ? <h2 style={{ margin: 0, fontSize: 18, fontWeight: 600, letterSpacing: '-.01em', lineHeight: 1.35 }}>{t.title}</h2> : <div className="skel" style={{ height: 24, width: '70%' }} />}
          {t && (
            <div className="mono" style={{ display: 'flex', gap: 16, fontSize: 11, color: 'var(--muted)', flexWrap: 'wrap' }}>
              <span>{L('subtareas', 'subtasks')} {doneSubs}/{t.subtasks.length}</span><span>{L('actualizada', 'updated')} {ago(t.updated_at, Date.now(), lang)}</span><span title={assignedWhy ? L(`Asignada automáticamente: ${assignedWhy}`, `Assigned automatically: ${assignedWhy}`) : undefined}>{L('agente', 'agent')}: {t.agent || '—'}{assignedWhy && <span style={{ color: '#A5A5F5' }}> · auto</span>}</span>
              {t.required_role && <span title={L('Rol requerido: decide a qué agente se asigna', 'Required role: decides which agent gets it')}>{L('rol', 'role')}: {roleLabel(t.required_role)}</span>}
              {t.sprint && <span>sprint: {t.sprint}</span>}
              {t.estimated_hours != null && <span>{L('estimado', 'estimate')}: {t.estimated_hours} h</span>}
              {t.review_state === 'approved' && <span style={{ color: 'var(--ok)' }}>✓ {L('plan aprobado', 'plan approved')}</span>}
            </div>
          )}
          {t && (t.blocked_by ?? []).some((d) => d.status !== 'done') && (t.status === 'done' ? (
            <div className="mono" role="note" style={{ fontSize: 11.5, padding: '7px 10px', borderRadius: 7, border: '1px solid rgba(210,153,34,.4)', background: 'rgba(210,153,34,.08)', color: 'var(--warn)' }}>
              {L('Cerrada con dependencias reabiertas:', 'Closed with reopened dependencies:')} {(t.blocked_by ?? []).filter((d) => d.status !== 'done').map((d) => `${d.code || `#${d.id}`} (${statusLabel(d.status, lang)})`).join(', ')}
            </div>
          ) : (
            <div className="mono" style={{ fontSize: 11.5, padding: '7px 10px', borderRadius: 7, border: '1px solid rgba(240,82,82,.4)', background: 'rgba(240,82,82,.08)', color: 'var(--bad)' }}>
              {L('Bloqueada por', 'Blocked by')} {(t.blocked_by ?? []).filter((d) => d.status !== 'done').map((d) => d.code || `#${d.id}`).join(', ')}
            </div>
          ))}
          {t?.review_state === 'pending_review' && (
            <div className="fade" role="region" aria-label={L('Revisión del plan', 'Plan review')} style={{ border: '1px solid rgba(124,124,240,.45)', background: 'rgba(124,124,240,.08)', borderRadius: 9, padding: '10px 12px', display: 'flex', flexDirection: 'column', gap: 8 }}>
              <div style={{ display: 'flex', alignItems: 'center', gap: 8, flexWrap: 'wrap' }}>
                <span className="mono" style={{ fontSize: 10, padding: '2px 6px', borderRadius: 4, background: 'rgba(124,124,240,.18)', color: '#A5A5F5' }}>{L('APROBAR', 'APPROVE')}</span>
                <span style={{ fontWeight: 500, flex: 1 }}>{L(`Plan listo para revisar · ${t.agent || 'el agente'} espera tu visto bueno`, `Plan ready for review · ${t.agent || 'the agent'} awaits your approval`)}</span>
                {tab !== 'plan' && <button className="hv" onClick={() => setTab('plan')} style={{ padding: '4px 9px', borderRadius: 6, border: '1px solid var(--line)', fontSize: 12 }}>{L('Ver plan', 'View plan')}</button>}
                <button className="hv" onClick={() => setReview(review ? null : 'changes')} disabled={reviewing} style={{ padding: '4px 10px', borderRadius: 6, border: '1px solid rgba(210,153,34,.5)', color: 'var(--warn)', fontSize: 12 }}>{L('Pedir cambios', 'Request changes')}</button>
                <button className="btnp" onClick={() => sendReview('approve')} disabled={reviewing} style={{ padding: '4px 12px', borderRadius: 6, background: 'var(--acc)', color: 'var(--accfg)', fontWeight: 500, fontSize: 12 }}>{L('Aprobar', 'Approve')}</button>
              </div>
              {review === 'changes' && (
                <div className="fade" style={{ display: 'flex', flexDirection: 'column', gap: 6 }}>
                  <label htmlFor="review-comment" className="sr-only">{L('Cambios que pides', 'Requested changes')}</label>
                  <textarea id="review-comment" autoFocus rows={3} value={comment} onChange={(e) => setComment(e.target.value)}
                    onKeyDown={(e) => { if ((e.metaKey || e.ctrlKey) && e.key === 'Enter') { e.preventDefault(); if (comment.trim()) sendReview('changes') } }}
                    placeholder={L('Qué debe cambiar el agente en el plan…', 'What should the agent change in the plan…')} style={{ width: '100%', resize: 'vertical', borderRadius: 7, border: '1px solid var(--line)', background: 'var(--bg)', padding: '8px 10px', outline: 'none' }} />
                  <div style={{ display: 'flex', justifyContent: 'flex-end', gap: 6 }}>
                    <button className="hv" onClick={() => setReview(null)} style={{ padding: '4px 10px', borderRadius: 6, fontSize: 12, color: 'var(--muted)' }}>{L('Cancelar', 'Cancel')}</button>
                    <button className="btnp" onClick={() => sendReview('changes')} disabled={!comment.trim() || reviewing} style={{ padding: '4px 12px', borderRadius: 6, background: '#D29922', color: '#0B0D11', fontWeight: 500, fontSize: 12 }}>{L('Enviar cambios', 'Send changes')}</button>
                  </div>
                </div>
              )}
            </div>
          )}
          {t?.review_state === 'changes_requested' && (
            <div className="mono" style={{ fontSize: 11.5, padding: '7px 10px', borderRadius: 7, border: '1px solid rgba(210,153,34,.4)', background: 'rgba(210,153,34,.08)', color: 'var(--warn)' }}>
              {L(`Cambios pedidos ${ago(t.reviewed_at, Date.now(), lang)} · esperando un nuevo plan de ${t.agent || 'el agente'}`, `Changes requested ${ago(t.reviewed_at, Date.now(), lang)} · waiting for a revised plan from ${t.agent || 'the agent'}`)}
            </div>
          )}
          <div style={{ display: 'flex', gap: 2, marginTop: 6, flexWrap: 'nowrap', overflowX: 'auto', scrollbarWidth: 'none' }} role="tablist">
            {tabs.map(([k, label, n]) => (
              <button key={k} role="tab" aria-selected={tab === k} onClick={() => setTab(k)} style={{ flex: 'none', display: 'inline-flex', alignItems: 'center', gap: 6, whiteSpace: 'nowrap', padding: '9px 11px', borderBottom: `2px solid ${tab === k ? 'var(--acc)' : 'transparent'}`, color: tab === k ? 'var(--fg)' : 'var(--muted)', fontWeight: 500 }}>
                <span>{label}</span>
                <TaskTabBadge tabKey={k} value={n} />
              </button>
            ))}
          </div>
        </div>
        <div style={{ flex: 1, overflowY: tab === 'chat' ? 'hidden' : 'auto', borderTop: '1px solid var(--line)', padding: tab === 'chat' ? 0 : 20, display: tab === 'chat' ? 'flex' : undefined, flexDirection: tab === 'chat' ? 'column' : undefined, minHeight: tab === 'chat' ? 0 : undefined }}>
          {error && <ErrorLine text={error} />}
          {!t && !error && Array.from({ length: 6 }).map((_, i) => <div key={i} className="skel" style={{ height: 18, marginBottom: 10, width: `${90 - i * 8}%` }} />)}
          {t && tab === 'plan' && <Dependencies t={t} allTasks={allTasks} onOpenTask={onOpenTask} />}
          {t && tab === 'plan' && <Subtasks t={t} />}
          {t && tab === 'plan' && <Markdown source={planMarkdown(t, en)} projectId={t.project_id} onCopy={() => toast(L('Bloque copiado', 'Snippet copied'), L('portapapeles', 'clipboard'))} />}
          {t && tab === 'files' && <ReservedFiles t={t} onOpenTask={onOpenTask} />}
          {t && tab === 'files' && (files.length ? (
            <div style={{ border: '1px solid var(--line)', borderRadius: 9, overflow: 'hidden' }}>
              {files.map((f) => (
                <div key={f} style={{ display: 'flex', alignItems: 'center', gap: 10, padding: '9px 12px', borderBottom: '1px solid var(--line)', background: 'var(--bg)' }}>
                  <span className="mono" style={{ width: 18, height: 18, borderRadius: 4, display: 'grid', placeItems: 'center', fontSize: 10.5, fontWeight: 600, background: 'rgba(76,141,255,.16)', color: 'var(--info)', flex: 'none' }}>M</span>
                  <span className="mono trunc" style={{ flex: 1, fontSize: 12 }} title={f}>{f}</span>
                </div>
              ))}
            </div>
          ) : <Empty text={L('Ningún archivo registrado. Se cargan desde los commits vinculados o al cerrar/relevar la tarea (--files).', 'No files recorded yet. Loaded from linked commits or when closing/handing off the task (--files).')} />)}
          {t && tab === 'commits' && <CommitsTab data={commitsData} error={commitsError} task={t} onCopy={(h) => { try { navigator.clipboard.writeText(h) } catch { /* */ } toast(L('Código de commit copiado', 'Commit hash copied'), h.slice(0, 7)) }} />}
          {t && tab === 'tests' && <TestsTab last={last} runs={t.tests} task={t} />}
          {t && tab === 'chat' && (
            <div style={{ flex: 1, minHeight: 0, height: '100%', display: 'flex', flexDirection: 'column' }}>
              <Chat key={t.id} fill draftId={t.id} messages={t.messages} onSend={sendMessage} onRead={(ids) => api.post('/api/inbox/read', { reader: 'Usuario', ids })} onEdit={(messageId, body, recipient) => api.patch(`/api/messages/${messageId}`, { body, recipient })} onDelete={(messageId) => api.del(`/api/messages/${messageId}`)} defaultRecipient="*" projectId={t.project_id} onOpenArtifact={(ref) => go('artifacts', ref)} emptyText={L('Sin mensajes. Lo que escribas aquí le llega al agente elegido.', 'No messages yet. Anything you write here is sent to the selected agent.')}
                recipients={[...new Set([t.agent, ...agentsList].filter(Boolean))].map((a) => [a, a]).concat([['*', L('Cualquiera', 'Any')]])}>
              </Chat>
            </div>
          )}
          {t && tab === 'activity' && (t.logs.length ? (
            <ol style={{ listStyle: 'none', margin: 0, padding: 0, display: 'flex', flexDirection: 'column' }}>
              {t.logs.map((l) => {
                const st = evStyle(l, en)
                const fs = splitFiles(l.data?.files)
                return (
                  <li key={l.id} style={{ display: 'grid', gridTemplateColumns: '22px 1fr', gap: 10 }}>
                    <span style={{ display: 'flex', flexDirection: 'column', alignItems: 'center' }}>
                      <span style={{ width: 22, height: 22, borderRadius: '50%', display: 'grid', placeItems: 'center', background: st.bg, color: st.fg, border: '1px solid var(--line)', flex: 'none' }}><Icon name={st.icon} size={11} stroke={2.4} /></span>
                      <span style={{ flex: 1, width: 1, background: 'var(--line)', minHeight: 14 }} />
                    </span>
                    <div style={{ paddingBottom: 16, minWidth: 0, display: 'flex', flexDirection: 'column', gap: 4 }}>
                      <div className="mono" style={{ display: 'flex', alignItems: 'center', gap: 8, fontSize: 10.5, color: 'var(--muted)', flexWrap: 'wrap' }}>
                        <span style={{ textTransform: 'uppercase', letterSpacing: '.05em', color: st.fg }}>{st.label}</span>
                        <span>{l.agent}</span>
                        <span style={{ marginLeft: 'auto' }} title={new Date(l.created_at).toLocaleString(lang)}>{ago(l.created_at, Date.now(), lang)}</span>
                      </div>
                      <span style={{ lineHeight: 1.5, overflowWrap: 'anywhere' }}>{l.message}</span>
                      {fs.length > 0 && (
                        <span style={{ display: 'flex', gap: 5, flexWrap: 'wrap' }}>
                          {fs.slice(0, 8).map((f) => <span key={f} className="mono trunc" style={{ fontSize: 10.5, padding: '2px 6px', borderRadius: 4, background: 'var(--elev)', maxWidth: 260 }}>{f}</span>)}
                          {fs.length > 8 && <span className="mono" style={{ fontSize: 10.5, color: 'var(--muted)' }}>+{fs.length - 8}</span>}
                        </span>
                      )}
                    </div>
                  </li>
                )
              })}
            </ol>
          ) : <Empty text={L('Sin actividad registrada.', 'No activity recorded.')} />)}
        </div>
      </aside>
    </OverlayPortal>
  )
}

function CommitsTab({ data, error, task, onCopy }) {
  const { lang, L } = useT()
  if (error) return <ErrorLine text={error} />
  if (!data) {
    return (
      <div style={{ display: 'flex', flexDirection: 'column', gap: 8 }}>
        {Array.from({ length: 4 }).map((_, i) => <div key={i} className="skel" style={{ height: 34 }} />)}
      </div>
    )
  }
  if (data.is_git === false) return <Empty text={L('La carpeta de este proyecto no tiene un repositorio git.', 'This project folder is not a git repository.')} />
  if (!data.commits?.length) return <Empty text={L(`No hay commits vinculados a ${task.code || `#${task.id}`}.`, `No commits linked to ${task.code || `#${task.id}`}.`)} />
  return (
    <div style={{ border: '1px solid var(--line)', borderRadius: 9, overflow: 'hidden' }}>
      {data.commits.map((c, idx) => (
        <div key={c.hash} style={{ display: 'grid', gridTemplateColumns: '68px minmax(0, 1fr) auto', gap: 10, alignItems: 'baseline', padding: '9px 12px', borderBottom: idx < data.commits.length - 1 ? '1px solid var(--line)' : 'none', background: 'var(--bg)' }}>
          <button type="button" className="hv mono" onClick={() => onCopy(c.hash)} title={`${L('Copiar', 'Copy')} ${c.hash}`} style={{ fontSize: 11, color: 'var(--acc)', textAlign: 'left', padding: '1px 5px', marginLeft: -5, borderRadius: 4 }}>{c.short}</button>
          <span style={{ minWidth: 0, display: 'flex', flexDirection: 'column', gap: 3 }}>
            <span style={{ lineHeight: 1.4, overflowWrap: 'anywhere' }}>{c.subject}</span>
            <span className="mono" style={{ fontSize: 10.5, color: 'var(--muted)', display: 'flex', alignItems: 'center', gap: 6, flexWrap: 'wrap' }}>
              <span>{c.author}</span>
              {c.refs?.slice(0, 4).map((x) => (
                <span key={x} style={{ fontSize: 10, padding: '0 5px', borderRadius: 4, border: '1px solid var(--line)' }}>{x.replace('HEAD -> ', '')}</span>
              ))}
            </span>
          </span>
          <span className="mono" style={{ fontSize: 10.5, color: 'var(--muted)', whiteSpace: 'nowrap' }} title={new Date(c.date).toLocaleString(lang)}>{ago(c.date, Date.now(), lang)}</span>
        </div>
      ))}
    </div>
  )
}

function TestsTab({ last, runs, task }) {
  const { lang, L } = useT()
  if (!last) {
    return (
      <div style={{ display: 'flex', flexDirection: 'column', gap: 10 }}>
        <div style={{ display: 'flex', alignItems: 'center', gap: 10, padding: '10px 12px', borderRadius: 9, border: '1px solid var(--line)', background: 'var(--bg)' }}>
          <span className="mono" style={{ fontSize: 11, padding: '2px 7px', borderRadius: 4, background: '#8B93A1', color: '#0B0D11', fontWeight: 600 }}>{L('SIN EJECUTAR', 'NOT RUN')}</span>
          <span style={{ fontWeight: 500 }}>{L('La tarea aún no tiene resultados de tests', 'This task has no test results yet')}</span>
        </div>
        <div className="mono" style={{ border: '1px solid var(--line)', borderRadius: 9, background: 'var(--bg)', padding: '12px 14px', fontSize: 12, color: 'var(--muted)' }}>
          # {L('El agente los envía con:', 'Agents report them with:')} orch test {task.code || task.id} passed --suite unit --passed N
        </div>
      </div>
    )
  }
  const meta = {
    passed: [L('PASÓ', 'PASSED'), '#2FB67C', 'rgba(47,182,124,.08)'],
    failed: [L('FALLÓ', 'FAILED'), '#F05252', 'rgba(240,82,82,.08)'],
    error: ['ERROR', '#F05252', 'rgba(240,82,82,.08)'],
    skipped: [L('OMITIDO', 'SKIPPED'), '#D29922', 'rgba(210,153,34,.08)'],
  }[last.status]
  const summary = last.status === 'passed'
    ? L(`${last.passed} tests en verde`, `${last.passed} tests passed`)
    : last.status === 'skipped'
      ? L(`${last.skipped} tests omitidos`, `${last.skipped} tests skipped`)
      : L(`${last.failed} test${last.failed === 1 ? '' : 's'} fallaron · ${last.passed} en verde`, `${last.failed} test${last.failed === 1 ? '' : 's'} failed · ${last.passed} passed`)
  const lines = [{ t: `$ ${last.command || last.suite || 'tests'}`, c: 'var(--muted)' }]
    .concat((last.output || '').split('\n').filter((l, i, a) => l || i < a.length - 1).slice(-200).map((l) => ({
      t: l, c: /✗|✘|FAIL|failed|Error|\[E\]/.test(l) ? '#F05252' : /✓|✔|PASS|passed|All tests/.test(l) ? '#2FB67C' : 'inherit',
    })))
    .concat([{ t: '', c: 'inherit' }, { t: `${last.passed} passed${last.failed ? `, ${last.failed} failed` : ''}${last.skipped ? `, ${last.skipped} skipped` : ''}${last.duration_ms ? ` · ${(last.duration_ms / 1000).toFixed(2)}s` : ''}`, c: last.failed ? '#F05252' : 'var(--muted)' }])
  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: 10 }}>
      <div style={{ display: 'flex', alignItems: 'center', gap: 10, padding: '10px 12px', borderRadius: 9, border: '1px solid var(--line)', background: meta[2] }}>
        <span className="mono" style={{ fontSize: 11, padding: '2px 7px', borderRadius: 4, background: meta[1], color: '#0B0D11', fontWeight: 600 }}>{meta[0]}</span>
        <span style={{ fontWeight: 500 }}>{summary}</span>
        <span className="mono" style={{ marginLeft: 'auto', fontSize: 11, color: 'var(--muted)' }}>{last.agent} · {ago(last.created_at, Date.now(), lang)}</span>
      </div>
      <div className="mono" style={{ border: '1px solid var(--line)', borderRadius: 9, background: 'var(--bg)', padding: '12px 14px', fontSize: 12, lineHeight: 1.7, whiteSpace: 'pre', overflowX: 'auto', maxHeight: 420 }}>
        {lines.map((ln, i) => <div key={i} style={{ color: ln.c }}>{ln.t || ' '}</div>)}
      </div>
      {Array.isArray(last.screenshots) && last.screenshots.length > 0 && (
        <div style={{ display: 'flex', flexDirection: 'column', gap: 6 }}>
          <span style={{ fontSize: 10.5, color: 'var(--muted)', letterSpacing: '.06em', textTransform: 'uppercase', margin: '4px 0 0' }}>{L('Capturas de la ejecución', 'Run screenshots')}</span>
          <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fill, minmax(160px, 1fr))', gap: 8 }}>
            {last.screenshots.map((shot) => {
              const rel = String(shot).replace(/^\.?\//, '').replace(/^media\//, '')
              const url = `/api/artifacts/${encodeURIComponent(task.project_id)}/media/${rel.split('/').map(encodeURIComponent).join('/')}`
              const name = rel.split('/').pop() || rel
              return (
                <a key={shot} href={url} target="_blank" rel="noreferrer" style={{ border: '1px solid var(--line)', borderRadius: 8, overflow: 'hidden', background: 'var(--bg)', textDecoration: 'none', color: 'inherit' }}>
                  <img src={url} alt={name} loading="lazy" style={{ display: 'block', width: '100%', height: 104, objectFit: 'cover' }} />
                  <div className="mono trunc" style={{ padding: '4px 7px', fontSize: 10.5, color: 'var(--muted)' }} title={shot}>{name}</div>
                </a>
              )
            })}
          </div>
        </div>
      )}
      {runs.length > 1 && (
        <div style={{ display: 'flex', flexDirection: 'column', gap: 4 }}>
          <span style={{ fontSize: 10.5, color: 'var(--muted)', letterSpacing: '.06em', textTransform: 'uppercase', margin: '6px 0 2px' }}>{L('Ejecuciones anteriores', 'Previous runs')}</span>
          {runs.slice(1).map((r) => (
            <div key={r.id} className="mono" style={{ display: 'flex', gap: 10, fontSize: 11.5, padding: '5px 8px', borderRadius: 6, background: 'var(--bg)', border: '1px solid var(--line)' }}>
              <Dot c={r.status === 'passed' ? '#2FB67C' : r.status === 'skipped' ? '#D29922' : '#F05252'} s={7} />
              <span>{r.suite || r.command}</span><span style={{ color: 'var(--muted)' }}>{r.passed}✓ {r.failed}✗</span>
              <span style={{ marginLeft: 'auto', color: 'var(--muted)' }}>{ago(r.created_at, Date.now(), lang)}</span>
            </div>
          ))}
        </div>
      )}
    </div>
  )
}
