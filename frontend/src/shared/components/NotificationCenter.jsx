import { useEffect, useMemo, useRef, useState } from 'react'
import { api } from '@/core/api'
import { useData } from '@/core/live'
import { usePresence } from '@/shared/utils/motion'
import { ago } from '@/shared/utils/util'
import { useT } from '@/core/i18n'
import Icon from '@/shared/components/Icons'
import { AgentAvatar } from '@/shared/components/Shared'
import { isOutsideElement } from '@/shared/utils/outsideClick'

const LEVEL_COLOR = {
  success: '#2FB67C',
  warn: '#D29922',
  error: '#F05252',
  info: '#7C7CF0',
}

const KIND_ICON = {
  task_done: 'check',
  qa_approve_close: 'check',
  handoff: 'handoff',
  test: 'flask',
  system: 'bell',
  web: 'spark',
}

// Animación escalonada de las tarjetas: barrido hacia la izquierda al entrar y
// hacia la derecha al salir, una detrás de otra. Los valores deben coincidir con
// los de .notif-item en styles.css.
const NOTIF_STAGGER_MAX = 12
const NOTIF_OUT_MS = 380
const NOTIF_OUT_STEP = 40

/** Botón de campana en el AppBar + panel flotante estilo barra de notificaciones Android/iOS. */
export default function NotificationCenter({ go }) {
  const { lang, L } = useT()
  const { data, reload } = useData('/api/notifications?limit=60', ['notification', 'task.updated', 'handoff', 'test.created'])
  const [open, setOpen] = useState(false)
  const [filter, setFilter] = useState('all') // all | unread | agents | web
  const [webNotifs, setWebNotifs] = useState([])
  // Estado de salida: "Limpiar" vacía la lista tras el barrido y cada tarjeta
  // descartada se borra cuando termina su propia animación.
  const [clearing, setClearing] = useState(false)
  const [exitingIds, setExitingIds] = useState(() => new Set())
  const [closingId, setClosingId] = useState(null)
  const timers = useRef([])
  const wrapRef = useRef(null)

  const later = (fn, ms) => {
    const id = setTimeout(fn, ms)
    timers.current.push(id)
    return id
  }

  useEffect(() => () => { timers.current.forEach(clearTimeout); timers.current = [] }, [])

  // Captura las notificaciones/toasts lanzados desde la web en tiempo real.
  useEffect(() => {
    if (typeof window === 'undefined') return undefined
    const onWeb = (e) => {
      const item = e.detail
      if (!item?.title) return
      setWebNotifs((prev) => [item, ...prev].slice(0, 40))
    }
    window.addEventListener('spec2ship:web-notification', onWeb)
    return () => window.removeEventListener('spec2ship:web-notification', onWeb)
  }, [])

  // Cerrar al hacer clic fuera (fase de captura en window para adelantarse a Canvas/d3-zoom) o pulsar Escape.
  useEffect(() => {
    if (!open) return undefined
    const onOutside = (e) => { if (isOutsideElement(wrapRef.current, e)) setOpen(false) }
    const onKey = (e) => { if (e.key === 'Escape') setOpen(false) }
    window.addEventListener('pointerdown', onOutside, true)
    window.addEventListener('mousedown', onOutside, true)
    window.addEventListener('touchstart', onOutside, true)
    window.addEventListener('keydown', onKey)
    return () => {
      window.removeEventListener('pointerdown', onOutside, true)
      window.removeEventListener('mousedown', onOutside, true)
      window.removeEventListener('touchstart', onOutside, true)
      window.removeEventListener('keydown', onKey)
    }
  }, [open])

  const persisted = data?.notifications ?? []
  const merged = useMemo(() => {
    const all = [
      ...persisted.map((n) => ({ ...n, _local: false })),
      ...webNotifs.map((n) => ({ ...n, _local: true })),
    ]
    all.sort((a, b) => String(b.created_at || '').localeCompare(String(a.created_at || '')))
    return all
  }, [persisted, webNotifs])

  const unreadCount = useMemo(
    () => merged.filter((n) => !n.read_at).length,
    [merged],
  )

  const visible = useMemo(() => {
    if (filter === 'unread') return merged.filter((n) => !n.read_at)
    if (filter === 'agents') return merged.filter((n) => n.kind === 'task_done' || n.kind === 'handoff' || n.kind === 'test' || !!n.agent)
    if (filter === 'web') return merged.filter((n) => n.kind === 'web' || n.kind === 'system')
    return merged
  }, [merged, filter])

  // Mantiene el panel montado durante el barrido de salida. El tiempo cubre la
  // última tarjeta de la lista y la animación de minimizar el panel hacia la campana.
  const panelExitMs = 260
  const exitMs = visible.length
    ? Math.max(panelExitMs, NOTIF_OUT_MS + Math.min(visible.length - 1, NOTIF_STAGGER_MAX) * NOTIF_OUT_STEP + 40)
    : panelExitMs
  const { mounted, state } = usePresence(open, exitMs)

  const markRead = async (n) => {
    if (n._local) {
      setWebNotifs((prev) => prev.map((x) => (x.id === n.id ? { ...x, read_at: x.read_at || new Date().toISOString() } : x)))
    } else if (!n.read_at) {
      try {
        await api.post(`/api/notifications/${n.id}/read`, {})
        reload()
      } catch { /* ignore */ }
    }
  }

  const dismissOne = (e, n) => {
    e.stopPropagation()
    if (exitingIds.has(n.id)) return
    setExitingIds((prev) => new Set(prev).add(n.id))
    later(async () => {
      setExitingIds((prev) => { const s = new Set(prev); s.delete(n.id); return s })
      if (n._local) {
        setWebNotifs((prev) => prev.filter((x) => x.id !== n.id))
      } else {
        try {
          await api.del(`/api/notifications/${n.id}`)
          reload()
        } catch { /* ignore */ }
      }
    }, NOTIF_OUT_MS + 60)
  }

  const markAllRead = async () => {
    const nowIso = new Date().toISOString()
    setWebNotifs((prev) => prev.map((x) => ({ ...x, read_at: x.read_at || nowIso })))
    try {
      await api.post('/api/notifications/read-all', {})
      reload()
    } catch { /* ignore */ }
  }

  const clearAll = () => {
    if (clearing) return
    setClearing(true)
    // Espera a que termine el barrido de la última tarjeta antes de vaciar.
    const total = NOTIF_OUT_MS + Math.min(Math.max(visible.length - 1, 0), NOTIF_STAGGER_MAX) * NOTIF_OUT_STEP + 60
    later(async () => {
      setWebNotifs([])
      try {
        await api.del('/api/notifications')
        reload()
      } catch { /* ignore */ }
      setClearing(false)
      // Tras limpiar la lista, ocultar la barra minimizándose hacia la campana.
      setOpen(false)
    }, total)
  }

  const openNotification = async (n) => {
    await markRead(n)
    if (n.link && go) {
      const [view, arg] = String(n.link).split(':')
      if (view) {
        go(view, arg || '')
        setOpen(false)
      }
    }
  }

  const nowMs = Date.now()

  return (
    <div ref={wrapRef} style={{ position: 'relative', flex: 'none' }}>
      <button
        type="button"
        className={`notif-btn ${open ? 'is-open' : ''} ${unreadCount > 0 ? 'has-unread' : ''}`.trim()}
        onClick={() => setOpen((v) => !v)}
        aria-expanded={open}
        aria-label={L('Notificaciones', 'Notifications')}
        title={L('Centro de notificaciones', 'Notification center')}
      >
        <Icon name="bell" size={15} stroke={1.9} />
        {unreadCount > 0 && (
          <span
            className="mono tnum"
            style={{
              position: 'absolute',
              top: -3,
              right: -4,
              minWidth: 16,
              height: 16,
              padding: '0 4px',
              borderRadius: 999,
              background: '#F05252',
              color: '#FFFFFF',
              fontSize: 9.5,
              fontWeight: 700,
              display: 'grid',
              placeItems: 'center',
              boxShadow: '0 0 0 2px var(--bg)',
            }}
          >
            {unreadCount > 99 ? '99+' : unreadCount}
          </span>
        )}
      </button>

      {mounted && (
        <div
          className="menu-pop glass-strong notif-panel"
          data-state={state}
          role="dialog"
          aria-label={L('Centro de notificaciones', 'Notification center')}
          style={{
            position: 'absolute',
            top: 'calc(100% + 10px)',
            right: 0,
            width: 'min(392px, calc(100vw - 24px))',
            maxHeight: 540,
            borderRadius: 18,
            zIndex: 60,
            display: 'flex',
            flexDirection: 'column',
            overflow: 'hidden',
            boxShadow: '0 22px 54px rgba(0,0,0,.38)',
            transformOrigin: 'top right',
          }}
        >
          {/* Indicador superior estilo barra de notificaciones iOS/Android */}
          <div style={{ display: 'flex', justifyContent: 'center', padding: '7px 0 2px' }}>
            <span aria-hidden="true" style={{ width: 34, height: 4, borderRadius: 999, background: 'var(--line)' }} />
          </div>

          {/* Cabecera */}
          <div style={{ display: 'flex', alignItems: 'center', gap: 8, padding: '8px 16px 10px' }}>
            <span style={{ fontWeight: 700, fontSize: 14.5, letterSpacing: '-.01em', flex: 1 }}>
              {L('Notificaciones', 'Notifications')}
              {unreadCount > 0 && (
                <span className="mono" style={{ marginLeft: 7, fontSize: 10.5, padding: '1px 7px', borderRadius: 999, background: 'rgba(124,124,240,.16)', color: 'var(--acc)' }}>
                  {unreadCount}
                </span>
              )}
            </span>
            {unreadCount > 0 && (
              <button type="button" className="hv" onClick={markAllRead} style={{ padding: '4px 8px', borderRadius: 7, fontSize: 11.5, color: 'var(--acc)' }}>
                {L('Leer todas', 'Mark all read')}
              </button>
            )}
            {merged.length > 0 && (
              <button type="button" className="hv" onClick={clearAll} disabled={clearing} style={{ padding: '4px 8px', borderRadius: 7, fontSize: 11.5, color: 'var(--muted)', opacity: clearing ? .55 : 1 }}>
                {L('Limpiar', 'Clear')}
              </button>
            )}
          </div>

          {/* Filtros rápidos */}
          <div style={{ display: 'flex', gap: 5, padding: '0 16px 10px', borderBottom: '1px solid var(--line)', flexWrap: 'wrap' }}>
            {[
              ['all', L('Todas', 'All')],
              ['unread', L('No leídas', 'Unread')],
              ['agents', L('Agentes', 'Agents')],
              ['web', 'Web'],
            ].map(([id, label]) => (
              <button
                key={id}
                type="button"
                className={`pill ${filter === id ? 'on' : ''}`}
                onClick={() => setFilter(id)}
                style={{ padding: '3px 10px', borderRadius: 999, border: '1px solid var(--line)', fontSize: 11.5, color: 'var(--muted)' }}
              >
                {label}
              </button>
            ))}
          </div>

          {/* Lista de tarjetas tipo Android / iOS */}
          <div className="scroll-shadows" style={{ flex: 1, overflowY: 'auto', overflowX: 'hidden', padding: '10px 12px 14px', display: 'flex', flexDirection: 'column', gap: 8 }}>
            {visible.length === 0 ? (
              <div style={{ padding: '44px 20px', display: 'flex', flexDirection: 'column', alignItems: 'center', gap: 8, textAlign: 'center' }}>
                <span style={{ width: 42, height: 42, borderRadius: 12, display: 'grid', placeItems: 'center', background: 'var(--elev)', color: 'var(--muted)' }}>
                  <Icon name="bell" size={18} />
                </span>
                <span style={{ fontWeight: 600, fontSize: 13.5 }}>{L('Todo al día', 'All caught up')}</span>
                <span style={{ fontSize: 12, color: 'var(--muted)', maxWidth: 260, lineHeight: 1.5 }}>
                  {L('Aquí aparecerán las tareas completadas por los agentes, relevos y avisos del panel.', 'Tasks completed by agents, handoffs, and dashboard alerts will appear here.')}
                </span>
              </div>
            ) : (
              visible.map((n, idx) => {
                const unread = !n.read_at
                const accent = LEVEL_COLOR[n.level] ?? LEVEL_COLOR.info
                const iconName = KIND_ICON[n.kind] ?? 'bell'
                const leaving = clearing || exitingIds.has(n.id)
                return (
                  <div
                    key={n.id}
                    className="notif-item"
                    data-state={leaving ? 'exiting' : state}
                    role="button"
                    tabIndex={0}
                    onClick={() => openNotification(n)}
                    onKeyDown={(e) => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); openNotification(n) } }}
                    style={{
                      // Una tarjeta descartada individualmente sale sin espera; en
                      // el barrido collective cada una mantiene su escalón.
                      '--notif-i': exitingIds.has(n.id) ? 0 : Math.min(idx, NOTIF_STAGGER_MAX),
                      pointerEvents: leaving ? 'none' : 'auto',
                      display: 'flex',
                      alignItems: 'flex-start',
                      gap: 11,
                      padding: '11px 12px',
                      borderRadius: 13,
                      border: `1px solid ${unread ? 'rgba(124,124,240,.32)' : 'var(--line)'}`,
                      background: unread ? 'rgba(124,124,240,.08)' : 'var(--card)',
                      cursor: n.link ? 'pointer' : 'default',
                      transition: 'background .15s ease, border-color .15s ease',
                    }}
                  >
                    {n.agent ? (
                      <AgentAvatar name={n.agent} color={accent} size={30} />
                    ) : (
                      <span style={{ width: 30, height: 30, borderRadius: 9, display: 'grid', placeItems: 'center', background: `${accent}22`, color: accent, flex: 'none' }}>
                        <Icon name={iconName} size={15} stroke={2} />
                      </span>
                    )}
                    <div style={{ flex: 1, minWidth: 0, display: 'flex', flexDirection: 'column', gap: 3 }}>
                      <div style={{ display: 'flex', alignItems: 'center', gap: 6 }}>
                        {unread && <span style={{ width: 6, height: 6, borderRadius: '50%', background: 'var(--acc)', flex: 'none' }} />}
                        <span className="trunc" style={{ fontWeight: unread ? 600 : 500, fontSize: 12.5, flex: 1 }}>{n.title}</span>
                        <span className="mono" style={{ fontSize: 10, color: 'var(--muted)', flex: 'none' }}>
                          {n.created_at ? ago(n.created_at, nowMs, lang) : ''}
                        </span>
                      </div>
                      {n.body && (
                        <div style={{ fontSize: 12, color: 'var(--muted)', lineHeight: 1.4, display: '-webkit-box', WebkitLineClamp: 2, WebkitBoxOrient: 'vertical', overflow: 'hidden' }}>
                          {n.body}
                        </div>
                      )}
                      {n.kind === 'qa_approve_close' && n.task_id && (
                        <div style={{ marginTop: 4 }}>
                          <button
                            type="button"
                            disabled={closingId === n.id}
                            onClick={async (e) => {
                              e.stopPropagation()
                              setClosingId(n.id)
                              try {
                                await api.patch(`/api/tasks/${n.task_id}`, {
                                  status: 'done',
                                  note: L('Cerrada tras QA aprobado', 'Closed after QA approval'),
                                })
                                await markRead(n)
                                reload()
                              } catch { /* ignore */ } finally {
                                setClosingId(null)
                              }
                            }}
                            style={{
                              padding: '3px 9px', borderRadius: 6, border: '1px solid rgba(47,182,124,.45)',
                              background: 'rgba(47,182,124,.15)', color: '#2FB67C', fontSize: 11.5, fontWeight: 600, cursor: 'pointer',
                            }}
                          >
                            {closingId === n.id ? L('Cerrando…', 'Closing…') : L('Cerrar', 'Close')}
                          </button>
                        </div>
                      )}
                    </div>
                    <button
                      type="button"
                      className="hv"
                      aria-label={L('Descartar notificación', 'Dismiss notification')}
                      onClick={(e) => dismissOne(e, n)}
                      style={{ width: 22, height: 22, borderRadius: 6, display: 'grid', placeItems: 'center', color: 'var(--muted)', flex: 'none' }}
                    >
                      <Icon name="close" size={11} stroke={2.2} />
                    </button>
                  </div>
                )
              })
            )}
          </div>
        </div>
      )}
    </div>
  )
}
