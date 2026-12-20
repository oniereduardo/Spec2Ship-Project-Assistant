// S2S-128: certificado de confianza y permisos del token de una conexión de GitLab/GitHub. Funciones puras.

/** «AB:CD:…:EF» abreviada para una línea: los 8 primeros y los 4 últimos bytes. */
export function shortFingerprint(sha256 = '') {
  const parts = sha256.split(':')
  return parts.length > 12 ? `${parts.slice(0, 8).join(':')}…${parts.slice(-4).join(':')}` : sha256
}

/** Fecha ISO → AAAA-MM-DD (sin depender de la zona del navegador). */
export function day(iso = '') {
  return /^\d{4}-\d{2}-\d{2}/.test(iso) ? iso.slice(0, 10) : ''
}

/** Filas a revisar antes de confiar: sujeto, emisor, validez y huella. `L(es, en)`. */
export function certRows(info, L = (es) => es) {
  if (!info) return []
  return [
    [L('Emitido para', 'Issued to'), info.subject || '—'],
    [L('Emitido por', 'Issued by'), info.self_signed ? L(`${info.issuer || '—'} (raíz, autofirmado)`, `${info.issuer || '—'} (root, self-signed)`) : info.issuer || '—'],
    [L('Válido', 'Valid'), `${day(info.not_before)} → ${day(info.not_after)}`],
    ['SHA-256', info.sha256 || '—'],
  ]
}

/** Archivo .pem/.crt/.cer → cuerpo de POST /tls/import: el texto PEM tal cual o el DER en base64. */
export function importPayload(bytes) {
  const u8 = bytes instanceof Uint8Array ? bytes : new Uint8Array(bytes)
  const head = new TextDecoder('ascii', { fatal: false }).decode(u8.subarray(0, Math.min(u8.length, 4096)))
  if (head.includes('-----BEGIN')) return { data: new TextDecoder('utf-8').decode(u8) }
  let bin = ''
  for (let i = 0; i < u8.length; i += 0x8000) bin += String.fromCharCode(...u8.subarray(i, i + 0x8000))
  return { data: btoa(bin) }
}

/** Aviso del token: qué permiso falta y qué deja de funcionar. `token` = last_test.token o api.token del backend. */
export function tokenHint(token, L = (es) => es) {
  if (!token?.missing) return ''
  const p = token.missing
  if (p === 'repo') return L('El token no tiene el permiso «repo»: solo verá repositorios públicos.', 'The token does not have the “repo” permission: it will only see public repositories.')
  if (token.required) return L(`Al token le falta el permiso «${p}».`, `The token lacks the “${p}” permission.`)
  return L(`Al token le falta el permiso «${p}»: no podrá leer merge requests ni pipelines.`, `The token lacks the “${p}” permission: it will not be able to read merge requests or pipelines.`)
}

/** Solo enlaces http(s) del backend (nunca javascript: ni otros esquemas). */
export function safeLink(url = '') {
  return /^https?:\/\/[^\s]+$/i.test(url) ? url : ''
}
