import { getCurrentLang } from '@/core/i18n'

// Cliente del backend local. Las escrituras llevan X-Orchestrator-Client y el token Bearer de config.json, o la cookie
// HttpOnly de un navegador emparejado (components/PairBrowser.jsx), que también se envía si el backend está en otro puerto.
let token = ''
export function setToken(t) { token = t || '' }

export function baseUrl() {
  try {
    const u = localStorage.getItem('orchUrl')
    if (u && u !== window.location.origin) return u
  } catch { /* sin storage */ }
  return import.meta.env.VITE_API_URL ?? ''
}
export function setBaseUrl(url) {
  try { localStorage.setItem('orchUrl', url) } catch { /* sin storage */ }
}

export class OfflineError extends Error {}

async function request(method, path, body) {
  const headers = { 'X-Orchestrator-Client': 'mission-control', 'X-Orchestrator-Lang': getCurrentLang() }
  if (token) headers.Authorization = `Bearer ${token}`
  if (body !== undefined) headers['Content-Type'] = 'application/json'
  let res
  try {
    res = await fetch(`${baseUrl()}${path}`, { method, headers, credentials: 'include', body: body !== undefined ? JSON.stringify(body) : undefined })
  } catch {
    throw new OfflineError(getCurrentLang() === 'en' ? 'No connection to Spec2Ship' : 'Sin conexión con Spec2Ship')
  }
  const text = await res.text()
  let data = null
  try { data = text ? JSON.parse(text) : null } catch { data = { detail: text } }
  if (!res.ok) {
    const detail = data?.detail
    const err = new Error(typeof detail === 'string' ? detail : Array.isArray(detail) ? detail.map((d) => d.msg).join('; ') : res.statusText)
    err.status = res.status
    err.detail = detail // p. ej. errores 422 por campo: [{ field, loc, msg }]
    throw err
  }
  return data
}

export const api = {
  get: (p) => request('GET', p),
  post: (p, b = {}) => request('POST', p, b),
  patch: (p, b) => request('PATCH', p, b),
  put: (p, b) => request('PUT', p, b),
  del: (p) => request('DELETE', p),
}

export function qs(params) {
  const s = new URLSearchParams(Object.entries(params).filter(([, v]) => v !== undefined && v !== null && v !== ''))
  return s.toString() ? `?${s}` : ''
}

export function eventsUrl() {
  return `${baseUrl()}/api/events`
}
