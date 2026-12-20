import { useCallback, useEffect, useState } from 'react'
import { eventsUrl } from '@/core/api'
import { exportAgentAccess, fetchAgentAccess } from '../api/agentAccessApi'

const MAX_ITEMS = 150

/** S2S-089: estado, filtros, stream SSE `agent.access`, pausa y exportación Markdown. */
export function useAgentAccess(projectId = 'all') {
  const [items, setItems] = useState([])
  const [loading, setLoading] = useState(false)
  const [paused, setPaused] = useState(false)
  const [exporting, setExporting] = useState(false)
  const [filters, setFilters] = useState({ agent: '', action: '', onlyErrors: false, q: '' })

  const load = useCallback(async () => {
    setLoading(true)
    try {
      const res = await fetchAgentAccess({ ...filters, project_id: projectId, limit: 80 })
      setItems(Array.isArray(res?.items) ? res.items : [])
    } catch {
      /* ignore */
    } finally {
      setLoading(false)
    }
  }, [filters, projectId])

  useEffect(() => {
    load()
  }, [load])

  useEffect(() => {
    if (paused || typeof EventSource === 'undefined') return undefined
    const es = new EventSource(eventsUrl())
    es.onmessage = (e) => {
      try {
        const msg = JSON.parse(e.data)
        if (msg.event !== 'agent.access' || !msg.payload) return
        const row = msg.payload
        if (projectId && projectId !== 'all' && row.project_id && row.project_id !== projectId) return
        if (filters.agent && row.agent !== filters.agent) return
        if (filters.onlyErrors && row.ok) return
        if (filters.q?.trim()) {
          const needle = filters.q.trim().toLowerCase()
          const hay = `${row.agent} ${row.action} ${row.path} ${row.summary}`.toLowerCase()
          if (!hay.includes(needle)) return
        }
        setItems((prev) => [row, ...prev.filter((x) => x.id !== row.id)].slice(0, MAX_ITEMS))
      } catch {
        /* ignore */
      }
    }
    return () => es.close()
  }, [paused, projectId, filters])

  const exportMarkdown = useCallback(async () => {
    setExporting(true)
    try {
      return await exportAgentAccess({ ...filters, project_id: projectId })
    } finally {
      setExporting(false)
    }
  }, [filters, projectId])

  return { items, loading, paused, setPaused, exporting, filters, setFilters, reload: load, exportMarkdown }
}
