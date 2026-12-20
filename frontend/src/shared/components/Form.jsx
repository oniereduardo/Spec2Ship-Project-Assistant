import { useCallback, useEffect, useRef, useState } from 'react'
import { createPortal } from 'react-dom'
import { useScrollLock } from '@/shared/utils/scroll'
import { usePresence, useReducedMotion, useShake } from '@/shared/utils/motion'
import { useT } from '@/core/i18n'
import Icon, { Spinner } from '@/shared/components/Icons'
import OverlayPortal from '@/shared/components/OverlayPortal'

// Piezas de formulario compartidas: ventana modal, campo con etiqueta, selector segmentado y estilos de entrada.

export const inputStyle = {
  width: '100%', padding: '7px 10px', borderRadius: 7, border: '1px solid var(--line)', background: 'var(--bg)',
  color: 'var(--fg)', outline: 'none', fontSize: 13, lineHeight: 1.45,
}

export function Modal({ title, kicker, onClose, children, footer, width = 620, label }) {
  const { L } = useT()
  const reduced = useReducedMotion()
  const [alive, setAlive] = useState(true)
  const { state } = usePresence(alive, 200)
  const box = useRef(null)
  const prevFocus = useRef(typeof document !== 'undefined' ? document.activeElement : null)
  const closingRef = useRef(false)
  const timerRef = useRef(null)
  useScrollLock()

  const requestClose = useCallback(() => {
    if (closingRef.current) return
    closingRef.current = true
    if (reduced) {
      onClose?.()
      return
    }
    setAlive(false)
    timerRef.current = setTimeout(() => onClose?.(), 200)
  }, [onClose, reduced])

  const requestCloseRef = useRef(requestClose)
  requestCloseRef.current = requestClose

  useEffect(() => {
    const onKey = (e) => { if (e.key === 'Escape') { e.stopPropagation(); requestCloseRef.current() } }
    window.addEventListener('keydown', onKey, true)
    return () => window.removeEventListener('keydown', onKey, true)
  }, [])

  useEffect(() => {
    // Enfoca el primer campo al abrir y devuelve el foco al elemento previo al cerrar.
    const focusTimer = setTimeout(() => box.current?.querySelector('input:not([type=checkbox]), textarea, select')?.focus(), 30)
    const prev = prevFocus.current
    return () => {
      clearTimeout(focusTimer)
      clearTimeout(timerRef.current)
      if (prev && typeof prev.focus === 'function' && document.contains(prev)) {
        try { prev.focus() } catch { /* ignore */ }
      }
    }
  }, [])

  const content = (
    <div
      className="modal-backdrop"
      data-panel
      data-state={state}
      onMouseDown={(e) => e.target === e.currentTarget && requestClose()}
      style={{ position: 'fixed', inset: 0, background: 'rgba(5,6,9,.52)', zIndex: 70, display: 'grid', placeItems: 'center', padding: 16 }}
    >
      <div
        ref={box}
        className="modal-panel glass-strong"
        data-state={state}
        role="dialog"
        aria-modal="true"
        aria-label={label ?? title}
        style={{ width: `min(${width}px, 100%)`, maxHeight: 'calc(100vh - 32px)', display: 'flex', flexDirection: 'column', borderRadius: 14, overflow: 'hidden' }}
      >
        <div style={{ display: 'flex', alignItems: 'flex-start', gap: 10, padding: '14px 18px', borderBottom: '1px solid var(--line)' }}>
          <span style={{ display: 'flex', flexDirection: 'column', gap: 3, flex: 1, minWidth: 0 }}>
            {kicker && <span className="mono" style={{ fontSize: 10.5, color: 'var(--muted)', letterSpacing: '.06em', textTransform: 'uppercase' }}>{kicker}</span>}
            <span style={{ fontSize: 15, fontWeight: 600 }}>{title}</span>
          </span>
          <button type="button" className="hv" onClick={requestClose} aria-label={L('Cerrar', 'Close')} style={{ width: 28, height: 28, borderRadius: 7, display: 'grid', placeItems: 'center', flex: 'none' }}><Icon name="close" size={14} stroke={2} /></button>
        </div>
        <div className="scroll-shadows" style={{ padding: 18, overflowY: 'auto', overscrollBehavior: 'contain', display: 'flex', flexDirection: 'column', gap: 14 }}>{children}</div>
        {footer && <div style={{ display: 'flex', alignItems: 'center', gap: 8, padding: '12px 18px', borderTop: '1px solid var(--line)', background: 'color-mix(in srgb, var(--elev) 65%, transparent)' }}>{footer}</div>}
      </div>
    </div>
  )
  return typeof document === 'undefined' ? content : <OverlayPortal>{content}</OverlayPortal>
}

/** Contraseña con el «ojo» para verla mientras se escribe. El botón solo aparece si el campo tiene texto: una
 *  contraseña ya guardada (en el llavero del sistema) nunca llega al panel y no hay nada que mostrar. */
export function PasswordInput({ value, onChange, style, ...rest }) {
  const { L } = useT()
  const [shown, setShown] = useState(false)
  const typed = Boolean(value)
  useEffect(() => {
    if (!typed) setShown(false)
  }, [typed])
  return (
    <div style={{ position: 'relative' }}>
      <input
        {...rest}
        type={typed && shown ? 'text' : 'password'}
        value={value}
        onChange={onChange}
        spellCheck={false}
        style={{ ...inputStyle, ...style, ...(typed ? { paddingRight: 34 } : null) }}
      />
      {typed && (
        <button
          type="button"
          onClick={() => setShown((v) => !v)}
          aria-label={shown ? L('Ocultar contraseña', 'Hide password') : L('Mostrar contraseña', 'Show password')}
          aria-pressed={shown}
          title={shown ? L('Ocultar contraseña', 'Hide password') : L('Mostrar contraseña', 'Show password')}
          style={{
            position: 'absolute', right: 4, top: '50%', transform: 'translateY(-50%)', display: 'grid',
            placeItems: 'center', width: 26, height: 26, padding: 0, border: 0, borderRadius: 6,
            background: 'transparent', color: 'var(--muted)', cursor: 'pointer',
          }}
        >
          <Icon name={shown ? 'eyeOff' : 'eye'} size={15} />
        </button>
      )}
    </div>
  )
}
export function Field({ label, hint, children, error, errorKey = 0, style, group = false }) {
  const Tag = group ? 'div' : 'label'
  const shake = useShake(error, errorKey)
  const cls = [error ? 'field-invalid' : '', shake].filter(Boolean).join(' ')
  return (
    <Tag className={cls || undefined} style={{ display: 'flex', flexDirection: 'column', gap: 5, minWidth: 0, ...style }}>
      <span style={{ fontSize: 12, fontWeight: 500 }}>{label}</span>
      {children}
      {error ? <span className="field-err" role="alert" style={{ fontSize: 11.5, color: 'var(--bad)' }}>{error}</span> : hint && <span style={{ fontSize: 11.5, color: 'var(--muted)' }}>{hint}</span>}
    </Tag>
  )
}

export function Seg({ value, options, onChange, label }) {
  const groupRef = useRef(null)
  const btnRefs = useRef({})
  const [pill, setPill] = useState(null)

  const measure = useCallback(() => {
    const el = btnRefs.current[value]
    if (!el || !groupRef.current) return
    setPill({ x: el.offsetLeft, y: el.offsetTop, w: el.offsetWidth, h: el.offsetHeight })
  }, [value])

  useEffect(() => {
    measure()
    if (typeof ResizeObserver === 'undefined' || !groupRef.current) return undefined
    const ro = new ResizeObserver(measure)
    ro.observe(groupRef.current)
    return () => ro.disconnect()
  }, [measure, options.length])

  return (
    <div
      ref={groupRef}
      role="radiogroup"
      aria-label={label}
      className={`seg-group glass-bar ${pill ? 'has-pill' : ''}`}
      style={{ display: 'flex', flexWrap: 'wrap', padding: 3, borderRadius: 10, gap: 2 }}
    >
      {pill && (
        <span
          className="seg-pill glass-pill"
          aria-hidden="true"
          style={{ width: pill.w, height: pill.h, transform: `translate3d(${pill.x}px, ${pill.y}px, 0)` }}
        />
      )}
      {options.map(([v, l, c]) => (
        <button
          ref={(el) => { if (el) btnRefs.current[v] = el; else delete btnRefs.current[v] }}
          type="button"
          key={v}
          role="radio"
          aria-checked={value === v}
          className={`seg ${value === v ? 'on' : ''}`}
          onClick={() => onChange(v)}
          style={{ display: 'flex', alignItems: 'center', gap: 6, padding: '4px 10px', borderRadius: 6, fontSize: 12, color: value === v ? 'var(--fg)' : 'var(--muted)' }}
        >
          {c && <span style={{ width: 7, height: 7, borderRadius: '50%', background: c }} />}{l}
        </button>
      ))}
    </div>
  )
}

export function Btn({ primary, danger, loading = false, success = false, disabled, className = '', children, style, ...rest }) {
  const base = {
    position: 'relative',
    padding: '7px 14px',
    borderRadius: 7,
    fontWeight: 500,
    fontSize: 13,
    display: 'inline-flex',
    alignItems: 'center',
    justifyContent: 'center',
    gap: 6,
  }
  const variantStyle = success
    ? { background: 'var(--ok)', color: '#0B0D11', border: '1px solid transparent' }
    : primary
      ? { background: 'var(--acc)', color: 'var(--accfg)' }
      : danger
        ? { border: '1px solid rgba(240,82,82,.45)', color: '#F05252' }
        : { border: '1px solid var(--line)' }
  const hideLabel = loading || success
  const cls = [primary || success ? 'btnp' : 'hv', loading ? 'is-loading' : '', className].filter(Boolean).join(' ')
  return (
    <button
      className={cls}
      disabled={disabled || loading}
      aria-busy={loading || undefined}
      style={{ ...base, ...variantStyle, ...style }}
      {...rest}
    >
      <span style={{ visibility: hideLabel ? 'hidden' : 'visible', display: 'inline-flex', alignItems: 'center', justifyContent: 'center', gap: 6 }}>
        {children}
      </span>
      {loading && (
        <span style={{ position: 'absolute', inset: 0, display: 'grid', placeItems: 'center', pointerEvents: 'none' }}>
          <Spinner size={13} />
        </span>
      )}
      {!loading && success && (
        <span className="btn-check-morph" aria-hidden="true" style={{ position: 'absolute', inset: 0, display: 'grid', placeItems: 'center', pointerEvents: 'none' }}>
          <Icon name="check" size={14} stroke={2.4} />
        </span>
      )}
    </button>
  )
}

export const tagsToList = (s) => [...new Set(String(s).split(',').map((x) => x.trim()).filter(Boolean))]

/** Barra de pestañas / toggle con carril y píldora deslizante de vidrio líquido (.glass-bar + .glass-pill). */
export function GlassTabs({ value, options, onChange, label, style, btnStyle }) {
  const groupRef = useRef(null)
  const btnRefs = useRef({})
  const [pill, setPill] = useState(null)

  const measure = useCallback(() => {
    const el = btnRefs.current[value]
    if (!el || !groupRef.current) return
    setPill({ x: el.offsetLeft, y: el.offsetTop, w: el.offsetWidth, h: el.offsetHeight })
  }, [value])

  const keySig = options.map((o) => `${o.id}:${o.count ?? ''}:${o.label}`).join('|')
  useEffect(() => {
    measure()
    if (typeof ResizeObserver === 'undefined' || !groupRef.current) return undefined
    const ro = new ResizeObserver(measure)
    ro.observe(groupRef.current)
    return () => ro.disconnect()
  }, [measure, keySig])

  return (
    <div
      ref={groupRef}
      role="tablist"
      aria-label={label}
      className={`glass-bar ${pill ? 'has-pill' : ''}`}
      style={style}
    >
      {pill && (
        <span
          className="seg-pill glass-pill"
          aria-hidden="true"
          style={{ width: pill.w, height: pill.h, transform: `translate3d(${pill.x}px, ${pill.y}px, 0)` }}
        />
      )}
      {options.map((o) => {
        const active = value === o.id
        return (
          <button
            ref={(el) => { if (el) btnRefs.current[o.id] = el; else delete btnRefs.current[o.id] }}
            key={o.id}
            type="button"
            role="tab"
            aria-selected={active}
            className={`seg ${active ? 'on' : ''}`}
            onClick={() => onChange(o.id)}
            style={{ display: 'inline-flex', alignItems: 'center', gap: 6, padding: '5px 11px', borderRadius: 7, color: active ? 'var(--fg)' : 'var(--muted)', ...btnStyle }}
          >
            {o.dot && <span style={{ width: 7, height: 7, borderRadius: '50%', background: o.dot, flex: 'none' }} />}
            {o.icon && <Icon name={o.icon} size={14} stroke={2} />}
            <span>{o.label}</span>
            {o.count != null && <span className="mono" style={{ fontSize: 10.5, opacity: 0.72 }}>{o.count}</span>}
          </button>
        )
      })}
    </div>
  )
}

const MONTHS_ES = ['Ene', 'Feb', 'Mar', 'Abr', 'May', 'Jun', 'Jul', 'Ago', 'Sep', 'Oct', 'Nov', 'Dic']
const MONTHS_EN = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec']

function parseYM(v) {
  const m = /^(\d{4})-(\d{2})$/.exec(String(v || ''))
  if (m) return { y: Number(m[1]), m: Math.min(12, Math.max(1, Number(m[2]))) }
  const now = new Date()
  return { y: now.getFullYear(), m: now.getMonth() + 1 }
}

const fmtYM = (y, m) => `${y}-${String(m).padStart(2, '0')}`

/** Selector de mes homogéneo con menú flotante de vidrio (.menu-pop.glass). */
export function MonthPicker({ value, onChange, label }) {
  const { en, L } = useT()
  const months = en ? MONTHS_EN : MONTHS_ES
  const sel = parseYM(value)
  const [open, setOpen] = useState(false)
  const [viewYear, setViewYear] = useState(sel.y)
  const boxRef = useRef(null)
  const presence = usePresence(open, 140)

  const toggle = () => {
    setOpen((o) => {
      if (!o) setViewYear(sel.y)
      return !o
    })
  }

  useEffect(() => {
    if (!open) return undefined
    const onDown = (e) => { if (boxRef.current && !boxRef.current.contains(e.target)) setOpen(false) }
    const onKey = (e) => { if (e.key === 'Escape') { e.stopPropagation(); setOpen(false) } }
    window.addEventListener('mousedown', onDown)
    window.addEventListener('keydown', onKey, true)
    return () => {
      window.removeEventListener('mousedown', onDown)
      window.removeEventListener('keydown', onKey, true)
    }
  }, [open])

  const now = new Date()
  const curY = now.getFullYear()
  const curM = now.getMonth() + 1
  const prevDate = new Date(curY, curM - 2, 1)
  const prevYM = fmtYM(prevDate.getFullYear(), prevDate.getMonth() + 1)
  const curYM = fmtYM(curY, curM)

  const pick = (y, m) => {
    onChange?.(fmtYM(y, m))
    setOpen(false)
  }

  return (
    <div ref={boxRef} style={{ position: 'relative', display: 'inline-flex' }}>
      <button
        type="button"
        className={`mp-trigger glass-field ${open ? 'open' : ''}`}
        onClick={toggle}
        aria-haspopup="dialog"
        aria-expanded={open}
        aria-label={label ?? L(`Seleccionar mes (${months[sel.m - 1]} ${sel.y})`, `Select month (${months[sel.m - 1]} ${sel.y})`)}
      >
        <span className="mp-tag mono">{L('MES', 'MONTH')}</span>
        <span className="mp-val">
          <Icon name="calendar" size={13} stroke={1.9} style={{ color: 'var(--acc)', flex: 'none' }} />
          <span className="tnum" style={{ fontWeight: 500 }}>{months[sel.m - 1]} {sel.y}</span>
          <Icon name="chevron" size={12} stroke={2.1} style={{ color: 'var(--muted)', transition: 'transform var(--dur) var(--ease-out)', transform: open ? 'rotate(180deg)' : 'none', flex: 'none' }} />
        </span>
      </button>
      {presence.mounted && (
        <div
          className="menu-pop glass mp-pop"
          data-state={presence.state}
          role="dialog"
          aria-label={L('Selector de mes', 'Month picker')}
        >
          <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 6, marginBottom: 8 }}>
            <button
              type="button"
              className="hv mp-nav"
              onClick={() => setViewYear((y) => y - 1)}
              aria-label={L('Año anterior', 'Previous year')}
            >
              <Icon name="chevron" size={13} stroke={2.2} style={{ transform: 'rotate(90deg)' }} />
            </button>
            <span className="mono tnum" style={{ fontSize: 13, fontWeight: 600, letterSpacing: '.02em' }}>{viewYear}</span>
            <button
              type="button"
              className="hv mp-nav"
              onClick={() => setViewYear((y) => y + 1)}
              aria-label={L('Año siguiente', 'Next year')}
            >
              <Icon name="chevron" size={13} stroke={2.2} style={{ transform: 'rotate(-90deg)' }} />
            </button>
          </div>
          <div className="mp-grid">
            {months.map((name, idx) => {
              const m = idx + 1
              const active = sel.y === viewYear && sel.m === m
              const isCurrent = curY === viewYear && curM === m
              return (
                <button
                  key={m}
                  type="button"
                  aria-pressed={active}
                  className={`mp-cell ${active ? 'on' : 'hv'} ${isCurrent ? 'now' : ''}`}
                  onClick={() => pick(viewYear, m)}
                >
                  {name}
                </button>
              )
            })}
          </div>
          <div style={{ display: 'flex', alignItems: 'center', gap: 6, marginTop: 9, paddingTop: 8, borderTop: '1px solid var(--line)' }}>
            <button type="button" className="hv mp-quick" onClick={() => { onChange?.(prevYM); setOpen(false) }}>
              {L('Mes pasado', 'Last month')}
            </button>
            <button type="button" className="hv mp-quick" onClick={() => { onChange?.(curYM); setOpen(false) }}>
              {L('Este mes', 'This month')}
            </button>
            <span className="mono tnum" style={{ marginLeft: 'auto', fontSize: 10.5, color: 'var(--muted)' }}>{fmtYM(sel.y, sel.m)}</span>
          </div>
        </div>
      )}
    </div>
  )
}

/** Menú desplegable anclado estrictamente al borde del botón disparador (nunca se superpone al botón). */
export function Select({
  value,
  onChange,
  options = [],
  groups = null,
  placeholder = '',
  disabled = false,
  ariaLabel,
  style = {},
  menuMinWidth = 0,
}) {
  const [open, setOpen] = useState(false)
  const [pos, setPos] = useState(null)
  const btnRef = useRef(null)
  const popRef = useRef(null)
  const presence = usePresence(open, 140)

  const flat = groups ? groups.flatMap((g) => g.options || []) : options
  const current = flat.find((o) => String(o.value) === String(value ?? ''))

  const measure = useCallback(() => {
    const btn = btnRef.current
    if (!btn) return
    const r = btn.getBoundingClientRect()
    const gap = 5
    const maxH = 260
    const spaceBelow = window.innerHeight - r.bottom - gap - 10
    const spaceAbove = r.top - gap - 10
    const above = spaceBelow < 150 && spaceAbove > spaceBelow
    const width = Math.max(r.width, menuMinWidth || 0)
    const left = Math.max(8, Math.min(r.left, window.innerWidth - width - 8))
    const maxHeight = Math.max(110, Math.min(maxH, above ? spaceAbove : spaceBelow))
    setPos({
      left,
      width,
      top: above ? undefined : r.bottom + gap,
      bottom: above ? window.innerHeight - r.top + gap : undefined,
      maxHeight,
      origin: above ? 'bottom left' : 'top left',
    })
  }, [menuMinWidth])

  useEffect(() => {
    if (!open) return undefined
    measure()
    const onDown = (e) => {
      if (btnRef.current?.contains(e.target) || popRef.current?.contains(e.target)) return
      setOpen(false)
    }
    const onKey = (e) => { if (e.key === 'Escape') setOpen(false) }
    window.addEventListener('resize', measure)
    window.addEventListener('scroll', measure, true)
    document.addEventListener('mousedown', onDown)
    document.addEventListener('keydown', onKey)
    return () => {
      window.removeEventListener('resize', measure)
      window.removeEventListener('scroll', measure, true)
      document.removeEventListener('mousedown', onDown)
      document.removeEventListener('keydown', onKey)
    }
  }, [open, measure])

  const pick = (val) => {
    onChange?.(val)
    setOpen(false)
  }

  const renderOpt = (opt) => {
    const active = String(opt.value) === String(value ?? '')
    return (
      <button
        key={String(opt.value)}
        type="button"
        role="option"
        aria-selected={active}
        className="hv"
        onClick={() => pick(opt.value)}
        style={{
          width: '100%',
          textAlign: 'left',
          padding: '6px 10px',
          borderRadius: 6,
          fontSize: 12.5,
          display: 'flex',
          alignItems: 'center',
          justifyContent: 'space-between',
          gap: 8,
          background: active ? 'rgba(124,124,240,.14)' : 'transparent',
          color: active ? 'var(--fg)' : 'var(--fg)',
          fontWeight: active ? 600 : 400,
        }}
      >
        <span className="trunc">{opt.label}</span>
        {active && <Icon name="check" size={12} stroke={2.4} style={{ color: 'var(--acc)', flex: 'none' }} />}
      </button>
    )
  }

  return (
    <>
      <button
        ref={btnRef}
        type="button"
        role="combobox"
        aria-expanded={open}
        aria-label={ariaLabel}
        disabled={disabled}
        onClick={() => !disabled && setOpen((v) => !v)}
        style={{
          ...inputStyle,
          display: 'inline-flex',
          alignItems: 'center',
          justifyContent: 'space-between',
          gap: 8,
          cursor: disabled ? 'not-allowed' : 'pointer',
          opacity: disabled ? 0.55 : 1,
          textAlign: 'left',
          ...style,
        }}
      >
        <span className="trunc" style={{ color: current ? 'var(--fg)' : 'var(--muted)' }}>
          {current ? current.label : placeholder}
        </span>
        <Icon
          name="chevron"
          size={12}
          stroke={2}
          style={{
            color: 'var(--muted)',
            flex: 'none',
            transform: open ? 'rotate(180deg)' : 'none',
            transition: 'transform 160ms ease',
          }}
        />
      </button>
      {presence.mounted && pos && typeof document !== 'undefined' && createPortal(
        <div
          ref={popRef}
          role="listbox"
          className="menu-pop glass scroll-shadows"
          data-state={presence.state}
          style={{
            position: 'fixed',
            left: pos.left,
            top: pos.top,
            bottom: pos.bottom,
            width: pos.width,
            maxHeight: pos.maxHeight,
            overflowY: 'auto',
            zIndex: 9999,
            padding: 5,
            borderRadius: 10,
            border: '1px solid var(--line)',
            background: 'var(--card)',
            boxShadow: '0 14px 36px rgba(0,0,0,.32)',
            transformOrigin: pos.origin,
            display: 'flex',
            flexDirection: 'column',
            gap: 2,
          }}
        >
          {groups
            ? groups.map((g, gi) => (
                <div key={g.label || gi} style={{ marginTop: gi > 0 ? 4 : 0 }}>
                  {g.label && (
                    <div style={{ padding: '4px 10px 2px', fontSize: 11, fontWeight: 600, color: 'var(--muted)' }}>
                      {g.label}
                    </div>
                  )}
                  {(g.options || []).map(renderOpt)}
                </div>
              ))
            : options.map(renderOpt)}
        </div>,
        document.body,
      )}
    </>
  )
}
