import { useCallback, useEffect, useState } from 'react'
import { api } from '@/core/api'
import { useT } from '@/core/i18n'
import { useSettings } from '@/core/settings'
import { usePresence } from '@/shared/utils/motion'
import { Btn, inputStyle } from '@/shared/components/Form'

/* Emparejamiento del navegador con el panel (#728). El backend muestra un código de 6 dígitos en una ventana del
   sistema (o en la terminal donde corre); quien lo escribe aquí recibe una cookie HttpOnly. Solo un navegador
   emparejado confirma acciones externas o de repositorio: un agente tiene la clave Bearer, pero no ve ese código. */

export function usePanelSession() {
  const [s, setS] = useState(null)
  const reload = useCallback(() => api.get('/api/panel/session').then(setS).catch(() => {}), [])
  useEffect(() => {
    reload()
    window.addEventListener('focus', reload)
    return () => window.removeEventListener('focus', reload)
  }, [reload])
  return { loaded: !!s, paired: !!s?.paired, sessions: s?.sessions ?? 0, days: s?.session_days ?? 30, reload }
}

export function PairBrowser({ onPaired, intro = true }) {
  const { L } = useT()
  const settingsCtx = useSettings()
  const [how, setHow] = useState('')
  const [code, setCode] = useState('')
  const [busy, setBusy] = useState(null)
  const [err, setErr] = useState('')

  const start = async () => {
    setBusy('start'); setErr('')
    try { const r = await api.post('/api/panel/pair/start'); setHow(r.delivered); setCode('') } catch (e) { setErr(e.message) } finally { setBusy(null) }
  }
  const finish = async () => {
    if (!/^\d{6}$/.test(code.trim())) { setErr(L('El código tiene 6 dígitos', 'The code has 6 digits')); return }
    setBusy('finish'); setErr('')
    try {
      await api.post('/api/panel/pair/complete', { code: code.trim() })
      setHow(''); setCode('')
      settingsCtx?.reload?.()
      onPaired?.()
    } catch (e) { setErr(e.message) } finally { setBusy(null) }
  }

  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: 8 }}>
      {intro && !how && (
        <span style={{ fontSize: 12.5, color: 'var(--muted)' }}>
          {L('Te mostraremos un código en una ventana del sistema. Un agente no puede verlo, así que solo tú puedes confirmar estas acciones.',
            'We will show you a code in a system window. Agents cannot see it, so only you can confirm these actions.')}
        </span>
      )}
      {how && (
        <span style={{ fontSize: 12.5 }}>
          {how === 'terminal'
            ? L('Escribe el código que ha aparecido en la terminal donde arrancaste Spec2Ship.', 'Type the code shown in the terminal where you started Spec2Ship.')
            : L('Escribe el código que ha aparecido en la ventana del sistema. Caduca en 2 minutos.', 'Type the code shown in the system window. It expires in 2 minutes.')}
        </span>
      )}
      <div style={{ display: 'flex', gap: 8, alignItems: 'center', flexWrap: 'wrap' }}>
        {how ? (
          <>
            <input className="mono" value={code} inputMode="numeric" autoComplete="one-time-code" maxLength={6} placeholder="000000" aria-label={L('Código de emparejamiento', 'Pairing code')}
              onChange={(e) => { setCode(e.target.value.replace(/\D/g, '')); setErr('') }}
              onKeyDown={(e) => { if (e.key === 'Enter') { e.preventDefault(); finish() } }}
              style={{ ...inputStyle, width: 120, letterSpacing: '.3em', textAlign: 'center' }} />
            <Btn primary type="button" onClick={finish} disabled={!!busy} loading={busy === 'finish'}>{L('Emparejar', 'Pair')}</Btn>
            <Btn type="button" onClick={start} disabled={!!busy} loading={busy === 'start'}>{L('Pedir otro', 'New code')}</Btn>
          </>
        ) : (
          <Btn primary type="button" onClick={start} loading={busy === 'start'}>{L('Emparejar este navegador', 'Pair this browser')}</Btn>
        )}
      </div>
      {err && <span role="alert" style={{ fontSize: 12, color: 'var(--bad)' }}>{err}</span>}
    </div>
  )
}

/* Aviso global: hay navegadores emparejados y este no lo está (no recibe la clave, así que no puede escribir). */
export function PairBanner() {
  const { L } = useT()
  const s = usePanelSession()
  const show = Boolean(s.loaded && !s.paired && s.sessions)
  const { mounted, state } = usePresence(show, 220)
  if (!mounted) return null
  return (
    <div className="banner-wrap" data-state={state}>
      <div className="banner-inner">
        <div role="status" style={{ padding: '10px 20px', borderBottom: '1px solid rgba(210,153,34,.4)', background: 'rgba(210,153,34,.08)', display: 'flex', gap: 14, alignItems: 'center', flexWrap: 'wrap' }}>
          <span style={{ fontSize: 12.5, color: 'var(--warn)', flex: '1 1 320px' }}>
            {L('Este navegador no está emparejado con el panel: puedes consultar, pero no hacer cambios hasta emparejarlo.',
              'This browser is not paired with the panel: you can browse, but cannot make changes until you pair it.')}
          </span>
          <PairBrowser intro={false} onPaired={s.reload} />
        </div>
      </div>
    </div>
  )
}
