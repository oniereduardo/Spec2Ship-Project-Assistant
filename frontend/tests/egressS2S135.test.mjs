import test from 'node:test'
import assert from 'node:assert/strict'

import { routeFix, routeForm, routePayload, validIp, validateRoute } from '../src/features/integrations/utils/egress.js'

const EN = (es, en) => en

test('S2S-135: la IP fija del servidor se carga, se envía solo si hay y vacía no cambia nada', () => {
  const f = routeForm({ mode: 'interface', interface: 'Wi-Fi 2', server_ip: '10.50.0.204' })
  assert.equal(f.serverIp, '10.50.0.204')
  assert.deepEqual(routePayload({ ...f, serverIp: ' 10.50.0.204 ' }),
    { mode: 'interface', interface: 'Wi-Fi 2', server_ip: '10.50.0.204' })
  assert.deepEqual(routePayload({ ...f, serverIp: '' }), { mode: 'interface', interface: 'Wi-Fi 2' })
  assert.equal(routeForm({ mode: 'interface', interface: 'en0' }).serverIp, '')
})

test('S2S-135: solo una IP, sin nombre ni puerto', () => {
  for (const ok of ['10.50.0.204', 'fd00::204', '[fd00::204]']) assert.ok(validIp(ok), ok)
  for (const bad of ['gitlab.xutil.cu', '10.50.0.204:443', '10.50.0.999', 'https://10.50.0.204']) assert.ok(!validIp(bad), bad)
  const f = { ...routeForm({ mode: 'interface', interface: 'Wi-Fi 2' }), serverIp: 'gitlab.xutil.cu' }
  assert.match(validateRoute(f, {}, EN).server_ip, /only an IP/)
  assert.deepEqual(validateRoute({ ...f, serverIp: '' }), {})
})

test('S2S-135: si la VPN bloquea el DNS, el aviso lleva a la IP del servidor (sin botón)', () => {
  const r = routeFix({ kind: 'server-ip', interface: 'Wi-Fi 2' })
  assert.equal(r.action, null)
  assert.equal(r.field, 'server_ip')
  assert.match(r.text, /Wi-Fi 2/)
  assert.match(r.text, /IP del servidor/)
  assert.match(routeFix({ kind: 'server-ip', interface: 'Wi-Fi 2' }, EN).text, /block-outside-dns/)
})
