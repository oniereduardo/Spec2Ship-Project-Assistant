import { api, qs } from '@/core/api'

/** S2S-089: cliente API de auditoría de accesos de agentes en la Red Neuronal. */
export function fetchAgentAccess(filters = {}) {
  const params = {}
  if (filters.project_id && filters.project_id !== 'all') params.project_id = filters.project_id
  if (filters.agent) params.agent = filters.agent
  if (filters.action) params.action = filters.action
  if (filters.onlyErrors) params.ok = false
  if (filters.q?.trim()) params.q = filters.q.trim()
  if (filters.limit) params.limit = filters.limit
  if (filters.before) params.before = filters.before
  return api.get(`/api/graph/agent-activity${qs(params)}`)
}

export function exportAgentAccess(filters = {}) {
  const body = {
    project_id: filters.project_id && filters.project_id !== 'all' ? filters.project_id : '',
    agent: filters.agent || '',
    action: filters.action || '',
    ok: filters.onlyErrors ? false : null,
    q: filters.q?.trim() || '',
    limit: filters.limit || 150,
    title: filters.title || '',
  }
  return api.post('/api/graph/agent-activity/export', body)
}
