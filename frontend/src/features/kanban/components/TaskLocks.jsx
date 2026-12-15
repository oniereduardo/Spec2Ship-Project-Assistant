// S2S-108: en la ficha de la tarea, el rol requerido, por qué se asignó a su agente y los archivos que reserva
// mientras está en implementación (con los que también reserva la tarea en curso de otro agente).
import { useEffect, useState } from 'react'
import { api } from '@/core/api'
import { useData } from '@/core/live'
import { useT } from '@/core/i18n'

const IN_IMPLEMENTATION = new Set(['in_progress', 'testing'])
const PREVIEW = 8 // archivos visibles antes de «Ver todos»

/** Nombre visible de un rol del catálogo de Agentes (el id si no está en el catálogo). */
export function useRoleLabel() {
  const { en } = useT()
  const { data } = useData('/api/agents/roles', ['agent'])
  const roles = Array.isArray(data) ? data : data?.roles ?? []
  return (id) => {
    const r = roles.find((x) => x.id === id)
    return r ? (en ? r.name_en || r.name_es : r.name_es || r.name_en) || id : id
  }
}

/** Motivo de la asignación automática al agente actual (del log «Asignada a X: motivo»), o ''. */
export function assignmentReason(t) {
  const log = (t?.logs ?? []).find((l) => l.data?.auto_assign && l.data?.to === t.agent)
  return log?.data?.reason ?? ''
}

export function ReservedFiles({ t, onOpenTask }) {
  const { L } = useT()
  const active = IN_IMPLEMENTATION.has(t.status)
  const { data } = useData(active ? `/api/tasks/file-locks?project_id=${encodeURIComponent(t.project_id)}` : null, ['task', 'log', 'repo'])
  const mine = active ? (data?.locks ?? []).filter((l) => l.task_id === t.id).map((l) => l.path) : []
  const key = mine.join('\n')
  const [clashes, setClashes] = useState([])
  const [all, setAll] = useState(false)
  useEffect(() => {
    if (!key) { setClashes([]); return undefined }
    let alive = true
    api.post('/api/tasks/file-locks/check', { project_id: t.project_id, agent: t.agent || '', files: key.split('\n') })
      .then((r) => { if (alive) setClashes((r?.conflicts ?? []).filter((c) => c.task_id !== t.id)) })
      .catch(() => { if (alive) setClashes([]) })
    return () => { alive = false }
  }, [key, t.project_id, t.agent, t.id])

  if (!active || !mine.length) return null
  return (
    <section aria-label={L('Archivos reservados', 'Reserved files')} style={{ marginBottom: 16, display: 'flex', flexDirection: 'column', gap: 8 }}>
      <div style={{ display: 'flex', alignItems: 'baseline', gap: 8, flexWrap: 'wrap' }}>
        <span style={{ fontWeight: 600, fontSize: 13 }}>{L('Reservados mientras está en implementación', 'Reserved while in implementation')}</span>
        <span className="mono" style={{ fontSize: 11, color: 'var(--muted)' }}>{mine.length}</span>
      </div>
      <p style={{ margin: 0, fontSize: 12, color: 'var(--muted)' }}>
        {L(
          `Otros agentes no deben modificarlos hasta que la tarea salga de implementación. Salen de su plan, sus commits, sus relevos y de \`orch files claim\`.`,
          `Other agents must not modify them until the task leaves implementation. They come from its plan, commits, handoffs and \`orch files claim\`.`,
        )}
      </p>
      {clashes.length > 0 && (
        <div role="alert" style={{ display: 'flex', flexDirection: 'column', gap: 4, padding: '8px 10px', borderRadius: 7, border: '1px solid rgba(240,82,82,.4)', background: 'rgba(240,82,82,.08)', fontSize: 12 }}>
          <span style={{ color: 'var(--bad)', fontWeight: 500 }}>{L('También los reserva la tarea en curso de otro agente:', "Also reserved by another agent's task in progress:")}</span>
          {clashes.map((c) => (
            <span key={`${c.path}|${c.task_id}`} className="mono" style={{ fontSize: 11.5 }}>
              {c.path} ·{' '}
              <button type="button" className="hv" onClick={() => onOpenTask?.(c.task_id)} style={{ padding: 0, textDecoration: 'underline', fontSize: 11.5 }}>{c.code || `#${c.task_id}`}</button>
              {' '}({c.agent || L('sin agente', 'no agent')})
            </span>
          ))}
        </div>
      )}
      <div style={{ border: '1px solid var(--line)', borderRadius: 9, overflow: 'hidden' }}>
        {(all ? mine : mine.slice(0, PREVIEW)).map((f) => (
          <div key={f} style={{ display: 'flex', alignItems: 'center', gap: 10, padding: '7px 12px', borderBottom: '1px solid var(--line)', background: 'var(--bg)' }}>
            <span aria-hidden="true" style={{ fontSize: 11, flex: 'none' }}>🔒</span>
            <span className="mono trunc" style={{ flex: 1, fontSize: 12 }} title={f}>{f}</span>
          </div>
        ))}
        {mine.length > PREVIEW && (
          <button type="button" className="hv" onClick={() => setAll(!all)} style={{ width: '100%', padding: '7px 12px', fontSize: 12, color: 'var(--muted)', textAlign: 'left' }}>
            {all ? L('Ver menos', 'Show less') : L(`Ver los ${mine.length}`, `Show all ${mine.length}`)}
          </button>
        )}
      </div>
    </section>
  )
}
