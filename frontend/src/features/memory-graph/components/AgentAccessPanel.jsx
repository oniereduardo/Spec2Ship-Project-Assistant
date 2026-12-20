import { useT } from '@/core/i18n'
import { useToast } from '@/core/live'
import { Btn, inputStyle } from '@/shared/components/Form'
import Icon from '@/shared/components/Icons'
import { useAgentAccess } from '../hooks/useAgentAccess'

/** S2S-089: panel inferior plegable de accesos de agentes en tiempo real y exportación Markdown. */
export default function AgentAccessPanel({ projectId = 'all', open = false, onToggle }) {
  const { L } = useT()
  const toast = useToast()
  const { items, loading, paused, setPaused, exporting, filters, setFilters, reload, exportMarkdown } = useAgentAccess(projectId)

  const handleExport = async () => {
    try {
      const res = await exportMarkdown()
      toast(
        L('Auditoría guardada como artefacto', 'Audit saved as artifact'),
        res?.artifact?.slug || res?.artifact?.title || `${res?.count ?? 0} registros`,
      )
    } catch (err) {
      toast(err.message || L('No se pudo exportar la auditoría', 'Could not export audit'), '', true)
    }
  }

  return (
    <div
      data-panel
      style={{
        position: 'relative',
        flexShrink: 0,
        zIndex: 25,
        borderTop: '1px solid var(--line)',
        background: 'color-mix(in srgb, var(--card) 96%, transparent)',
        backdropFilter: 'blur(10px)',
        WebkitBackdropFilter: 'blur(10px)',
        boxShadow: '0 -8px 24px rgba(0,0,0,.22)',
        display: 'flex',
        flexDirection: 'column',
      }}
    >
      <div
        style={{
          display: 'flex',
          alignItems: 'center',
          gap: 8,
          padding: '8px 14px',
          cursor: 'pointer',
          userSelect: 'none',
        }}
        onClick={() => onToggle?.(!open)}
      >
        <Icon name="chevron" size={12} style={{ transform: open ? 'rotate(180deg)' : 'none', color: 'var(--muted)' }} />
        <span style={{ fontSize: 12.5, fontWeight: 600 }}>
          {L('Accesos de agentes en tiempo real', 'Real-time agent access')}
        </span>
        <span className="mono" style={{ fontSize: 11, color: 'var(--muted)' }}>
          {items.length}
        </span>
        <span style={{ marginLeft: 'auto' }} />
        {open && (
          <div style={{ display: 'flex', alignItems: 'center', gap: 6 }} onClick={(e) => e.stopPropagation()}>
            <input
              value={filters.q}
              onChange={(e) => setFilters((f) => ({ ...f, q: e.target.value }))}
              placeholder={L('Filtrar ruta, agente o acción…', 'Filter path, agent or action…')}
              style={{ ...inputStyle, width: 190, padding: '4px 8px', fontSize: 11.5 }}
            />
            <label style={{ display: 'inline-flex', alignItems: 'center', gap: 4, fontSize: 11.5, color: 'var(--muted)', cursor: 'pointer' }}>
              <input
                type="checkbox"
                checked={filters.onlyErrors}
                onChange={(e) => setFilters((f) => ({ ...f, onlyErrors: e.target.checked }))}
                style={{ accentColor: 'var(--err, #F05252)' }}
              />
              {L('Solo errores', 'Errors only')}
            </label>
            <Btn type="button" variant="ghost" onClick={() => setPaused((p) => !p)} style={{ padding: '4px 8px', fontSize: 11.5 }}>
              {paused ? L('Reanudar', 'Resume') : L('Pausar', 'Pause')}
            </Btn>
            <Btn type="button" variant="ghost" onClick={reload} loading={loading} style={{ padding: '4px 8px', fontSize: 11.5 }}>
              {L('Actualizar', 'Refresh')}
            </Btn>
            <Btn primary type="button" onClick={handleExport} loading={exporting} style={{ padding: '4px 10px', fontSize: 11.5 }}>
              {L('Guardar auditoría', 'Save audit')}
            </Btn>
          </div>
        )}
      </div>

      {open && (
        <div
          className="scroll-shadows"
          style={{
            maxHeight: 220,
            overflowY: 'auto',
            borderTop: '1px solid var(--line)',
            padding: '6px 14px 10px',
            display: 'flex',
            flexDirection: 'column',
            gap: 4,
          }}
        >
          {items.length === 0 ? (
            <div style={{ fontSize: 12, color: 'var(--muted)', padding: '12px 0', textAlign: 'center' }}>
              {L('Aún no hay accesos de agentes registrados con estos filtros.', 'No agent accesses recorded for these filters yet.')}
            </div>
          ) : (
            items.map((it) => {
              const hhmmss = String(it.created_at || '').slice(11, 19) || '—'
              const isRead = it.mode === 'read'
              return (
                <div
                  key={it.id}
                  className="mono"
                  style={{
                    display: 'grid',
                    gridTemplateColumns: '64px 105px 62px 58px minmax(0, 1fr) 54px 52px',
                    gap: 8,
                    alignItems: 'center',
                    fontSize: 11.5,
                    padding: '4px 8px',
                    borderRadius: 6,
                    background: 'var(--bg)',
                    border: '1px solid var(--line)',
                  }}
                >
                  <span style={{ color: 'var(--muted)' }}>{hhmmss}</span>
                  <span className="trunc" style={{ fontWeight: 600 }}>{it.agent}</span>
                  <span style={{ color: isRead ? 'var(--acc)' : '#D29922' }}>
                    {isRead ? L('lectura', 'read') : L('escritura', 'write')}
                  </span>
                  <span style={{ color: 'var(--muted)' }}>{it.method}</span>
                  <span className="trunc" title={it.path || it.summary}>{it.path || it.summary}</span>
                  <span style={{ color: it.ok ? 'var(--ok, #2FB67C)' : 'var(--err, #F05252)', fontWeight: 600 }}>
                    {it.ok ? `✓ ${it.status}` : `✕ ${it.status}`}
                  </span>
                  <span style={{ color: 'var(--muted)', textAlign: 'right' }}>{it.duration_ms}ms</span>
                </div>
              )
            })
          )}
        </div>
      )}
    </div>
  )
}
