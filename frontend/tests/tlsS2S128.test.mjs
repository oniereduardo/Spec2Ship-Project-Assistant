import test from 'node:test'
import assert from 'node:assert/strict'
import { readFile } from 'node:fs/promises'

import { certRows, day, importPayload, safeLink, shortFingerprint, tokenHint } from '../src/features/integrations/utils/tls.js'

const SHA = Array.from({ length: 32 }, (_, i) => i.toString(16).padStart(2, '0').toUpperCase()).join(':')
const EN = (es, en) => en

test('S2S-128: huella abreviada y fecha sin zona horaria', () => {
  assert.equal(shortFingerprint(SHA), '00:01:02:03:04:05:06:07…1C:1D:1E:1F')
  assert.equal(shortFingerprint('AB:CD'), 'AB:CD')
  assert.equal(day('2026-12-31T23:59:59+00:00'), '2026-12-31')
  assert.equal(day(''), '')
})

test('S2S-128: filas del certificado a revisar antes de confiar (CA-02)', () => {
  const info = { subject: 'CN=Proxy Root, O=Banco', issuer: 'CN=Proxy Root, O=Banco', self_signed: true,
    not_before: '2026-01-01T00:00:00+00:00', not_after: '2036-01-01T00:00:00+00:00', sha256: SHA }
  const rows = certRows(info, EN)
  assert.deepEqual(rows.map(([k]) => k), ['Issued to', 'Issued by', 'Valid', 'SHA-256'])
  assert.equal(rows[1][1], 'CN=Proxy Root, O=Banco (root, self-signed)')
  assert.equal(rows[2][1], '2026-01-01 → 2036-01-01')
  assert.equal(rows[3][1], SHA)
  assert.deepEqual(certRows(null), [])
})

test('S2S-128: importar .pem (texto) o .cer (DER en base64) (CA-07)', () => {
  const pem = '-----BEGIN CERTIFICATE-----\nMIIB\n-----END CERTIFICATE-----\n'
  assert.deepEqual(importPayload(new TextEncoder().encode(pem)), { data: pem })
  const der = new Uint8Array([0x30, 0x82, 0x01, 0xff, 0x00, 0x80])
  assert.deepEqual(importPayload(der.buffer), { data: Buffer.from(der).toString('base64') })
  const big = new Uint8Array(100_000).fill(7)
  assert.equal(importPayload(big).data, Buffer.from(big).toString('base64')) // por bloques, sin desbordar la pila
})

test('S2S-128: aviso del token según el permiso que falta (CA-08/09/11)', () => {
  assert.equal(tokenHint(null), '')
  assert.equal(tokenHint({ missing: 'read_api', has: ['read_user'] }), 'Al token le falta el permiso «read_api»: no podrá leer merge requests ni pipelines.')
  assert.equal(tokenHint({ missing: 'read_api', required: ['api', 'read_api'] }, EN), 'The token lacks the “read_api” permission.')
  assert.equal(tokenHint({ missing: 'repo', has: [] }, EN), 'The token does not have the “repo” permission: it will only see public repositories.')
})

test('S2S-128: solo enlaces http(s) del backend', () => {
  assert.equal(safeLink('https://gitlab.corp/-/user_settings/personal_access_tokens?name=Spec2Ship&scopes=read_api'),
    'https://gitlab.corp/-/user_settings/personal_access_tokens?name=Spec2Ship&scopes=read_api')
  for (const bad of ['javascript:alert(1)', 'data:text/html,x', '', undefined, 'https://a b']) assert.equal(safeLink(bad), '', String(bad))
})

test('S2S-128: el panel enlaza el bloque del certificado y el aviso del token', async () => {
  const read = (p) => readFile(new URL(p, import.meta.url), 'utf8')
  const block = await read('../src/features/integrations/components/TlsTrustBlock.jsx')
  const fields = await read('../src/features/integrations/components/EgressFields.jsx')
  const modal = await read('../src/features/integrations/components/ConnectorModal.jsx')
  const repo = await read('../src/pages/RepoPage.jsx')
  const settings = await read('../src/pages/SettingsPage.jsx')
  // Confiar envía la huella que vio el usuario; dejar de confiar e importar, a sus endpoints
  assert.match(block, /api\.post\(`\/api\/integrations\/\$\{connId\}\/tls\/trust`, \{ sha256: tls\.proposed\.sha256 \}\)/)
  assert.match(block, /api\.del\(`\/api\/integrations\/\$\{connId\}\/tls\/trust`\)/)
  assert.match(block, /api\.post\(`\/api\/integrations\/\$\{connId\}\/tls\/import`, body\)/)
  assert.match(block, /quien controle este certificado podría leer tu token/)
  assert.doesNotMatch(block, /verify|insecure|skip/i) // nunca una opción de saltarse la verificación
  assert.match(fields, /<TlsTrustBlock connId=\{connId\} tls=\{testResult\?\.tls \?\? null\}/)
  assert.match(fields, /rel="noopener noreferrer"/)
  assert.match(modal, /connId=\{item\.id\}[\s\S]*?trusted=\{item\.tls_trusted\}/)
  assert.match(modal, /testState\.token && <TokenHint token=\{testState\.token\} \/>/)
  assert.match(repo, /safeLink\(host\.token_url\)/)
  // Configurar integraciones › conexión: mismo bloque y mismo aviso
  assert.match(settings, /connId=\{item\.id\}\s+trusted=\{item\.tls_trusted\}/)
  assert.match(settings, /item\.last_test\?\.token && !routeTest\?\.api && <TokenHint token=\{item\.last_test\.token\} \/>/)
})
