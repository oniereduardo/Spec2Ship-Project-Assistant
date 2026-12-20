import test from 'node:test'
import assert from 'node:assert/strict'
import { readFile } from 'node:fs/promises'

import {
  apiFieldErrors, interfaceStatus, routeForm, routePayload, routeSummary, validHost, validateRoute, vpnBypass,
} from '../src/features/integrations/utils/egress.js'

const IFACES = [
  { id: 'en0', label: 'Wi-Fi', kind: 'wifi', up: true, ipv4: ['192.168.1.20'], ipv6: [] },
  { id: 'utun4', label: 'VPN (utun4)', kind: 'vpn', up: true, ipv4: ['10.8.0.2'], ipv6: [] },
  { id: 'en7', label: 'Ethernet', kind: 'ethernet', up: false, ipv4: [], ipv6: [] },
  { id: 'en8', label: 'Ethernet 2', kind: 'ethernet', up: true, ipv4: [], ipv6: [] },
]

test('S2S-126: sin configuración la ruta es Sistema y el payload no cambia nada (CA-01)', () => {
  assert.deepEqual(routePayload(routeForm(undefined)), { mode: 'system' })
  assert.deepEqual(routePayload(routeForm({ mode: 'raro' })), { mode: 'system' })
  assert.equal(routeSummary(undefined, (es, en) => en), 'System')
})

test('S2S-126: ida y vuelta del formulario con proxy Digest por una red', () => {
  const api = { mode: 'proxy', proxy: { host: 'proxy.banco', port: 8080, auth: 'digest', user: 'ana', via_interface: 'en7', has_password: true } }
  const f = routeForm(api)
  assert.equal(f.port, '8080')
  assert.deepEqual(routePayload(f), { mode: 'proxy', proxy: { host: 'proxy.banco', port: 8080, auth: 'digest', user: 'ana', via_interface: 'en7' } })
  assert.deepEqual(routePayload({ ...f, auth: 'none' }).proxy.user, '')
  assert.equal(routeSummary(api), 'Proxy proxy.banco:8080 por la red en7')
})

test('S2S-126: validación por campo, igual que la del backend (CA-10)', () => {
  const base = routeForm({ mode: 'proxy', proxy: { host: 'proxy.banco', port: 8080 } })
  assert.deepEqual(validateRoute(base), {})
  assert.ok(validateRoute({ ...base, host: 'http://proxy.banco' })['proxy.host'])
  assert.ok(validateRoute({ ...base, host: 'ana@proxy' })['proxy.host'])
  assert.ok(validateRoute({ ...base, port: '70000' })['proxy.port'])
  assert.ok(validateRoute({ ...base, port: '' })['proxy.port'])
  const basic = { ...base, auth: 'basic', user: '' }
  assert.deepEqual(Object.keys(validateRoute(basic)).sort(), ['proxy.password', 'proxy.user'])
  assert.ok(validateRoute({ ...basic, user: 'a:b' }, { password: 'x' })['proxy.user'].includes('«:»'))
  // La contraseña guardada vale: el campo vacío la conserva
  assert.deepEqual(validateRoute({ ...basic, user: 'ana' }, { hasPassword: true }), {})
  assert.ok(validateRoute(routeForm({ mode: 'interface', interface: '' })).interface)
  assert.equal(validateRoute({ ...base, port: '0' }, {}, (es, en) => en)['proxy.port'], 'The proxy port must be between 1 and 65535')
})

test('S2S-126: hosts de proxy válidos (nombre, IPv4, IPv6)', () => {
  for (const h of ['proxy.banco', '10.0.0.5', '[fd00::1]', 'fd00::1']) assert.ok(validHost(h), h)
  for (const h of ['', 'proxy/ruta', 'https://p', '-mal.com', 'a b']) assert.ok(!validHost(h), h)
})

test('S2S-126: estado de la red elegida (CA-03/CA-04: activa, desactivada, sin IP, ausente)', () => {
  assert.equal(interfaceStatus('en0', IFACES), 'ok')
  assert.equal(interfaceStatus('en7', IFACES), 'down')
  assert.equal(interfaceStatus('en8', IFACES), 'noip')
  assert.equal(interfaceStatus('utun9', IFACES), 'missing')
})

test('S2S-126: aviso de VPN solo si hay una activa y la ruta sale por otra red', () => {
  assert.equal(vpnBypass(routeForm({ mode: 'interface', interface: 'en0' }), IFACES), true)
  assert.equal(vpnBypass(routeForm({ mode: 'interface', interface: 'utun4' }), IFACES), false)
  assert.equal(vpnBypass(routeForm({ mode: 'proxy', proxy: { host: 'p', port: 1, via_interface: 'en0' } }), IFACES), true)
  assert.equal(vpnBypass(routeForm({ mode: 'proxy', proxy: { host: 'p', port: 1 } }), IFACES), false)
  assert.equal(vpnBypass(routeForm({ mode: 'interface', interface: 'en0' }), IFACES.filter((i) => i.kind !== 'vpn')), false)
})

test('S2S-126: los 422 por campo de la API van a su campo', () => {
  assert.deepEqual(apiFieldErrors([
    { loc: ['body', 'egress', 'proxy', 'host'], field: 'proxy.host', msg: 'mal host', type: 'value_error' },
    { loc: ['body', 'egress', 'interface'], msg: 'sin red', type: 'value_error' },
  ]), { 'proxy.host': 'mal host', interface: 'sin red' })
  assert.deepEqual(apiFieldErrors('texto'), {})
  assert.deepEqual(apiFieldErrors([{ loc: ['body', 'url'], msg: 'x' }]), {})
})

test('S2S-126: la contraseña del proxy tiene el «ojo» solo mientras se escribe (nunca la guardada)', async () => {
  const { readFile } = await import('node:fs/promises')
  const form = await readFile(new URL('../src/shared/components/Form.jsx', import.meta.url), 'utf8')
  const fields = await readFile(new URL('../src/features/integrations/components/EgressFields.jsx', import.meta.url), 'utf8')
  const pi = form.slice(form.indexOf('export function PasswordInput'), form.indexOf('export function Field('))
  assert.match(pi, /type=\{typed && shown \? 'text' : 'password'\}/)
  assert.match(pi, /\{typed && \(\s*<button\s+type="button"/)
  assert.match(pi, /aria-pressed=\{shown\}/)
  assert.match(pi, /if \(!typed\) setShown\(false\)/) // al vaciarlo vuelve a ocultarse
  assert.match(fields, /<PasswordInput[\s\S]*?value=\{password\}/)
  assert.doesNotMatch(fields, /type="password"/)
})

test('S2S-127: proxy NTLM con DOMINIO\\usuario: ida y vuelta y validación del usuario', () => {
  const api = { mode: 'proxy', proxy: { host: 'proxy.banco', port: 8080, auth: 'ntlm', user: 'BANCO\\ana', via_interface: '', has_password: true } }
  const f = routeForm(api)
  assert.equal(f.auth, 'ntlm')
  assert.deepEqual(routePayload(f), { mode: 'proxy', proxy: { host: 'proxy.banco', port: 8080, auth: 'ntlm', user: 'BANCO\\ana', via_interface: '' } })
  const L = (es) => es
  assert.deepEqual(validateRoute(f, { hasPassword: true }, L), {})
  for (const bad of ['BANCO\\', '@banco', 'ana@']) {
    assert.equal(validateRoute({ ...f, user: bad }, { hasPassword: true }, L)['proxy.user'], 'Escribe el usuario como DOMINIO\\usuario o usuario@dominio')
  }
  assert.deepEqual(validateRoute({ ...f, user: 'ana@banco.local' }, { hasPassword: true }, L), {})
})

test('S2S-083: ApiManagersPanel integra EgressFields, apiBase y confianza TLS por certificado', async () => {
  const apim = await readFile(
    new URL('../src/features/integrations/components/ApiManagersPanel.jsx', import.meta.url),
    'utf8',
  )
  assert.match(apim, /<EgressFields/)
  assert.match(apim, /apiBase=\{m\.id \? `\/api\/api-managers\/\$\{encodeURIComponent\(m\.id\)\}` : ''\}/)
  assert.match(apim, /\/egress\/test/)
  assert.match(apim, /routeSummary\(m\.egress, L\)/)
})
