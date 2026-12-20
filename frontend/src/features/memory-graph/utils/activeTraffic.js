const linkEndId = (end) => (typeof end === 'object' && end !== null ? end.id : end)

const cleanId = (v) => (typeof v === 'string' ? v.trim() : '')

/**
 * Resuelve los IDs de aristas que deben iluminarse en la Red Neuronal ante un evento SSE.
 * Solo ilumina conexiones utilizadas activamente por un agente vía `graph.activity` (con `payload.agent`);
 * jamás ilumina todas las aristas de un proyecto ni eventos masivos (`graph.synced`, `task.*`, etc.).
 */
export function resolveActiveTrafficLinkIds(msg, links = []) {
  if (!msg || msg.event !== 'graph.activity' || !Array.isArray(links) || links.length === 0) {
    return []
  }
  const payload = msg.payload && typeof msg.payload === 'object' ? msg.payload : {}
  // S2S-089: solo hay tráfico si un agente está usando esas conexiones. El backend ya no publica la actividad
  // del panel (vista previa del contexto, lectura de reglas…); un evento sin agente se ignora por si acaso.
  if (!cleanId(payload.agent)) return []

  // 1. Si el payload indica aristas concretas, iluminar exactamente esa lista.
  if (Array.isArray(payload.edge_ids) && payload.edge_ids.length > 0) {
    const wanted = new Set(payload.edge_ids.map((id) => String(id)))
    return links.filter((lk) => wanted.has(String(lk.id))).map((lk) => lk.id)
  }

  const specificNodes = new Set()
  const projectNodes = new Set()

  const addId = (raw) => {
    const id = cleanId(raw)
    if (!id) return
    if (id.startsWith('project:')) projectNodes.add(id)
    else specificNodes.add(id)
  }

  addId(payload.node_id)
  if (Array.isArray(payload.node_ids)) payload.node_ids.forEach(addId)

  const pid = cleanId(payload.project_id) || cleanId(payload.project)
  if (pid) projectNodes.add(pid.startsWith('project:') ? pid : `project:${pid}`)

  const targetKey = cleanId(payload.canonical_key)

  const matchesSpecific = (id) => {
    if (!id || id.startsWith('project:')) return false
    if (specificNodes.has(id)) return true
    if (!targetKey) return false
    return id === targetKey || id === `canonical:${targetKey}` || id.endsWith(`:${targetKey}`)
  }

  const matched = []

  // 2. Sin nodos concretos (solo proyecto/s): únicamente enlaces directos entre ≥ 2 proyectos explícitos.
  if (specificNodes.size === 0 && !targetKey) {
    if (projectNodes.size < 2) return []
    for (const lk of links) {
      const s = cleanId(linkEndId(lk.source))
      const t = cleanId(linkEndId(lk.target))
      if (s && t && s !== t && projectNodes.has(s) && projectNodes.has(t)) {
        matched.push(lk.id)
      }
    }
    return matched
  }

  // 3. Con nodos concretos: iluminar solo conexiones entre los nodos utilizados, o entre un nodo
  //    utilizado y su hub de proyecto activo (nunca las demás conexiones del proyecto).
  const singleNodeWithoutProject =
    projectNodes.size === 0 &&
    (specificNodes.size === 1 || (specificNodes.size === 0 && Boolean(targetKey)))

  for (const lk of links) {
    const s = cleanId(linkEndId(lk.source))
    const t = cleanId(linkEndId(lk.target))
    if (!s || !t) continue

    const sSpec = matchesSpecific(s)
    const tSpec = matchesSpecific(t)
    if (!sSpec && !tSpec) continue

    if (sSpec && tSpec) {
      matched.push(lk.id)
      continue
    }

    const other = sSpec ? t : s
    if (projectNodes.size > 0) {
      if (projectNodes.has(other)) matched.push(lk.id)
    } else if (singleNodeWithoutProject || other.startsWith('project:')) {
      matched.push(lk.id)
    }
  }

  // 4. Fallback de 2 saltos: si un nodo objetivo (ej. contrato) se conecta vía un módulo intermedio
  //    al hub de proyecto activo (project -> módulo -> contrato), iluminar ambos saltos.
  if (matched.length === 0 && projectNodes.size > 0 && (specificNodes.size > 0 || targetKey)) {
    const hop1 = []
    const midNodes = new Set()
    for (const lk of links) {
      const s = cleanId(linkEndId(lk.source))
      const t = cleanId(linkEndId(lk.target))
      if (!s || !t) continue
      const sSpec = matchesSpecific(s)
      const tSpec = matchesSpecific(t)
      if (sSpec && !t.startsWith('project:')) {
        hop1.push({ id: lk.id, mid: t })
        midNodes.add(t)
      } else if (tSpec && !s.startsWith('project:')) {
        hop1.push({ id: lk.id, mid: s })
        midNodes.add(s)
      }
    }
    if (midNodes.size > 0) {
      const reachedMids = new Set()
      for (const lk of links) {
        const s = cleanId(linkEndId(lk.source))
        const t = cleanId(linkEndId(lk.target))
        if (!s || !t) continue
        if (midNodes.has(s) && projectNodes.has(t)) {
          matched.push(lk.id)
          reachedMids.add(s)
        } else if (midNodes.has(t) && projectNodes.has(s)) {
          matched.push(lk.id)
          reachedMids.add(t)
        }
      }
      for (const h of hop1) {
        if (reachedMids.has(h.mid)) matched.push(h.id)
      }
    }
  }

  return matched
}

/**
 * Resuelve los IDs de nodos objetivo que deben emitir un pulso visual ante `graph.activity`.
 */
export function resolveActiveTrafficNodeIds(msg) {
  if (!msg || msg.event !== 'graph.activity') return []
  const payload = msg.payload && typeof msg.payload === 'object' ? msg.payload : {}
  if (!cleanId(payload.agent)) return []
  const ids = new Set()
  const add = (raw) => {
    const id = cleanId(raw)
    if (id) ids.add(id)
  }
  add(payload.node_id)
  if (Array.isArray(payload.node_ids)) payload.node_ids.forEach(add)
  const pid = cleanId(payload.project_id) || cleanId(payload.project)
  if (pid) ids.add(pid.startsWith('project:') ? pid : `project:${pid}`)
  const ckey = cleanId(payload.canonical_key)
  if (ckey) ids.add(ckey.startsWith('canonical:') ? ckey : `canonical:${ckey}`)
  return [...ids]
}
