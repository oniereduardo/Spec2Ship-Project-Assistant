import test from 'node:test'
import assert from 'node:assert/strict'
import { readFile } from 'node:fs/promises'

import { resetConfirmation } from '../src/features/settings/utils/databaseReset.js'

const EN = (es, en) => en

test('S2S-117 CA-05: la confirmación dice qué va a pasar y se pide siempre', () => {
  const c = resetConfirmation('windows', false)
  assert.equal(c.always, true) // aunque «confirmar antes de ejecutar» esté desactivado
  assert.equal(c.danger, true)
  assert.match(c.title, /Restablecer la contraseña de PostgreSQL/)
  assert.equal(c.steps.length, 2)
  assert.match(c.steps[0], /contraseña nueva al usuario «postgres»/)
  assert.match(c.steps[1], /copia tus proyectos y tareas de SQLite a PostgreSQL/)
  assert.match(c.warning, /UAC/)
})

test('S2S-117 CA-05: como administrador avisa de que el sistema no preguntará', () => {
  const c = resetConfirmation('windows', true)
  assert.doesNotMatch(c.warning, /UAC/)
  assert.match(c.warning, /única confirmación/)
  assert.match(resetConfirmation('linux', true, EN).warning, /only confirmation/)
})

test('S2S-117: macOS y Linux preparan el acceso (sin aviso de UAC)', () => {
  for (const p of ['darwin', 'linux']) {
    const c = resetConfirmation(p, false, EN)
    assert.match(c.title, /Set up PostgreSQL access/)
    assert.match(c.steps[0], /new password, plus the spec2ship database/)
    assert.equal(c.warning, null)
    assert.equal(c.ok, 'Set up and switch')
  }
})

test('S2S-117 CA-05: el botón pide la confirmación y envía confirm: true', async () => {
  const src = await readFile(new URL('../src/features/settings/components/DatabaseCard.jsx', import.meta.url), 'utf8')
  const i = src.indexOf('resetConfirmation(st.platform, st.elevated, L)')
  const j = src.indexOf('"/api/system/database/reset-postgres", { confirm: true }')
  assert.ok(i > 0 && j > i, 'la llamada al restablecimiento va después de confirmar')
  assert.match(src.slice(i, j), /if \(await confirm\(/)
})
