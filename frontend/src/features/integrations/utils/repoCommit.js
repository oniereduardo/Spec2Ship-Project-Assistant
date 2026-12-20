// S2S-084: funciones puras para selección de archivos, inserción de [CÓDIGO], parseo de diff y estado de push.

/** Sincroniza el conjunto de rutas seleccionadas con los cambios actuales del repositorio. */
export function syncSelection(prev, changes, initialized = false) {
  const valid = new Set((changes ?? []).map((c) => c.path))
  if (!initialized) return new Set(valid)
  const next = new Set()
  for (const p of prev ?? []) {
    if (valid.has(p)) next.add(p)
  }
  return next
}

export function togglePath(selected, path) {
  const next = new Set(selected ?? [])
  if (next.has(path)) next.delete(path)
  else next.add(path)
  return next
}

/** Inserta `[CODE]` en el mensaje de commit respetando Conventional Commits y evitando duplicados. */
export function insertTaskCode(message, code) {
  const cleanCode = String(code ?? '').trim()
  if (!cleanCode) return String(message ?? '')
  const text = String(message ?? '')
  const token = `[${cleanCode}]`
  if (new RegExp(`\\[${cleanCode.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')}\\]`, 'i').test(text)) {
    return text
  }
  const conv = text.match(/^([a-z]+(?:\([^)]+\))?!?:\s*)(.*)$/s)
  if (conv) return `${conv[1]}${token} ${conv[2]}`.trimEnd()
  if (!text.trim()) return `${token} `
  return `${token} ${text.trimStart()}`
}

/** Clasifica cada línea de un diff unificado para resaltado ligero en la UI. */
export function parseDiffLines(diffText) {
  if (!diffText) return []
  return String(diffText).split('\n').map((text) => {
    if (text.startsWith('+++') || text.startsWith('---') || text.startsWith('diff --git') || text.startsWith('index ')) {
      return { kind: 'meta', text }
    }
    if (text.startsWith('@@')) return { kind: 'hunk', text }
    if (text.startsWith('+')) return { kind: 'add', text }
    if (text.startsWith('-')) return { kind: 'del', text }
    return { kind: 'ctx', text }
  })
}

/** Estado del botón Push / Publicar rama en la cabecera de Repositorio. */
export function pushButtonState(repo) {
  if (!repo || !repo.remotes?.length || !repo.branch || repo.branch === 'HEAD') {
    return { visible: false, enabled: false, isPublish: false, count: 0 }
  }
  if (!repo.upstream) {
    return { visible: true, enabled: true, isPublish: true, count: 0 }
  }
  const ahead = Number(repo.ahead || 0)
  return { visible: true, enabled: ahead > 0, isPublish: false, count: ahead }
}
