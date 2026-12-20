import test from 'node:test'
import assert from 'node:assert/strict'
import { readFile } from 'node:fs/promises'

import { insertTaskCode, parseDiffLines, pushButtonState, syncSelection, togglePath } from '../src/features/integrations/utils/repoCommit.js'

test('S2S-084: syncSelection selecciona todo al inicio y preserva la selección tras recargas', () => {
  const changes = [{ path: 'a.py' }, { path: 'b.py' }]
  const initial = syncSelection(new Set(), changes, false)
  assert.deepEqual([...initial], ['a.py', 'b.py'])

  const toggled = togglePath(initial, 'b.py')
  assert.deepEqual([...toggled], ['a.py'])

  const afterReload = syncSelection(toggled, [{ path: 'a.py' }, { path: 'c.py' }], true)
  assert.deepEqual([...afterReload], ['a.py'])
})

test('S2S-084: insertTaskCode respeta Conventional Commits y evita duplicados', () => {
  assert.equal(insertTaskCode('', 'S2S-084'), '[S2S-084] ')
  assert.equal(insertTaskCode('feat(repo): añadir push', 'S2S-084'), 'feat(repo): [S2S-084] añadir push')
  assert.equal(insertTaskCode('feat(repo): [S2S-084] añadir push', 'S2S-084'), 'feat(repo): [S2S-084] añadir push')
  assert.equal(insertTaskCode('arreglar diff', 'S2S-084'), '[S2S-084] arreglar diff')
})

test('S2S-084: parseDiffLines clasifica metadatos, hunks, altas y bajas', () => {
  const lines = parseDiffLines('--- a/x.py\n+++ b/x.py\n@@ -1,2 +1,2 @@\n-old\n+new\n ctx')
  assert.deepEqual(lines.map((l) => l.kind), ['meta', 'meta', 'hunk', 'del', 'add', 'ctx'])
})

test('S2S-084: pushButtonState distingue publicar rama local, push con ahead y sin remoto', () => {
  assert.equal(pushButtonState(null).visible, false)
  assert.equal(pushButtonState({ branch: 'HEAD', remotes: [{ name: 'origin' }] }).visible, false)
  assert.deepEqual(pushButtonState({ branch: 'feat/x', upstream: null, remotes: [{ name: 'origin' }] }), {
    visible: true, enabled: true, isPublish: true, count: 0,
  })
  assert.deepEqual(pushButtonState({ branch: 'main', upstream: 'origin/main', ahead: 2, remotes: [{ name: 'origin' }] }), {
    visible: true, enabled: true, isPublish: false, count: 2,
  })
  assert.deepEqual(pushButtonState({ branch: 'main', upstream: 'origin/main', ahead: 0, remotes: [{ name: 'origin' }] }), {
    visible: true, enabled: false, isPublish: false, count: 0,
  })
})

test('S2S-084: RepoPage integra RepoCommitPanel y botón de push con sesión emparejada', async () => {
  const repo = await readFile(new URL('../src/pages/RepoPage.jsx', import.meta.url), 'utf8')
  const panel = await readFile(new URL('../src/features/integrations/components/RepoCommitPanel.jsx', import.meta.url), 'utf8')
  assert.match(repo, /<RepoCommitPanel/)
  assert.match(repo, /\/api\/repo\/\$\{sel\}\/push/)
  assert.match(panel, /\/diff\?path=/)
  assert.match(panel, /\/commit/)
  assert.match(panel, /<PairBrowser/)
})
