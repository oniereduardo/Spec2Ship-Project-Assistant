import test from 'node:test'
import assert from 'node:assert/strict'

import { routeFix } from '../src/features/integrations/utils/egress.js'

const EN = (es, en) => en
const fix = (over = {}) => ({ kind: 'route', interface: 'en0', supported: true, installed: false, allowed: false,
  active: false, ...over })

test('S2S-134: con VPN de túnel completo se ofrece permitir la salida por la red elegida', () => {
  const r = routeFix(fix())
  assert.match(r.text, /en0/)
  assert.equal(r.action, 'Permitir salir por en0 aunque haya VPN')
  assert.equal(routeFix(fix(), EN).action, 'Allow en0 even with the VPN on')
})

test('S2S-134: ya permitida pero sin ruta activa → volver a aplicar; activa → sin botón (cortafuegos de la VPN)', () => {
  assert.equal(routeFix(fix({ installed: true, allowed: true })).action, 'Volver a aplicar')
  const active = routeFix(fix({ installed: true, allowed: true, active: true }))
  assert.equal(active.action, null)
  assert.match(active.text, /cortafuegos/)
})

test('S2S-134: fuera de macOS no hay botón: lo decide el cliente VPN', () => {
  const r = routeFix(fix({ supported: false }), EN)
  assert.equal(r.action, null)
  assert.match(r.text, /split tunnel/)
})

test('S2S-134: sin propuesta no se muestra nada', () => {
  assert.equal(routeFix(undefined), null)
  assert.equal(routeFix({ kind: 'otro' }), null)
})
