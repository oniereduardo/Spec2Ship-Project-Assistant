import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { api, baseUrl } from '@/core/api'
import { useData, useLive, useToast } from '@/core/live'
import { useSettings } from '@/core/settings'
import { useT } from '@/core/i18n'
import Icon, { Spinner } from '@/shared/components/Icons'
import { Btn } from '@/shared/components/Form'
import { ProjectIcon } from '@/shared/components/Shared'
import {
  ECOSYSTEM_EDGES,
  EDGE_COLORS,
  NODE_KINDS,
  directionBadge,
  nodeKindLabel,
  nodeKindOf,
} from '@/features/memory-graph/utils/kinds'
import { resolveActiveTrafficLinkIds, resolveActiveTrafficNodeIds } from '@/features/memory-graph/utils/activeTraffic'

const LINK_PARTICLE_COLORS = {
  EXPOSES: '#2FB67C',
  CONSUMES: '#F59E0B',
  IMPLEMENTS: '#7C7CF0',
  GOVERNED_BY: '#F472B6',
  DEPENDS_ON: '#38BDF8',
  cross_project_link: '#38BDF8',
  depends_on: '#64748B',
  triggers: '#A78BFA',
  belongs_to: '#475569',
}

const DEFAULT_KINDS = {
  project: true,
  use_case: true,
  contract: true,
  event: true,
  package: true,
  business_rule: true,
  capability: true,
}

const RGB_CACHE = new Map()
function hexToRgb(hex) {
  const key = hex || '#38BDF8'
  const hit = RGB_CACHE.get(key)
  if (hit) return hit
  const h = key.replace('#', '')
  const n = parseInt(h.length === 3 ? h.split('').map((c) => c + c).join('') : h, 16)
  const val = `${(n >> 16) & 255}, ${(n >> 8) & 255}, ${n & 255}`
  RGB_CACHE.set(key, val)
  return val
}

const SEED_CACHE = new Map()
function hashSeed(id) {
  const hit = SEED_CACHE.get(id)
  if (hit !== undefined) return hit
  let v
  if (typeof id === 'number') {
    v = (id * 0.6180339887) % 1
  } else {
    let h = 0
    const s = String(id || '')
    for (let i = 0; i < s.length; i += 1) h = (h * 31 + s.charCodeAt(i)) | 0
    v = (Math.abs(h) * 0.6180339887) % 1
  }
  SEED_CACHE.set(id, v)
  return v
}

function linkEndId(end) {
  return typeof end === 'object' && end !== null ? end.id : end
}

const SPEC2SHIP_ISOTYPE_URI =
  'data:image/svg+xml;utf8,' +
  encodeURIComponent(
    '<svg xmlns="http://www.w3.org/2000/svg" width="64" height="64" viewBox="0 0 32 32">' +
      '<defs><linearGradient id="g" x1="4" y1="2" x2="28" y2="30" gradientUnits="userSpaceOnUse">' +
      '<stop offset="0" stop-color="#9393F8"/><stop offset="1" stop-color="#5656D3"/></linearGradient></defs>' +
      '<rect width="32" height="32" rx="16" fill="url(#g)"/>' +
      '<path d="M7.4 18.2L4.6 13.2M7.4 18.2L4.6 23.2M24.6 18.2L27.4 13.2M24.6 18.2L27.4 23.2M16 9.6V6.4" stroke="#fff" stroke-width="1.4" stroke-linecap="round" opacity=".85"/>' +
      '<circle cx="4.6" cy="13.2" r="1.5" fill="#fff"/><circle cx="4.6" cy="23.2" r="1.5" fill="#fff"/>' +
      '<circle cx="27.4" cy="13.2" r="1.5" fill="#fff"/><circle cx="27.4" cy="23.2" r="1.5" fill="#fff"/>' +
      '<circle cx="16" cy="5.6" r="1.8" fill="#fff"/>' +
      '<rect x="8.6" y="10" width="14.8" height="16" rx="4.4" fill="#fff"/>' +
      '<rect x="12" y="15.2" width="2.5" height="4.2" rx="1.25" fill="url(#g)"/>' +
      '<rect x="17.5" y="15.2" width="2.5" height="4.2" rx="1.25" fill="url(#g)"/>' +
      '<circle cx="7.4" cy="18.2" r="1.9" fill="#fff"/><circle cx="24.6" cy="18.2" r="1.9" fill="#fff"/>' +
      '</svg>',
  )

function drawCoverImageInCircle(ctx, img, cx, cy, radius) {
  const iw = img.naturalWidth || img.width || 1
  const ih = img.naturalHeight || img.height || 1
  const diameter = radius * 2
  const scale = Math.max(diameter / iw, diameter / ih)
  const dw = iw * scale
  const dh = ih * scale
  ctx.save()
  ctx.beginPath()
  ctx.arc(cx, cy, radius, 0, Math.PI * 2)
  ctx.clip()
  ctx.drawImage(img, cx - dw / 2, cy - dh / 2, dw, dh)
  ctx.restore()
}

function quadPt(p0, cp, p1, t) {
  const u = 1 - t
  return {
    x: u * u * p0.x + 2 * u * t * cp.x + t * t * p1.x,
    y: u * u * p0.y + 2 * u * t * cp.y + t * t * p1.y,
  }
}

function drawRoundedRect(ctx, x, y, w, h, r) {
  ctx.beginPath()
  ctx.moveTo(x + r, y)
  ctx.lineTo(x + w - r, y)
  ctx.quadraticCurveTo(x + w, y, x + w, y + r)
  ctx.lineTo(x + w, y + h - r)
  ctx.quadraticCurveTo(x + w, y + h, x + w - r, y + h)
  ctx.lineTo(x + r, y + h)
  ctx.quadraticCurveTo(x, y + h, x, y + h - r)
  ctx.lineTo(x, y + r)
  ctx.quadraticCurveTo(x, y, x + r, y)
  ctx.closePath()
}

export function EnterpriseMemoryGraph({
  project,
  projects,
  initialSelected,
  onSwitchMode,
  onOpenContext,
  recalculatingContext = false,
  onEditNode,
  onConnectNode,
}) {
  const { en, L } = useT()
  const toast = useToast()
  const { subscribe } = useLive()
  const { settings } = useSettings()

  const hiddenSet = useMemo(
    () => new Set(settings?.hidden_projects ?? []),
    [settings?.hidden_projects],
  )

  const topoPath = project && project !== 'all'
    ? `/api/memory-graph/topology?project_id=${encodeURIComponent(project)}`
    : '/api/memory-graph/topology'
  const { data: topo, reload } = useData(topoPath, ['graph.synced', 'graph.updated', 'graph.node', 'graph.edge', 'settings'])

  const [ForceGraph2D, setForceGraph2D] = useState(null)
  const d3Ref = useRef(null)
  const fgRef = useRef(null)
  const boxRef = useRef(null)
  const [dims, setDims] = useState({ w: 1200, h: 760 })

  const [kindF, setKindF] = useState(DEFAULT_KINDS)
  const [showAllContracts, setShowAllContracts] = useState(false)
  const [search, setSearch] = useState('')
  const [selectedId, setSelectedId] = useState(initialSelected || null)
  const [rightOpen, setRightOpen] = useState(false)
  const [dockOpen, setDockOpen] = useState(() => {
    try { const s = localStorage.getItem('memory-graph-dock-open'); return s === null ? true : JSON.parse(s) } catch { return true }
  })
  useEffect(() => { try { localStorage.setItem('memory-graph-dock-open', JSON.stringify(dockOpen)) } catch { /* */ } }, [dockOpen])
  const [topOpen, setTopOpen] = useState(() => {
    try { const s = localStorage.getItem('memory-graph-top-open'); return s === null ? true : JSON.parse(s) } catch { return true }
  })
  useEffect(() => { try { localStorage.setItem('memory-graph-top-open', JSON.stringify(topOpen)) } catch { /* */ } }, [topOpen])
  const [syncing, setSyncing] = useState(false)
  const [ingesting, setIngesting] = useState(false)

  // Refs de alto rendimiento: cero re-renders de React en hover/drag/tráfico en vivo.
  const hoverIdRef = useRef(null)
  const draggingIdRef = useRef(null)
  const selectedIdRef = useRef(selectedId)
  selectedIdRef.current = selectedId
  const rightOpenRef = useRef(rightOpen)
  rightOpenRef.current = rightOpen
  const activeTrafficRef = useRef(new Map())
  const activeNodesRef = useRef(new Map())
  const didAutoFitRef = useRef(false)
  const lastBgClickRef = useRef(0)
  const focusCacheRef = useRef({ key: null, sets: null })
  const iconImagesRef = useRef(new Map())

  const projectById = useMemo(
    () => Object.fromEntries((projects ?? []).map((p) => [p.id, p])),
    [projects],
  )

  // Precarga en caché las imágenes/isotipos de los proyectos para dibujarlas dentro de cada nodo principal.
  useEffect(() => {
    if (typeof window === 'undefined' || typeof Image === 'undefined') return
    const cache = iconImagesRef.current
    ;(projects ?? []).forEach((p) => {
      const ver = p.icon_version ? `?v=${encodeURIComponent(p.icon_version)}` : ''
      const src = p.has_icon
        ? `${baseUrl()}/api/projects/${encodeURIComponent(p.id)}/icon${ver}`
        : p.id === 'spec2ship'
          ? SPEC2SHIP_ISOTYPE_URI
          : null
      if (!src) {
        cache.delete(p.id)
        return
      }
      const prev = cache.get(p.id)
      if (prev && prev.src === src) return
      const img = new Image()
      img.crossOrigin = 'anonymous'
      const entry = { src, img, ready: false, failed: false }
      img.onload = () => { entry.ready = true }
      img.onerror = () => { entry.failed = true }
      img.src = src
      cache.set(p.id, entry)
    })
  }, [projects])

  // Carga perezosa client-only de react-force-graph-2d + d3-force (segura para SSR y bundle < 500 KB).
  useEffect(() => {
    if (typeof window === 'undefined') return undefined
    let alive = true
    Promise.all([import('react-force-graph-2d'), import('d3-force')]).then(([fgMod, d3Mod]) => {
      if (!alive) return
      d3Ref.current = d3Mod
      setForceGraph2D(() => fgMod.default || fgMod)
    }).catch(() => { /* */ })
    return () => { alive = false }
  }, [])

  // ResizeObserver para ajustar el Canvas al contenedor.
  useEffect(() => {
    const el = boxRef.current
    if (!el || typeof ResizeObserver === 'undefined') return undefined
    const measure = () => setDims({ w: Math.max(320, el.clientWidth), h: Math.max(320, el.clientHeight) })
    measure()
    const ro = new ResizeObserver(measure)
    ro.observe(el)
    return () => ro.disconnect()
  }, [])

  useEffect(() => {
    if (initialSelected) {
      setSelectedId(initialSelected)
      setRightOpen(true)
    }
  }, [initialSelected])

  // Escucha únicamente `graph.activity` para iluminar las conexiones concretas usadas
  // por un agente en tiempo real (nunca todas las aristas del proyecto ni eventos bulk).
  useEffect(() => {
    const unsub = subscribe((msg) => {
      const hitIds = resolveActiveTrafficLinkIds(msg, topo?.links ?? [])
      const hitNodes = resolveActiveTrafficNodeIds(msg)
      if (!hitIds.length && !hitNodes.length) return
      const start = performance.now()
      const end = start + 3600
      const map = activeTrafficRef.current
      for (const [id, b] of map.entries()) {
        if (b.end <= start) map.delete(id)
      }
      hitIds.forEach((id) => map.set(id, { start, end }))
      const nmap = activeNodesRef.current
      for (const [id, b] of nmap.entries()) {
        if (b.end <= start) nmap.delete(id)
      }
      hitNodes.forEach((id) => nmap.set(id, { start, end }))
    })
    return unsub
  }, [subscribe, topo?.links])

  // Filtrado de proyectos deshabilitados (hidden_projects), tipos de nodo y contratos internos,
  // con cálculo de zonas de clúster disjuntas para garantizar cero colisiones entre proyectos.
  const { graphData, clusterAnchors } = useMemo(() => {
    const rawNodes = topo?.nodes ?? []
    const rawLinks = topo?.links ?? []

    const filtered = rawNodes.filter((n) => {
      if (n.type === 'project' && hiddenSet.has(n.project_id)) return false
      if (n.project_id && hiddenSet.has(n.project_id) && !n.shared) return false
      const kind = nodeKindOf(n)
      if (kindF[kind] === false) return false
      if (kind === 'contract' && !showAllContracts && !n.shared) return false
      return true
    })

    // 1. Calcular tamaño natural de cada clúster según sus nodos visibles
    const projIds = []
    const childCount = {}
    filtered.forEach((n) => {
      if (nodeKindOf(n) === 'project') {
        projIds.push(n.project_id)
      } else if (n.project_id && !n.shared) {
        childCount[n.project_id] = (childCount[n.project_id] || 0) + 1
      }
    })
    projIds.sort()

    const CLUSTER_GAP = 120
    const anchors = new Map()
    const radii = Object.fromEntries(
      projIds.map((pid) => [pid, Math.max(105, 62 + Math.sqrt(childCount[pid] || 0) * 16)]),
    )

    const globalAssets = filtered.filter((n) => n.global_asset)
    const govRadius = globalAssets.length ? Math.max(70, Math.min(130, 42 + globalAssets.length * 4.5)) : 0

    if (projIds.length === 1) {
      const pid = projIds[0]
      anchors.set(pid, { x: govRadius ? govRadius + radii[pid] + 100 : 0, y: 0, r: radii[pid] })
    } else if (projIds.length === 2) {
      const sep = Math.max(radii[projIds[0]] + radii[projIds[1]] + CLUSTER_GAP, (govRadius + 110) * 2)
      anchors.set(projIds[0], { x: -sep / 2, y: 0, r: radii[projIds[0]] })
      anchors.set(projIds[1], { x: sep / 2, y: 0, r: radii[projIds[1]] })
    } else if (projIds.length > 2) {
      const arcs = projIds.map((pid) => radii[pid] * 2 + CLUSTER_GAP)
      const totalArc = arcs.reduce((a, b) => a + b, 0)
      const minOrbitForGov = govRadius ? govRadius + Math.max(...Object.values(radii)) + 120 : 260
      const orbitR = Math.max(260, minOrbitForGov, totalArc / (2 * Math.PI))
      let angle = -Math.PI / 2
      projIds.forEach((pid, idx) => {
        const span = (arcs[idx] / totalArc) * Math.PI * 2
        const a = angle + span / 2
        anchors.set(pid, { x: Math.cos(a) * orbitR, y: Math.sin(a) * orbitR, r: radii[pid] })
        angle += span
      })
      // Refinamiento iterativo por pares para garantizar separación estricta entre cualquier par (i, j)
      for (let iter = 0; iter < 24; iter += 1) {
        for (let i = 0; i < projIds.length; i += 1) {
          for (let j = i + 1; j < projIds.length; j += 1) {
            const a = anchors.get(projIds[i])
            const b = anchors.get(projIds[j])
            const dx = b.x - a.x
            const dy = b.y - a.y
            const dist = Math.hypot(dx, dy) || 0.01
            const minDist = a.r + b.r + CLUSTER_GAP
            if (dist < minDist) {
              const push = (minDist - dist) / 2
              const ux = dx / dist
              const uy = dy / dist
              a.x -= ux * push
              a.y -= uy * push
              b.x += ux * push
              b.y += uy * push
            }
          }
        }
      }
    }

    // 2. Pre-posicionar nodos en anillos concéntricos escalonados (sin solapar radios internos/externos)
    const byProjInner = {}
    const byProjOuter = {}
    filtered.forEach((n) => {
      const kind = nodeKindOf(n)
      if (kind === 'project' || n.shared) return
      const pid = n.project_id
      if (kind === 'contract' || kind === 'event') {
        ;(byProjOuter[pid] = byProjOuter[pid] || []).push(n.id)
      } else {
        ;(byProjInner[pid] = byProjInner[pid] || []).push(n.id)
      }
    })
    const ringPos = new Map()
    projIds.forEach((pid) => {
      const anc = anchors.get(pid) || { x: 0, y: 0, r: 120 }
      const inner = (byProjInner[pid] || []).sort()
      const outer = (byProjOuter[pid] || []).sort()
      const rInner = Math.max(46, Math.min(anc.r * 0.52, 42 + inner.length * 4.5))
      inner.forEach((nid, i) => {
        const theta = -Math.PI / 2 + (i * Math.PI * 2) / Math.max(1, inner.length)
        ringPos.set(nid, { x: anc.x + Math.cos(theta) * rInner, y: anc.y + Math.sin(theta) * rInner })
      })
      const stagger = inner.length ? Math.PI / inner.length : 0.35
      if (outer.length <= 42) {
        const rOut = Math.max(rInner + 34, anc.r - 18)
        outer.forEach((nid, i) => {
          const theta = -Math.PI / 2 + stagger + (i * Math.PI * 2) / Math.max(1, outer.length)
          ringPos.set(nid, { x: anc.x + Math.cos(theta) * rOut, y: anc.y + Math.sin(theta) * rOut })
        })
      } else {
        // Dos anillos exteriores escalonados para proyectos con muchos endpoints
        const half = Math.ceil(outer.length / 2)
        const rMid = Math.max(rInner + 32, anc.r * 0.72)
        const rOut = Math.max(rMid + 32, anc.r - 14)
        outer.forEach((nid, i) => {
          const isSecond = i >= half
          const idx = isSecond ? i - half : i
          const cnt = isSecond ? outer.length - half : half
          const rr = isSecond ? rOut : rMid
          const extra = isSecond ? Math.PI / Math.max(1, cnt) : 0
          const theta = -Math.PI / 2 + stagger + extra + (idx * Math.PI * 2) / Math.max(1, cnt)
          ringPos.set(nid, { x: anc.x + Math.cos(theta) * rr, y: anc.y + Math.sin(theta) * rr })
        })
      }
    })

    const govPos = new Map()
    globalAssets.forEach((n, idx) => {
      const isRule = nodeKindOf(n) === 'business_rule'
      const rr = isRule ? Math.max(36, govRadius * 0.56) : Math.max(66, govRadius * 0.92)
      const theta = -Math.PI / 2 + (idx * Math.PI * 2) / Math.max(1, globalAssets.length)
      govPos.set(n.id, { x: Math.cos(theta) * rr, y: Math.sin(theta) * rr })
    })

    const visibleNodes = filtered.map((n) => {
      const kind = nodeKindOf(n)
      const copy = { ...n }
      if (kind === 'project') {
        const anc = anchors.get(n.project_id) || { x: 0, y: 0, r: 120 }
        copy.x = anc.x
        copy.y = anc.y
        copy._anchor = anc
      } else if (n.global_asset) {
        const gp = govPos.get(n.id) || { x: 0, y: 0 }
        copy.x = gp.x
        copy.y = gp.y
        copy._anchor = { x: gp.x, y: gp.y, r: Math.max(40, govRadius) }
      } else if (n.shared && Array.isArray(n.connected_projects) && n.connected_projects.length >= 2) {
        const valid = n.connected_projects.map((pid) => anchors.get(pid)).filter(Boolean)
        const mx = valid.length ? valid.reduce((s, a) => s + a.x, 0) / valid.length : 0
        const my = valid.length ? valid.reduce((s, a) => s + a.y, 0) / valid.length : 0
        const s = hashSeed(n.id) * Math.PI * 2
        copy.x = mx + Math.cos(s) * 34
        copy.y = my + Math.sin(s) * 34
        copy._anchor = { x: mx, y: my, r: 64 }
      } else {
        const anc = anchors.get(n.project_id) || { x: 0, y: 0, r: 120 }
        const rp = ringPos.get(n.id)
        copy.x = rp ? rp.x : anc.x + 50
        copy.y = rp ? rp.y : anc.y
        copy._anchor = anc
      }
      return copy
    })

    const nodeLookup = new Map(visibleNodes.map((n) => [n.id, n]))
    const idSet = new Set(visibleNodes.map((n) => n.id))
    const rawVisibleLinks = rawLinks
      .filter((lk) => idSet.has(linkEndId(lk.source)) && idSet.has(linkEndId(lk.target)))
      .map((lk) => ({ ...lk, source: linkEndId(lk.source), target: linkEndId(lk.target) }))

    // 3. Separación curva por pares paralelos (EXPOSES + CONSUMES), arcos internos y puentes cross-project
    const pairBuckets = new Map()
    rawVisibleLinks.forEach((lk) => {
      const key = lk.source < lk.target ? `${lk.source}|${lk.target}` : `${lk.target}|${lk.source}`
      if (!pairBuckets.has(key)) pairBuckets.set(key, [])
      pairBuckets.get(key).push(lk)
    })

    const visibleLinks = rawVisibleLinks.map((lk) => {
      const key = lk.source < lk.target ? `${lk.source}|${lk.target}` : `${lk.target}|${lk.source}`
      const group = pairBuckets.get(key) || [lk]
      const idx = group.indexOf(lk)
      const count = group.length
      const dirSign = lk.source < lk.target ? 1 : -1
      const sNode = nodeLookup.get(lk.source)
      const tNode = nodeLookup.get(lk.target)
      const sameProj = sNode?.project_id && sNode.project_id === tNode?.project_id
      const isSpoke = lk.source.startsWith('project:') || lk.target.startsWith('project:')

      let curveOffset = 0
      let curveOutward = false
      if (count > 1) {
        // Aristas paralelas entre el mismo par de nodos: separar simétricamente a izquierda/derecha
        const step = isSpoke ? 18 : 26
        curveOffset = (idx - (count - 1) / 2) * step * dirSign
      } else if (!sameProj || lk.type === 'cross_project_link' || sNode?.shared || tNode?.shared) {
        // Puentes entre proyectos distintos: arco suave para no cruzar en línea recta sobre nodos
        curveOffset = (hashSeed(lk.id) > 0.5 ? 1 : -1) * 28
      } else if (!isSpoke) {
        // Dependencias internas módulo↔módulo: curvar hacia afuera del hub del proyecto
        curveOutward = true
        curveOffset = 22
      }
      return { ...lk, _curveOffset: curveOffset, _curveOutward: curveOutward }
    })

    didAutoFitRef.current = false
    focusCacheRef.current = { key: null, sets: null }
    return { graphData: { nodes: visibleNodes, links: visibleLinks }, clusterAnchors: anchors }
  }, [topo, hiddenSet, kindF, showAllContracts])

  const nodeById = useMemo(
    () => Object.fromEntries(graphData.nodes.map((n) => [n.id, n])),
    [graphData.nodes],
  )

  const adjacency = useMemo(() => {
    const map = new Map()
    graphData.links.forEach((lk) => {
      const s = linkEndId(lk.source)
      const t = linkEndId(lk.target)
      if (!map.has(s)) map.set(s, [])
      if (!map.has(t)) map.set(t, [])
      map.get(s).push({ neighbor: t, link: lk, dir: 'out' })
      map.get(t).push({ neighbor: s, link: lk, dir: 'in' })
    })
    return map
  }, [graphData.links])

  const getFocusSets = useCallback((fid) => {
    if (!fid || !nodeById[fid]) return null
    if (focusCacheRef.current.key === fid) return focusCacheRef.current.sets
    const d1 = new Set([fid])
    const d2 = new Set()
    const links1 = new Set()
    const links2 = new Set()
    ;(adjacency.get(fid) || []).forEach(({ neighbor, link }) => {
      d1.add(neighbor)
      links1.add(link.id)
    })
    d1.forEach((nid) => {
      if (nid === fid) return
      ;(adjacency.get(nid) || []).forEach(({ neighbor, link }) => {
        if (!d1.has(neighbor)) d2.add(neighbor)
        if (!links1.has(link.id)) links2.add(link.id)
      })
    })
    const sets = { d1, d2, links1, links2 }
    focusCacheRef.current = { key: fid, sets }
    return sets
  }, [nodeById, adjacency])

  // Configura fuerzas d3-force con anclas por proyecto y barreras duras entre clústeres (cero colisiones).
  useEffect(() => {
    const fg = fgRef.current
    const d3 = d3Ref.current
    if (!fg || !d3) return
    try {
      // Desactivar forceCenter global para evitar que colapse todos los proyectos hacia (0, 0).
      fg.d3Force('center', null)
      fg.d3Force(
        'charge',
        d3.forceManyBody().strength((n) => (n.node_kind === 'project' ? -240 : -52)).distanceMax(220),
      )
      const linkForce = fg.d3Force('link')
      if (linkForce) {
        linkForce.distance((lk) => {
          const s = typeof lk.source === 'object' ? lk.source : nodeById[lk.source]
          const t = typeof lk.target === 'object' ? lk.target : nodeById[lk.target]
          const cross = s?.project_id && t?.project_id && s.project_id !== t.project_id
          if (cross || lk.type === 'cross_project_link' || lk.type === 'GOVERNED_BY' || s?.shared || t?.shared || s?.global_asset || t?.global_asset) return 220
          const r = s?._anchor?.r || t?._anchor?.r || 120
          return Math.min(r * 0.72, lk.type === 'belongs_to' ? 68 : 96)
        })
        linkForce.strength((lk) => {
          const s = typeof lk.source === 'object' ? lk.source : nodeById[lk.source]
          const t = typeof lk.target === 'object' ? lk.target : nodeById[lk.target]
          const cross = s?.project_id && t?.project_id && s.project_id !== t.project_id
          if (cross || lk.type === 'cross_project_link' || lk.type === 'GOVERNED_BY' || s?.shared || t?.shared || s?.global_asset || t?.global_asset) return 0.025
          return 0.35
        })
      }
      fg.d3Force('collide', d3.forceCollide((n) => (n.node_kind === 'project' ? 38 : 12)).iterations(2))
      fg.d3Force(
        'clusterX',
        d3.forceX((n) => n._anchor?.x ?? 0).strength((n) => (n.node_kind === 'project' ? 0.92 : n.global_asset ? 0.72 : n.shared ? 0.22 : 0.16)),
      )
      fg.d3Force(
        'clusterY',
        d3.forceY((n) => n._anchor?.y ?? 0).strength((n) => (n.node_kind === 'project' ? 0.92 : n.global_asset ? 0.72 : n.shared ? 0.22 : 0.16)),
      )

      // Barrera dura entre clústeres: ningún nodo de un proyecto puede invadir el radio de otro proyecto.
      const anchorList = [...clusterAnchors.entries()]
      let simNodes = []
      const clusterBoundary = (alpha) => {
        const liveProj = new Map()
        for (const n of simNodes) {
          if (n.node_kind === 'project') {
            const anc = clusterAnchors.get(n.project_id)
            liveProj.set(n.project_id, { node: n, r: anc?.r || 120 })
          }
        }
        // 1. Mantener separación mínima estricta entre hubs de proyectos
        const hubs = [...liveProj.values()]
        for (let i = 0; i < hubs.length; i += 1) {
          for (let j = i + 1; j < hubs.length; j += 1) {
            const a = hubs[i]
            const b = hubs[j]
            const dx = (b.node.x || 0) - (a.node.x || 0)
            const dy = (b.node.y || 0) - (a.node.y || 0)
            const dist = Math.hypot(dx, dy) || 0.01
            const minDist = a.r + b.r + 100
            if (dist < minDist) {
              const push = ((minDist - dist) / 2) * Math.min(1, alpha * 2.5 + 0.35)
              const ux = dx / dist
              const uy = dy / dist
              if (draggingIdRef.current !== a.node.id) { a.node.x -= ux * push; a.node.y -= uy * push }
              if (draggingIdRef.current !== b.node.id) { b.node.x += ux * push; b.node.y += uy * push }
            }
          }
        }
        // 2. Contener cada nodo en su clúster y expulsarlo de zonas de otros proyectos
        for (const n of simNodes) {
          if (n.node_kind === 'project' || n.shared || n.global_asset || draggingIdRef.current === n.id) continue
          const own = liveProj.get(n.project_id)
          if (own) {
            const dx = (n.x || 0) - (own.node.x || 0)
            const dy = (n.y || 0) - (own.node.y || 0)
            const dist = Math.hypot(dx, dy) || 0.01
            const maxR = own.r - 12
            if (dist > maxR) {
              const pull = (dist - maxR) * Math.min(1, alpha * 1.8 + 0.25)
              n.x -= (dx / dist) * pull
              n.y -= (dy / dist) * pull
            }
          }
          for (const [pid, anc] of anchorList) {
            if (pid === n.project_id) continue
            const other = liveProj.get(pid)
            const ox = other ? other.node.x : anc.x
            const oy = other ? other.node.y : anc.y
            const dx = (n.x || 0) - ox
            const dy = (n.y || 0) - oy
            const dist = Math.hypot(dx, dy) || 0.01
            const forbid = (other ? other.r : anc.r) + 42
            if (dist < forbid) {
              const push = (forbid - dist) * Math.min(1, alpha * 2 + 0.4)
              n.x += (dx / dist) * push
              n.y += (dy / dist) * push
            }
          }
        }
      }
      clusterBoundary.initialize = (nodes) => { simNodes = nodes }
      fg.d3Force('clusterBoundary', clusterBoundary)
      fg.d3ReheatSimulation()
    } catch { /* */ }
  }, [ForceGraph2D, graphData, clusterAnchors, nodeById])

  const resetCamera = useCallback(() => {
    setSelectedId(null)
    hoverIdRef.current = null
    if (fgRef.current) fgRef.current.zoomToFit(650, 72)
  }, [])

  const zoomStep = useCallback((factor) => {
    const fg = fgRef.current
    if (!fg) return
    const cur = typeof fg.zoom === 'function' ? fg.zoom() : 1
    const next = Math.max(0.25, Math.min(7, cur * factor))
    fg.zoom(next, 280)
  }, [])

  const flyToNode = useCallback((node, openPanel = true) => {
    if (!node) return
    const liveNode = nodeById[node.id] || node
    setSelectedId(liveNode.id)
    if (openPanel) setRightOpen(true)
    const fg = fgRef.current
    if (!fg || typeof liveNode.x !== 'number' || typeof liveNode.y !== 'number') return
    const targetZoom = liveNode.node_kind === 'project' ? 2.5 : 3.8
    const willBeOpen = openPanel || rightOpenRef.current
    const offsetX = willBeOpen ? 155 / targetZoom : 0
    fg.centerAt(liveNode.x + offsetX, liveNode.y, 750)
    fg.zoom(targetZoom, 750)
  }, [nodeById])

  // Atajo Esc para volver a la vista panorámica.
  useEffect(() => {
    if (typeof window === 'undefined') return undefined
    const onKey = (e) => {
      if (e.key === 'Escape' && !document.querySelector('[role=dialog][aria-modal=true], [role=alertdialog]')) {
        if (selectedIdRef.current) resetCamera()
      }
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [resetCamera])

  // Desplazamiento armónico suave a 60 FPS (cero jitter físico, flotación orgánica real).
  const floatPos = useCallback((node, now) => {
    const x = node?.x ?? 0
    const y = node?.y ?? 0
    if (
      !node ||
      draggingIdRef.current === node.id ||
      hoverIdRef.current === node.id ||
      selectedIdRef.current === node.id
    ) {
      return { x, y }
    }
    const seed = hashSeed(node.id)
    const isProj = node.node_kind === 'project'
    const amp = isProj ? 2.2 : 3.8
    return {
      x: x + Math.sin(now * 0.00075 + seed * 6.28318) * amp,
      y: y + Math.cos(now * 0.00062 + seed * 9.42477) * amp,
    }
  }, [])

  const nodeColorOf = useCallback((node) => {
    const kind = nodeKindOf(node)
    if (kind === 'project') return node.project_color || '#7C7CF0'
    if (kind === 'use_case') return node.project_color || '#2FB67C'
    if (kind === 'contract') {
      if (node.direction === 'exposes') return '#2FB67C'
      if (node.direction === 'consumes') return '#F59E0B'
      return '#38BDF8'
    }
    return (NODE_KINDS[kind] || NODE_KINDS.use_case).color
  }, [])

  // Renderizado Canvas HTML5 60 FPS: halo neón multicapa SIN ctx.shadowBlur (20x más rápido en Retina).
  const drawNode = useCallback((node, ctx, globalScale) => {
    if (typeof node.x !== 'number' || typeof node.y !== 'number') return
    const now = performance.now()
    const { x, y } = floatPos(node, now)
    const kind = nodeKindOf(node)
    const isProj = kind === 'project'
    const selId = selectedIdRef.current
    const hovId = hoverIdRef.current
    const isSel = selId === node.id
    const isHov = hovId === node.id
    const focusSets = getFocusSets(hovId || selId)
    const inD1 = focusSets ? focusSets.d1.has(node.id) : true
    const inD2 = focusSets ? focusSets.d2.has(node.id) : false
    const alpha = !focusSets ? 1 : inD1 ? 1 : inD2 ? 0.55 : 0.13

    const color = nodeColorOf(node)
    const rgb = hexToRgb(color)
    const baseR = isProj ? 17 : node.shared ? 6.8 : kind === 'contract' ? 4.4 : 5.2
    const r = isSel || isHov ? baseR * 1.15 : baseR

    ctx.save()
    ctx.globalAlpha = alpha

    // Halo neón multicapa (suave y 60fps constantes sin shadowBlur)
    ctx.beginPath()
    ctx.arc(x, y, r * (isSel || isHov ? 2.8 : isProj ? 2.3 : 1.9), 0, Math.PI * 2)
    ctx.fillStyle = `rgba(${rgb}, ${isSel || isHov ? 0.16 : 0.09})`
    ctx.fill()

    ctx.beginPath()
    ctx.arc(x, y, r * (isSel || isHov ? 1.8 : 1.45), 0, Math.PI * 2)
    ctx.fillStyle = `rgba(${rgb}, ${isSel || isHov ? 0.28 : 0.18})`
    ctx.fill()

    if (isProj) {
      ctx.beginPath()
      ctx.arc(x, y, r + 4.5, 0, Math.PI * 2)
      ctx.strokeStyle = `rgba(${rgb}, 0.45)`
      ctx.lineWidth = 1.2 / Math.max(0.6, globalScale * 0.65)
      ctx.stroke()
    }

    if (isSel) {
      const pulse = (now % 1800) / 1800
      ctx.beginPath()
      ctx.arc(x, y, r + 3 + pulse * 15, 0, Math.PI * 2)
      ctx.strokeStyle = `rgba(${rgb}, ${(1 - pulse) * 0.8})`
      ctx.lineWidth = 1.4 / Math.max(0.7, globalScale * 0.55)
      ctx.stroke()
    }

    const nodeBurst = activeNodesRef.current.get(node.id)
    if (nodeBurst && nodeBurst.end > now) {
      const nFade = Math.min(1, (nodeBurst.end - now) / 900)
      const nPulse = ((now - nodeBurst.start) % 1200) / 1200
      ctx.beginPath()
      ctx.arc(x, y, r + 2 + nPulse * 14, 0, Math.PI * 2)
      ctx.strokeStyle = `rgba(56, 189, 248, ${(1 - nPulse) * 0.9 * nFade})`
      ctx.lineWidth = 1.6 / Math.max(0.7, globalScale * 0.55)
      ctx.stroke()
    } else if (nodeBurst) {
      activeNodesRef.current.delete(node.id)
    }

    // Núcleo (para proyectos: imagen/isotipo recortado en círculo con aro luminoso)
    ctx.beginPath()
    ctx.arc(x, y, r, 0, Math.PI * 2)
    ctx.fillStyle = '#0c1019'
    ctx.fill()

    if (isProj) {
      const iconEntry = iconImagesRef.current.get(node.project_id)
      if (iconEntry?.ready && !iconEntry.failed) {
        drawCoverImageInCircle(ctx, iconEntry.img, x, y, Math.max(2, r - 1.2))
      } else {
        // Fallback elegante: fondo translúcido del color del proyecto + iniciales
        ctx.beginPath()
        ctx.arc(x, y, Math.max(2, r - 1.2), 0, Math.PI * 2)
        ctx.fillStyle = `rgba(${rgb}, 0.28)`
        ctx.fill()
        const initials = (node.label || node.project_id || '?')
          .replace(/[^a-zA-Z0-9\s]/g, ' ')
          .trim()
          .split(/\s+/)
          .map((w) => w[0])
          .join('')
          .slice(0, 2)
          .toUpperCase()
        ctx.font = `700 ${Math.round(r * 0.72)}px ui-sans-serif, system-ui, sans-serif`
        ctx.fillStyle = '#FFFFFF'
        ctx.textAlign = 'center'
        ctx.textBaseline = 'middle'
        ctx.fillText(initials, x, y + 0.5)
      }
      ctx.beginPath()
      ctx.arc(x, y, r, 0, Math.PI * 2)
      ctx.lineWidth = isSel ? 2.6 : 2.1
      ctx.strokeStyle = isSel ? '#FFFFFF' : color
      ctx.stroke()
    } else {
      ctx.lineWidth = 1.9
      ctx.strokeStyle = isSel ? '#FFFFFF' : color
      ctx.stroke()
    }

    if (node.breaking_count > 0) {
      ctx.beginPath()
      ctx.arc(x + r, y - r, 3, 0, Math.PI * 2)
      ctx.fillStyle = '#F05252'
      ctx.fill()
    }

    // Etiqueta pill oscura: escala inversamente al zoom para reducirse al acercar y evitar solapamientos.
    const showLabel = isProj || isSel || isHov || node.shared || (focusSets && inD1 && globalScale >= 0.85) || globalScale >= 1.75
    if (showLabel) {
      const effScale = Math.max(0.75, globalScale)
      const screenPx = isProj
        ? Math.max(9, Math.min(12, 11.8 / Math.pow(Math.max(1, globalScale), 0.18)))
        : Math.max(7.8, Math.min(10.5, 10.4 / Math.pow(Math.max(1, globalScale), 0.24)))
      const fontSize = screenPx / effScale
      const padX = 5.5 / effScale
      const padY = 2.4 / effScale
      const gap = 4.5 / effScale

      ctx.font = `${isProj || isSel ? '600 ' : '500 '}${fontSize}px ui-monospace, SFMono-Regular, Menlo, monospace`
      const maxChars = isProj || isSel || isHov ? 30 : 22
      const text = node.label.length > maxChars ? `${node.label.slice(0, maxChars - 2)}…` : node.label
      const tw = ctx.measureText(text).width
      const pw = tw + padX * 2
      const ph = fontSize + padY * 2
      const px = x - pw / 2
      const py = y + r + gap

      drawRoundedRect(ctx, px, py, pw, ph, ph / 2)
      ctx.fillStyle = isSel || isHov ? 'rgba(13, 18, 30, 0.96)' : 'rgba(9, 11, 16, 0.84)'
      ctx.fill()
      ctx.lineWidth = (isSel || isHov ? 1.15 : 0.75) / effScale
      ctx.strokeStyle = isSel || isHov ? color : 'rgba(148, 163, 184, 0.24)'
      ctx.stroke()

      ctx.fillStyle = isSel || isHov ? '#F8FAFC' : '#E2E8F0'
      ctx.textAlign = 'center'
      ctx.textBaseline = 'middle'
      ctx.fillText(text, x, py + ph / 2)
    }

    ctx.restore()
  }, [floatPos, getFocusSets, nodeColorOf])

  // Renderizado Canvas HTML5 de conexiones con haces de luz viajando a lo largo de la fibra.
  const drawLink = useCallback((link, ctx, globalScale) => {
    const src = link.source
    const tgt = link.target
    if (!src || !tgt || typeof src.x !== 'number' || typeof tgt.x !== 'number') return
    const now = performance.now()
    const p1 = floatPos(src, now)
    const p2 = floatPos(tgt, now)
    const dx = p2.x - p1.x
    const dy = p2.y - p1.y
    const dist = Math.hypot(dx, dy)
    if (dist < 1) return

    const burst = activeTrafficRef.current.get(link.id)
    const isBurst = Boolean(burst && burst.end > now)
    if (burst && !isBurst) activeTrafficRef.current.delete(link.id)
    const burstFade = isBurst ? Math.min(1, (burst.end - now) / 850) : 0

    const focusSets = getFocusSets(hoverIdRef.current || selectedIdRef.current)
    const isD1 = !focusSets || focusSets.links1.has(link.id)
    const isD2 = focusSets ? focusSets.links2.has(link.id) : false
    const isEco = ECOSYSTEM_EDGES.has(link.type)
    const baseHex = isBurst ? '#38BDF8' : (LINK_PARTICLE_COLORS[link.type] || '#64748B')
    const rgb = hexToRgb(baseHex)

    const baseAlpha = isBurst
      ? 0.22 + 0.36 * burstFade
      : !focusSets
        ? (isEco ? 0.26 : 0.14)
        : isD1
          ? 0.48
          : isD2
            ? 0.18
            : 0.04

    const scaleDamp = Math.pow(Math.max(0.5, globalScale), 0.35)
    const baseWidth = (isBurst ? 1.15 + 0.65 * burstFade : isD1 && focusSets ? 1.3 : isEco ? 1.0 : 0.65) / scaleDamp

    // Punto de control Bézier cuadrático para separar conexiones paralelas, arcos internos y puentes cross-project.
    const mx = (p1.x + p2.x) / 2
    const my = (p1.y + p2.y) / 2
    const nx = -dy / dist
    const ny = dx / dist
    let bend = link._curveOffset || 0
    if (link._curveOutward && src._anchor) {
      // Orienta la curva hacia afuera del centro del clúster para no cruzar sobre el hub del proyecto
      const ox = mx - src._anchor.x
      const oy = my - src._anchor.y
      const dot = ox * nx + oy * ny
      bend = (dot >= 0 ? 1 : -1) * Math.min(Math.abs(bend), dist * 0.38)
    } else if (bend !== 0) {
      const cap = Math.min(Math.abs(bend), dist * 0.34)
      bend = Math.sign(bend) * cap
    }
    const isCurved = Math.abs(bend) >= 0.8
    const cp = isCurved ? { x: mx + nx * bend, y: my + ny * bend } : { x: mx, y: my }

    ctx.save()
    ctx.beginPath()
    ctx.moveTo(p1.x, p1.y)
    if (isCurved) ctx.quadraticCurveTo(cp.x, cp.y, p2.x, p2.y)
    else ctx.lineTo(p2.x, p2.y)
    ctx.strokeStyle = `rgba(${rgb}, ${baseAlpha})`
    ctx.lineWidth = baseWidth
    ctx.stroke()

    // Estela de luz viajando a través de la conexión curva SOLO cuando llega actividad real de un agente vía SSE.
    if (isBurst) {
      const seed = hashSeed(link.id)
      const elapsed = Math.max(0, now - burst.start)
      const speed = 0.00125
      const tailLen = 0.36
      const SEGMENTS = 7
      ctx.lineCap = 'round'
      ctx.lineJoin = 'round'

      for (let w = 0; w < 2; w += 1) {
        const cycle = (elapsed * speed + seed * 0.35 + w * 0.5) % (1 + tailLen)
        const t0 = Math.max(0, cycle - tailLen)
        const t1 = Math.min(1, cycle)
        if (t1 - t0 < 0.015) continue

        const sp = isCurved ? quadPt(p1, cp, p2, t0) : { x: p1.x + dx * t0, y: p1.y + dy * t0 }
        const ep = isCurved ? quadPt(p1, cp, p2, t1) : { x: p1.x + dx * t1, y: p1.y + dy * t1 }

        const traceSegment = () => {
          ctx.beginPath()
          ctx.moveTo(sp.x, sp.y)
          if (isCurved) {
            for (let s = 1; s <= SEGMENTS; s += 1) {
              const pt = quadPt(p1, cp, p2, t0 + ((t1 - t0) * s) / SEGMENTS)
              ctx.lineTo(pt.x, pt.y)
            }
          } else {
            ctx.lineTo(ep.x, ep.y)
          }
        }

        const glowGrad = ctx.createLinearGradient(sp.x, sp.y, ep.x, ep.y)
        glowGrad.addColorStop(0, `rgba(${rgb}, 0)`)
        glowGrad.addColorStop(0.65, `rgba(${rgb}, ${0.46 * burstFade})`)
        glowGrad.addColorStop(1, `rgba(255, 255, 255, ${0.65 * burstFade})`)
        traceSegment()
        ctx.strokeStyle = glowGrad
        ctx.lineWidth = 5.2 / scaleDamp
        ctx.stroke()

        const coreGrad = ctx.createLinearGradient(sp.x, sp.y, ep.x, ep.y)
        coreGrad.addColorStop(0, `rgba(${rgb}, 0)`)
        coreGrad.addColorStop(0.55, `rgba(${rgb}, ${0.9 * burstFade})`)
        coreGrad.addColorStop(0.92, `rgba(255, 255, 255, ${0.96 * burstFade})`)
        coreGrad.addColorStop(1, `rgba(255, 255, 255, ${burstFade})`)
        traceSegment()
        ctx.strokeStyle = coreGrad
        ctx.lineWidth = 2.1 / scaleDamp
        ctx.stroke()
      }
    }

    ctx.restore()
  }, [floatPos, getFocusSets])

  const searchMatches = useMemo(() => {
    const q = search.trim().toLowerCase()
    if (!q) return []
    return graphData.nodes
      .filter((n) => n.label.toLowerCase().includes(q) || (n.canonical_key || '').toLowerCase().includes(q))
      .slice(0, 8)
  }, [search, graphData.nodes])

  const activeProjectNodes = useMemo(
    () => graphData.nodes.filter((n) => nodeKindOf(n) === 'project').sort((a, b) => a.label.localeCompare(b.label)),
    [graphData.nodes],
  )

  const selectedNode = selectedId ? nodeById[selectedId] : null

  const impactAnalysis = useMemo(() => {
    if (!selectedNode) return { upstream: [], downstream: [], related: [] }
    const neighbors = adjacency.get(selectedNode.id) || []
    const upstream = []
    const downstream = []
    const related = []
    neighbors.forEach(({ neighbor, link, dir }) => {
      const n = nodeById[neighbor]
      if (!n) return
      const item = { node: n, link }
      if (link.type === 'EXPOSES') {
        if (dir === 'in') upstream.push(item)
        else downstream.push(item)
      } else if (link.type === 'CONSUMES') {
        if (dir === 'in') downstream.push(item)
        else upstream.push(item)
      } else if (ECOSYSTEM_EDGES.has(link.type)) {
        if (dir === 'in') upstream.push(item)
        else downstream.push(item)
      } else {
        related.push(item)
      }
    })
    return { upstream, downstream, related }
  }, [selectedNode, adjacency, nodeById])

  const doSync = async () => {
    setSyncing(true)
    try {
      const r = await api.post('/api/graph/sync', {})
      const total = Object.values(r.synced).reduce((n, x) => n + x.features, 0)
      toast(L('Grafo sincronizado', 'Graph synced'), `${total} ${L('módulos', 'modules')}`)
      reload()
    } catch (e) { toast(L('Error al sincronizar', 'Sync failed'), e.message, true) } finally { setSyncing(false) }
  }

  const doIngest = async () => {
    setIngesting(true)
    try {
      const targets = project && project !== 'all' ? projects.filter((p) => p.id === project) : projects
      let detected = 0
      let cross = 0
      for (const p of targets) {
        try {
          const r = await api.post('/api/graph/ingest', { project_id: p.id, scan_repo: true })
          detected += r.contracts_detected ?? 0
          cross += r.cross_project_resolved ?? 0
        } catch { /* */ }
      }
      toast(
        L('Ingesta políglota completada', 'Polyglot ingest complete'),
        L(`${detected} contratos · ${cross} enlaces cross-project`, `${detected} contracts · ${cross} cross-project links`),
      )
      reload()
    } catch (e) { toast(L('Error al ingestar', 'Ingest failed'), e.message, true) } finally { setIngesting(false) }
  }

  const metrics = topo?.metrics ?? { total_projects: 0, total_nodes: 0, total_links: 0, density: 0, by_kind: {}, top_clusters: [] }
  const visibleClusters = useMemo(
    () => (metrics.top_clusters ?? []).filter((c) => !hiddenSet.has(c.project_id)),
    [metrics.top_clusters, hiddenSet],
  )

  return (
    <section
      ref={boxRef}
      className="fill-view"
      style={{
        position: 'relative',
        minHeight: 0,
        overflow: 'hidden',
        cursor: 'grab',
        background: 'radial-gradient(circle at 50% 45%, #111625 0%, #090b10 72%)',
      }}
    >
      {/* Lienzo Canvas HTML5 60 FPS */}
      {ForceGraph2D ? (
        <ForceGraph2D
          ref={fgRef}
          width={dims.w}
          height={dims.h}
          graphData={graphData}
          backgroundColor="rgba(0,0,0,0)"
          autoPauseRedraw={false}
          minZoom={0.25}
          maxZoom={7}
          d3AlphaDecay={0.032}
          d3VelocityDecay={0.38}
          cooldownTime={2200}
          onEngineStop={() => {
            if (!didAutoFitRef.current && fgRef.current && !selectedIdRef.current) {
              didAutoFitRef.current = true
              fgRef.current.zoomToFit(600, 76)
            }
          }}
          nodeId="id"
          nodeVal={(n) => n.val || 6}
          nodeCanvasObject={drawNode}
          nodePointerAreaPaint={(node, color, ctx) => {
            const r = node.node_kind === 'project' ? 26 : 12
            ctx.fillStyle = color
            ctx.beginPath()
            ctx.arc(node.x, node.y, r, 0, Math.PI * 2)
            ctx.fill()
          }}
          onNodeHover={(node) => {
            hoverIdRef.current = node ? node.id : null
            if (boxRef.current) boxRef.current.style.cursor = node ? 'pointer' : 'grab'
          }}
          onNodeDrag={(node) => {
            draggingIdRef.current = node.id
            if (boxRef.current) boxRef.current.style.cursor = 'grabbing'
          }}
          onNodeDragEnd={() => {
            draggingIdRef.current = null
            if (boxRef.current) boxRef.current.style.cursor = 'grab'
          }}
          onNodeClick={(node) => flyToNode(node, true)}
          onBackgroundClick={() => {
            const now = Date.now()
            if (now - lastBgClickRef.current < 320) {
              resetCamera()
            } else {
              setSelectedId(null)
            }
            setRightOpen(false)
            lastBgClickRef.current = now
          }}
          linkCanvasObjectMode={() => 'replace'}
          linkCanvasObject={drawLink}
          linkDirectionalParticles={0}
        />
      ) : (
        <div style={{ position: 'absolute', inset: 0, display: 'grid', placeItems: 'center', color: 'rgba(148,163,184,0.75)', fontSize: 13 }}>
          {L('Inicializando red neuronal del ecosistema…', 'Initializing ecosystem neural graph…')}
        </div>
      )}

      {/* Barra superior compacta */}
      <div
        data-panel
        aria-hidden={!topOpen}
        style={{
          position: 'absolute',
          left: 14,
          top: 14,
          right: 14,
          display: 'flex',
          flexWrap: 'wrap',
          alignItems: 'center',
          gap: 7,
          padding: '7px 10px',
          borderRadius: 11,
          background: 'rgba(13, 17, 26, 0.78)',
          backdropFilter: 'blur(12px)',
          WebkitBackdropFilter: 'blur(12px)',
          border: '1px solid rgba(148, 163, 184, 0.16)',
          boxShadow: '0 10px 30px rgba(0,0,0,0.4)',
          zIndex: 4,
          cursor: 'default',
          transform: topOpen ? 'translateY(0)' : 'translateY(calc(-100% - 24px))',
          opacity: topOpen ? 1 : 0,
          pointerEvents: topOpen ? 'auto' : 'none',
          transition: 'transform 260ms cubic-bezier(0.22, 1, 0.36, 1), opacity 210ms ease',
        }}
      >
        <div style={{ position: 'relative', minWidth: 180, flex: '1 1 190px', maxWidth: 260 }}>
          <input
            value={search}
            onChange={(e) => setSearch(e.target.value)}
            placeholder={L('Buscar nodo o canonical_key…', 'Search node or canonical_key…')}
            aria-label={L('Buscar nodo o URI canónica', 'Search node or canonical URI')}
            style={{
              width: '100%',
              padding: '5px 10px',
              borderRadius: 7,
              border: '1px solid rgba(148, 163, 184, 0.22)',
              background: 'rgba(9, 11, 16, 0.85)',
              color: '#F8FAFC',
              fontSize: 12,
              outline: 'none',
            }}
          />
          {searchMatches.length > 0 && (
            <div style={{
              position: 'absolute', left: 0, right: 0, top: 'calc(100% + 4px)',
              background: 'rgba(13, 17, 26, 0.96)', border: '1px solid rgba(148, 163, 184, 0.24)',
              borderRadius: 8, overflow: 'hidden', boxShadow: '0 12px 32px rgba(0,0,0,0.55)', zIndex: 10,
            }}>
              {searchMatches.map((m) => {
                const km = NODE_KINDS[nodeKindOf(m)] || NODE_KINDS.use_case
                return (
                  <button
                    key={m.id}
                    type="button"
                    className="hv"
                    onClick={() => { flyToNode(m, true); setSearch('') }}
                    style={{ width: '100%', display: 'flex', alignItems: 'center', gap: 8, padding: '6px 9px', textAlign: 'left', fontSize: 12, color: '#E2E8F0' }}
                  >
                    <span className="mono" style={{ fontSize: 9.5, padding: '1px 4px', borderRadius: 3, background: `${km.color}25`, color: km.color }}>{km.short}</span>
                    <span className="trunc" style={{ flex: 1 }}>{m.label}</span>
                  </button>
                )
              })}
            </div>
          )}
        </div>

        {/* Filtros por tipo */}
        <div style={{ display: 'flex', alignItems: 'center', gap: 4, flexWrap: 'wrap' }}>
          {['project', 'use_case', 'contract', 'business_rule', 'capability', 'event', 'package'].map((k) => {
            const km = NODE_KINDS[k]
            const cnt = metrics.by_kind?.[k] ?? 0
            return (
              <button
                key={k}
                type="button"
                onClick={() => setKindF((s) => ({ ...s, [k]: !s[k] }))}
                aria-pressed={kindF[k]}
                style={{
                  display: 'inline-flex', alignItems: 'center', gap: 5,
                  padding: '3px 8px', borderRadius: 999, fontSize: 11,
                  border: `1px solid ${kindF[k] ? `${km.color}66` : 'rgba(148,163,184,0.18)'}`,
                  background: kindF[k] ? `${km.color}18` : 'rgba(9,11,16,0.5)',
                  color: kindF[k] ? '#F8FAFC' : 'rgba(148,163,184,0.55)',
                }}
              >
                <span style={{ width: 6, height: 6, borderRadius: '50%', background: km.color }} />
                {nodeKindLabel(k, en, true)}
                <span className="mono" style={{ fontSize: 10, opacity: 0.75 }}>{cnt}</span>
              </button>
            )
          })}
          <button
            type="button"
            onClick={() => setShowAllContracts((v) => !v)}
            aria-pressed={showAllContracts}
            title={L('Mostrar todos los endpoints internos además de los compartidos', 'Show all internal endpoints in addition to shared contracts')}
            style={{
              display: 'inline-flex', alignItems: 'center', gap: 5,
              padding: '3px 8px', borderRadius: 999, fontSize: 11,
              border: `1px solid ${showAllContracts ? 'rgba(56,189,248,0.6)' : 'rgba(148,163,184,0.2)'}`,
              background: showAllContracts ? 'rgba(56,189,248,0.16)' : 'rgba(9,11,16,0.5)',
              color: showAllContracts ? '#E0F2FE' : '#94A3B8',
            }}
          >
            {showAllContracts ? L('Contratos: todos', 'Contracts: all') : L('Contratos: compartidos', 'Contracts: shared')}
          </button>
        </div>

        {/* Acciones rápidas */}
        <div style={{ display: 'flex', alignItems: 'center', gap: 5, marginLeft: 'auto' }}>
          <Btn type="button" onClick={doIngest} loading={ingesting} style={{ padding: '4px 8px', fontSize: 11.5, background: 'rgba(56,189,248,0.14)', border: '1px solid rgba(56,189,248,0.35)', color: '#E0F2FE' }}>
            <Icon name="plug" size={12} stroke={2} />{L('Ingestar', 'Ingest')}
          </Btn>
          <Btn type="button" onClick={doSync} loading={syncing} style={{ padding: '4px 8px', fontSize: 11.5, background: 'rgba(124,124,240,0.14)', border: '1px solid rgba(124,124,240,0.35)', color: '#E0E7FF' }}>
            <Icon name="refresh" size={12} stroke={2} />{L('Sync', 'Sync')}
          </Btn>
          {recalculatingContext ? (
            <span
              role="status"
              aria-live="polite"
              aria-busy="true"
              style={{
                display: 'inline-flex',
                alignItems: 'center',
                gap: 6,
                padding: '4px 9px',
                borderRadius: 7,
                border: '1px solid rgba(56,189,248,0.45)',
                background: 'rgba(56,189,248,0.14)',
                color: '#E0F2FE',
                fontSize: 11.5,
                fontWeight: 500,
                whiteSpace: 'nowrap',
              }}
            >
              <Spinner size={12} />
              {L('Recalculando…', 'Recalculating…')}
            </span>
          ) : (
            <button type="button" className="hv" onClick={() => onOpenContext?.(selectedNode?.project_id || project)}
              style={{ display: 'inline-flex', alignItems: 'center', gap: 5, padding: '4px 8px', borderRadius: 7, border: '1px solid rgba(124,124,240,0.45)', background: 'rgba(124,124,240,0.14)', color: '#C7D2FE', fontSize: 11.5 }}>
              <Icon name="spark" size={12} stroke={2} />{L('Contexto IA', 'AI Context')}
            </button>
          )}
          {onSwitchMode && (
            <button type="button" className="hv" onClick={onSwitchMode} title={L('Cambiar a vista radial', 'Switch to radial view')}
              style={{ display: 'inline-flex', alignItems: 'center', gap: 4, padding: '4px 8px', borderRadius: 7, border: '1px solid rgba(148,163,184,0.2)', color: '#94A3B8', fontSize: 11.5 }}>
              <Icon name="board" size={12} stroke={2} />{L('Radial', 'Radial')}
            </button>
          )}
          <button
            type="button"
            className="hv"
            onClick={() => setRightOpen((o) => !o)}
            aria-label={rightOpen ? L('Ocultar panel de analítica', 'Hide analytics panel') : L('Mostrar panel de analítica', 'Show analytics panel')}
            style={{
              display: 'inline-flex', alignItems: 'center', gap: 5, padding: '4px 9px', borderRadius: 7,
              border: `1px solid ${rightOpen ? 'rgba(56,189,248,0.5)' : 'rgba(148,163,184,0.25)'}`,
              background: rightOpen ? 'rgba(56,189,248,0.14)' : 'transparent',
              color: '#F8FAFC', fontSize: 11.5,
            }}
          >
            <Icon name="network" size={12} stroke={2} />{L('Analítica', 'Analytics')}
          </button>
          <button
            type="button"
            className="hv"
            onClick={() => setTopOpen(false)}
            title={L('Ocultar filtros', 'Hide filters')}
            aria-label={L('Ocultar barra de filtros', 'Hide filters bar')}
            style={{
              width: 28, height: 28, borderRadius: 7, display: 'grid', placeItems: 'center',
              border: '1px solid rgba(148,163,184,0.25)',
              background: 'transparent',
              color: '#CBD5E1',
              fontSize: 12,
            }}
          >
            ˄
          </button>
        </div>
      </div>

      {/* Pestaña compacta superior para deslizar de vuelta la barra de filtros */}
      <button
        type="button"
        data-panel
        className="hv"
        onClick={() => setTopOpen(true)}
        title={L('Mostrar filtros', 'Show filters')}
        aria-label={L('Mostrar barra de filtros', 'Show filters bar')}
        style={{
          position: 'absolute',
          left: '50%',
          top: 0,
          display: 'inline-flex',
          alignItems: 'center',
          gap: 5,
          padding: '5px 10px 6px',
          borderRadius: '0 0 9px 9px',
          background: 'rgba(13, 17, 26, 0.84)',
          backdropFilter: 'blur(10px)',
          WebkitBackdropFilter: 'blur(10px)',
          border: '1px solid rgba(148, 163, 184, 0.2)',
          borderTop: 0,
          color: '#E2E8F0',
          fontSize: 11,
          boxShadow: '0 6px 18px rgba(0,0,0,0.35)',
          zIndex: 4,
          transform: topOpen ? 'translate(-50%, -110%)' : 'translate(-50%, 0)',
          opacity: topOpen ? 0 : 1,
          pointerEvents: topOpen ? 'none' : 'auto',
          transition: 'transform 240ms cubic-bezier(0.22, 1, 0.36, 1), opacity 200ms ease',
        }}
      >
        <Icon name="search" size={12} stroke={2} />
        <span>{L('Filtros', 'Filters')}</span>
        <span style={{ fontSize: 11, color: '#94A3B8' }}>˅</span>
      </button>

      {/* Controles de cámara y zoom abajo izquierda */}
      <div
        data-panel
        style={{
          position: 'absolute', left: 14, bottom: 14, display: 'flex', alignItems: 'center', gap: 4,
          padding: 4, borderRadius: 10, background: 'rgba(13, 17, 26, 0.82)', backdropFilter: 'blur(10px)',
          border: '1px solid rgba(148, 163, 184, 0.16)', color: '#E2E8F0', zIndex: 4, cursor: 'default',
        }}
      >
        <button type="button" className="hv" onClick={() => zoomStep(1 / 1.35)} aria-label={L('Alejar', 'Zoom out')}
          style={{ width: 28, height: 28, borderRadius: 6, display: 'grid', placeItems: 'center', color: '#E2E8F0' }}>
          <Icon name="minus" size={14} stroke={2} />
        </button>
        <button type="button" className="hv" onClick={() => zoomStep(1.35)} aria-label={L('Acercar', 'Zoom in')}
          style={{ width: 28, height: 28, borderRadius: 6, display: 'grid', placeItems: 'center', color: '#E2E8F0' }}>
          <Icon name="plus" size={14} stroke={2} />
        </button>
        <button type="button" className="hv" onClick={resetCamera} title={L('Vista panorámica (Esc)', 'Overview (Esc)')} aria-label={L('Restablecer cámara', 'Reset camera')}
          style={{ display: 'inline-flex', alignItems: 'center', gap: 4, height: 28, padding: '0 8px', borderRadius: 6, color: '#E2E8F0', fontSize: 11.5 }}>
          <Icon name="fit" size={13} stroke={2} />{L('Centrar', 'Fit')}
        </button>
      </div>

      {/* Dock vertical compacto a la izquierda con animación slideIn / slideOut */}
      {activeProjectNodes.length > 0 && (
        <>
          <div
            data-panel
            aria-hidden={!dockOpen}
            style={{
              position: 'absolute',
              left: 14,
              top: '50%',
              width: 156,
              maxHeight: 'calc(100% - 210px)',
              display: 'flex',
              flexDirection: 'column',
              gap: 3,
              padding: '6px',
              borderRadius: 10,
              background: 'rgba(13, 17, 26, 0.8)',
              backdropFilter: 'blur(12px)',
              WebkitBackdropFilter: 'blur(12px)',
              border: '1px solid rgba(148, 163, 184, 0.16)',
              boxShadow: '0 8px 24px rgba(0,0,0,0.42)',
              zIndex: 4,
              cursor: 'default',
              overflowY: 'auto',
              transform: dockOpen ? 'translate(0, -50%)' : 'translate(calc(-100% - 22px), -50%)',
              opacity: dockOpen ? 1 : 0,
              pointerEvents: dockOpen ? 'auto' : 'none',
              transition: 'transform 260ms cubic-bezier(0.22, 1, 0.36, 1), opacity 210ms ease',
            }}
          >
            <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', padding: '1px 4px 4px' }}>
              <span className="mono" style={{ fontSize: 9.5, letterSpacing: '.07em', textTransform: 'uppercase', color: '#94A3B8' }}>
                {L('Proyectos', 'Projects')}
              </span>
              <button
                type="button"
                className="hv"
                onClick={() => setDockOpen(false)}
                title={L('Ocultar proyectos', 'Hide projects')}
                aria-label={L('Ocultar dock de proyectos', 'Hide projects dock')}
                style={{ width: 20, height: 20, borderRadius: 5, display: 'grid', placeItems: 'center', color: '#94A3B8', fontSize: 12 }}
              >
                ‹
              </button>
            </div>
            {activeProjectNodes.map((pn) => {
              const active = selectedId === pn.id
              const pObj = projectById[pn.project_id]
              return (
                <button
                  key={pn.id}
                  type="button"
                  onClick={() => flyToNode(pn, true)}
                  title={pn.label}
                  style={{
                    display: 'flex', alignItems: 'center', gap: 6, width: '100%', padding: '4px 6px', borderRadius: 7,
                    fontSize: 11, textAlign: 'left',
                    border: `1px solid ${active ? pn.project_color : 'transparent'}`,
                    background: active ? `${pn.project_color}24` : 'rgba(9,11,16,0.35)',
                    color: active ? '#FFFFFF' : '#CBD5E1',
                  }}
                >
                  {pObj ? (
                    <span style={{ width: 16, height: 16, borderRadius: '50%', overflow: 'hidden', flex: 'none', display: 'grid', placeItems: 'center' }}>
                      <ProjectIcon project={pObj} size={16} circle />
                    </span>
                  ) : (
                    <span style={{ width: 7, height: 7, borderRadius: '50%', background: pn.project_color, flex: 'none' }} />
                  )}
                  <span className="trunc" style={{ flex: 1 }}>{pn.label}</span>
                </button>
              )
            })}
          </div>

          {/* Pestaña compacta en el borde izquierdo para deslizar de vuelta el dock */}
          <button
            type="button"
            data-panel
            className="hv"
            onClick={() => setDockOpen(true)}
            title={L('Mostrar proyectos', 'Show projects')}
            aria-label={L('Mostrar dock de proyectos', 'Show projects dock')}
            style={{
              position: 'absolute',
              left: 0,
              top: '50%',
              display: 'inline-flex',
              alignItems: 'center',
              gap: 4,
              padding: '7px 8px 7px 6px',
              borderRadius: '0 9px 9px 0',
              background: 'rgba(13, 17, 26, 0.84)',
              backdropFilter: 'blur(10px)',
              WebkitBackdropFilter: 'blur(10px)',
              border: '1px solid rgba(148, 163, 184, 0.2)',
              borderLeft: 0,
              color: '#E2E8F0',
              fontSize: 11,
              boxShadow: '0 6px 18px rgba(0,0,0,0.35)',
              zIndex: 4,
              transform: dockOpen ? 'translate(-110%, -50%)' : 'translate(0, -50%)',
              opacity: dockOpen ? 0 : 1,
              pointerEvents: dockOpen ? 'none' : 'auto',
              transition: 'transform 240ms cubic-bezier(0.22, 1, 0.36, 1), opacity 200ms ease',
            }}
          >
            <Icon name="network" size={12} stroke={2} />
            <span className="mono" style={{ fontSize: 10, color: '#38BDF8' }}>{activeProjectNodes.length}</span>
            <span style={{ fontSize: 12, color: '#94A3B8' }}>›</span>
          </button>
        </>
      )}

      {/* Panel flotante derecho translúcido: Analítica e Impacto */}
      <aside
        data-panel
        aria-hidden={!rightOpen}
        style={{
          position: 'absolute',
          top: 14,
          right: 14,
          bottom: 14,
          width: 328,
          display: 'flex',
          flexDirection: 'column',
          borderRadius: 12,
          background: 'rgba(13, 17, 26, 0.82)',
          backdropFilter: 'blur(14px)',
          WebkitBackdropFilter: 'blur(14px)',
          border: '1px solid rgba(148, 163, 184, 0.18)',
          boxShadow: '0 14px 40px rgba(0,0,0,0.48)',
          color: '#F8FAFC',
          overflow: 'hidden',
          zIndex: 5,
          cursor: 'default',
          transform: rightOpen ? 'translateX(0)' : 'translateX(calc(100% + 24px))',
          opacity: rightOpen ? 1 : 0,
          pointerEvents: rightOpen ? 'auto' : 'none',
          transition: 'transform 260ms cubic-bezier(0.22, 1, 0.36, 1), opacity 210ms ease',
        }}
      >
          <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', padding: '12px 14px', borderBottom: '1px solid rgba(148,163,184,0.14)' }}>
            <div style={{ display: 'flex', flexDirection: 'column', gap: 2 }}>
              <span className="mono" style={{ fontSize: 10, letterSpacing: '.08em', textTransform: 'uppercase', color: '#38BDF8' }}>
                {selectedNode ? L('Análisis de impacto', 'Impact analysis') : L('Red neuronal del ecosistema', 'Ecosystem neural graph')}
              </span>
              <span style={{ fontSize: 14, fontWeight: 600 }}>
                {selectedNode ? selectedNode.label : L('Métricas globales', 'Global metrics')}
              </span>
            </div>
            <div style={{ display: 'flex', gap: 4 }}>
              {selectedNode && (
                <button type="button" className="hv" onClick={resetCamera} title={L('Volver a vista global', 'Back to overview')}
                  style={{ width: 26, height: 26, borderRadius: 6, display: 'grid', placeItems: 'center', color: '#94A3B8' }}>
                  <Icon name="fit" size={13} stroke={2} />
                </button>
              )}
              <button type="button" className="hv" onClick={() => setRightOpen(false)} aria-label={L('Ocultar panel de analítica', 'Hide analytics panel')}
                style={{ width: 26, height: 26, borderRadius: 6, display: 'grid', placeItems: 'center', color: '#94A3B8' }}>
                <Icon name="close" size={13} stroke={2} />
              </button>
            </div>
          </div>

          <div style={{ flex: 1, overflowY: 'auto', padding: 14, display: 'flex', flexDirection: 'column', gap: 14 }}>
            {!selectedNode ? (
              <>
                <div style={{ display: 'grid', gridTemplateColumns: 'repeat(2, minmax(0, 1fr))', gap: 8 }}>
                  {[
                    [activeProjectNodes.length, L('Proyectos activos', 'Active projects'), '#7C7CF0'],
                    [graphData.nodes.length, L('Nodos visibles', 'Visible nodes'), '#38BDF8'],
                    [graphData.links.length, L('Conexiones', 'Connections'), '#2FB67C'],
                    [`${(metrics.density * 100).toFixed(2)}%`, L('Densidad', 'Density'), '#F59E0B'],
                  ].map(([val, lbl, col]) => (
                    <div key={lbl} style={{ padding: '9px 10px', borderRadius: 9, background: 'rgba(9,11,16,0.65)', border: '1px solid rgba(148,163,184,0.14)' }}>
                      <div className="mono" style={{ fontSize: 18, fontWeight: 700, color: col }}>{val}</div>
                      <div style={{ fontSize: 11, color: '#94A3B8', marginTop: 2 }}>{lbl}</div>
                    </div>
                  ))}
                </div>

                <div style={{ display: 'flex', flexDirection: 'column', gap: 6 }}>
                  <span className="mono" style={{ fontSize: 10, letterSpacing: '.06em', textTransform: 'uppercase', color: '#94A3B8' }}>
                    {L('Clústeres principales', 'Top clusters')}
                  </span>
                  {visibleClusters.map((cl) => (
                    <button
                      key={cl.project_id}
                      type="button"
                      className="hv"
                      onClick={() => {
                        const pNode = nodeById[`project:${cl.project_id}`]
                        if (pNode) flyToNode(pNode, true)
                      }}
                      style={{
                        display: 'flex', alignItems: 'center', gap: 9, padding: '8px 10px', borderRadius: 8,
                        background: 'rgba(9,11,16,0.55)', border: '1px solid rgba(148,163,184,0.12)', textAlign: 'left', color: '#E2E8F0',
                      }}
                    >
                      <span style={{ width: 9, height: 9, borderRadius: '50%', background: cl.color, flex: 'none' }} />
                      <div style={{ flex: 1, minWidth: 0 }}>
                        <div className="trunc" style={{ fontSize: 12.5, fontWeight: 500 }}>{cl.name}</div>
                        <div className="mono" style={{ fontSize: 10.5, color: '#94A3B8' }}>
                          {cl.nodes} {L('nodos', 'nodes')} · {cl.contracts} API/pkg
                        </div>
                      </div>
                      <span className="mono" style={{ fontSize: 11, color: '#38BDF8' }}>{cl.connections}</span>
                    </button>
                  ))}
                </div>

                <div style={{ fontSize: 11.5, color: '#94A3B8', lineHeight: 1.5, padding: '9px 10px', borderRadius: 8, background: 'rgba(56,189,248,0.06)', border: '1px solid rgba(56,189,248,0.16)' }}>
                  {L(
                    'Haz clic en cualquier nodo o proyecto del dock izquierdo para acercar la cámara. Pulsa Esc o doble clic en el fondo para volver a la vista completa.',
                    'Click any node or project in the left dock to zoom in. Press Esc or double-click the background to return to the overview.',
                  )}
                </div>
              </>
            ) : (
              <>
                <div style={{ display: 'flex', flexWrap: 'wrap', gap: 6 }}>
                  <span className="mono" style={{ fontSize: 10.5, padding: '2px 8px', borderRadius: 999, background: `${nodeColorOf(selectedNode)}22`, color: nodeColorOf(selectedNode), border: `1px solid ${nodeColorOf(selectedNode)}55` }}>
                    {nodeKindLabel(nodeKindOf(selectedNode), en)}
                  </span>
                  {directionBadge(selectedNode.direction, en) && (
                    <span className="mono" style={{ fontSize: 10.5, padding: '2px 8px', borderRadius: 999, background: 'rgba(9,11,16,0.7)', border: `1px solid ${directionBadge(selectedNode.direction, en).color}66`, color: directionBadge(selectedNode.direction, en).color }}>
                      {directionBadge(selectedNode.direction, en).label}
                    </span>
                  )}
                  {selectedNode.project_name && (
                    <span className="mono" style={{ fontSize: 10.5, padding: '2px 8px', borderRadius: 999, background: 'rgba(9,11,16,0.7)', border: '1px solid rgba(148,163,184,0.2)', color: '#CBD5E1' }}>
                      {selectedNode.project_name}
                    </span>
                  )}
                </div>

                {selectedNode.canonical_key && (
                  <div style={{ display: 'flex', flexDirection: 'column', gap: 4 }}>
                    <span className="mono" style={{ fontSize: 10, color: '#94A3B8', textTransform: 'uppercase' }}>canonical_key</span>
                    <span className="mono" style={{ fontSize: 11.5, padding: '6px 9px', borderRadius: 7, background: 'rgba(9,11,16,0.8)', border: '1px solid rgba(148,163,184,0.18)', overflowWrap: 'anywhere', color: '#E0F2FE' }}>
                      {selectedNode.canonical_key}
                    </span>
                  </div>
                )}

                {selectedNode.description && (
                  <p style={{ margin: 0, fontSize: 12, color: '#94A3B8', lineHeight: 1.5 }}>{selectedNode.description}</p>
                )}

                {selectedNode.breaking_count > 0 && (
                  <div style={{ padding: '8px 10px', borderRadius: 8, background: 'rgba(240,82,82,0.12)', border: '1px solid rgba(240,82,82,0.4)', color: '#FCA5A5', fontSize: 12 }}>
                    {L(`${selectedNode.breaking_count} breaking change(s) detectados`, `${selectedNode.breaking_count} breaking change(s) detected`)}
                  </div>
                )}

                <div style={{ display: 'flex', gap: 6, flexWrap: 'wrap' }}>
                  <button type="button" className="hv" disabled={recalculatingContext} onClick={() => onOpenContext?.(selectedNode.project_id)}
                    style={{ display: 'inline-flex', alignItems: 'center', gap: 5, padding: '5px 9px', borderRadius: 7, border: '1px solid rgba(124,124,240,0.45)', background: 'rgba(124,124,240,0.14)', color: '#C7D2FE', fontSize: 11.5, opacity: recalculatingContext ? 0.7 : 1 }}>
                    {recalculatingContext ? <Spinner size={12} /> : <Icon name="spark" size={12} />}
                    {recalculatingContext ? L('Recalculando…', 'Recalculating…') : L('Contexto IA', 'AI Context')}
                  </button>
                  {onConnectNode && (
                    <button type="button" className="hv" onClick={() => onConnectNode(selectedNode.id)}
                      style={{ display: 'inline-flex', alignItems: 'center', gap: 5, padding: '5px 9px', borderRadius: 7, border: '1px solid rgba(148,163,184,0.22)', color: '#E2E8F0', fontSize: 11.5 }}>
                      <Icon name="network" size={12} />{L('Conectar', 'Connect')}
                    </button>
                  )}
                  {onEditNode && (
                    <button type="button" className="hv" onClick={() => onEditNode(selectedNode)}
                      style={{ display: 'inline-flex', alignItems: 'center', gap: 5, padding: '5px 9px', borderRadius: 7, border: '1px solid rgba(148,163,184,0.22)', color: '#E2E8F0', fontSize: 11.5 }}>
                      <Icon name="edit" size={12} />{L('Editar', 'Edit')}
                    </button>
                  )}
                </div>

                <ImpactSection
                  title={L('Aguas arriba (EXPOSES / Proveedores)', 'Upstream (EXPOSES / Providers)')}
                  items={impactAnalysis.upstream}
                  empty={L('Sin dependencias aguas arriba', 'No upstream dependencies')}
                  onPick={(n) => flyToNode(n, true)}
                />

                <ImpactSection
                  title={L('Aguas abajo (CONSUMES / Impactados)', 'Downstream (CONSUMES / Impacted)')}
                  items={impactAnalysis.downstream}
                  empty={L('Sin consumidores impactados', 'No impacted consumers')}
                  onPick={(n) => flyToNode(n, true)}
                />

                {impactAnalysis.related.length > 0 && (
                  <ImpactSection
                    title={L('Relaciones internas', 'Internal relations')}
                    items={impactAnalysis.related.slice(0, 20)}
                    empty=""
                    onPick={(n) => flyToNode(n, true)}
                  />
                )}
              </>
            )}
          </div>
        </aside>
    </section>
  )
}

function ImpactSection({ title, items, empty, onPick }) {
  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: 5 }}>
      <span className="mono" style={{ fontSize: 10, letterSpacing: '.06em', textTransform: 'uppercase', color: '#94A3B8' }}>
        {title} <span style={{ color: '#38BDF8' }}>{items.length || ''}</span>
      </span>
      {items.slice(0, 25).map(({ node, link }) => {
        const col = EDGE_COLORS[link.type] || '#38BDF8'
        return (
          <button
            key={`${link.id}-${node.id}`}
            type="button"
            className="hv"
            onClick={() => onPick(node)}
            style={{
              display: 'flex', alignItems: 'center', gap: 8, padding: '6px 8px', borderRadius: 7,
              background: 'rgba(9,11,16,0.55)', border: '1px solid rgba(148,163,184,0.12)', textAlign: 'left', color: '#E2E8F0', width: '100%',
            }}
          >
            <span style={{ width: 7, height: 7, borderRadius: '50%', background: col, flex: 'none' }} />
            <span className="trunc" style={{ flex: 1, fontSize: 12 }}>{node.label}</span>
            <span className="mono" style={{ fontSize: 10, color: '#94A3B8' }}>{link.type}</span>
          </button>
        )
      })}
      {!items.length && empty && <span style={{ fontSize: 11.5, color: '#64748B', padding: '0 4px' }}>{empty}</span>}
    </div>
  )
}
