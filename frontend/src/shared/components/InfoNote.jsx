import Icon from '@/shared/components/Icons'
import { usePresence } from '@/shared/utils/motion'

const TONES = {
  info: { c: 'var(--info)', bd: 'rgba(76,141,255,.35)', bg: 'rgba(76,141,255,.08)', icon: 'info' },
  warn: { c: 'var(--warn)', bd: 'rgba(210,153,34,.45)', bg: 'rgba(210,153,34,.08)', icon: 'info' },
  ok: { c: 'var(--ok)', bd: 'rgba(47,182,124,.4)', bg: 'rgba(47,182,124,.09)', icon: 'check' },
}

/**
 * Aviso informativo: sustituye a los textos explicativos sueltos al pie de las pantallas.
 * `items`: lista de { label, text, color } que se muestran como puntos; `children`: texto libre.
 * Si se pasa `open` (boolean), entra y sale con colapso suave (grid-template-rows).
 */
export default function InfoNote({ title, items, children, tone = 'info', compact = false, open, style }) {
  const controlled = open !== undefined
  const { mounted, state } = usePresence(controlled ? open : true, 220)
  if (controlled && !mounted) return null
  const t = TONES[tone] ?? TONES.info
  const body = (
    <div role="note" className="info-note" style={{ display: 'flex', gap: compact ? 10 : 12, alignItems: 'flex-start', padding: compact ? '9px 12px' : '12px 14px', borderRadius: 10, border: `1px solid ${t.bd}`, background: t.bg, ...style }}>
      <span aria-hidden="true" style={{ width: compact ? 22 : 26, height: compact ? 22 : 26, borderRadius: 7, display: 'grid', placeItems: 'center', background: t.bg, color: t.c, flex: 'none', border: `1px solid ${t.bd}` }}>
        <Icon name={t.icon} size={compact ? 12 : 14} stroke={2} />
      </span>
      <div style={{ display: 'flex', flexDirection: 'column', gap: 6, minWidth: 0, fontSize: compact ? 12 : 12.5, color: 'var(--muted)', lineHeight: 1.5 }}>
        {title && <span style={{ fontWeight: 600, color: 'var(--fg)', fontSize: compact ? 12.5 : 13 }}>{title}</span>}
        {items?.map((it, i) => (
          <span key={i} style={{ display: 'flex', gap: 8, alignItems: 'baseline' }}>
            <span style={{ width: 7, height: 7, borderRadius: '50%', background: it.color ?? t.c, flex: 'none', transform: 'translateY(-1px)' }} />
            <span>{it.label && <b style={{ color: 'var(--fg)', fontWeight: 500 }}>{it.label}</b>}{it.label && ': '}{it.text}</span>
          </span>
        ))}
        {children && <span>{children}</span>}
      </div>
    </div>
  )
  if (!controlled) return body
  return (
    <div className="banner-wrap" data-state={state}>
      <div className="banner-inner">{body}</div>
    </div>
  )
}
