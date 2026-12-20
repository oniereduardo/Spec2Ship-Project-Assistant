// S2S-126: ruta de salida de una conexión de GitLab/GitHub (Sistema, Red concreta o Proxy).
// Funciones puras: el formulario, su validación (la misma que la del backend) y el payload de la API.

export const EGRESS_MODES = ['system', 'interface', 'proxy']
export const PROXY_AUTH = ['none', 'basic', 'digest', 'ntlm'] // ntlm: S2S-127 (NTLMv2)

const HOST_RE = /^(?=.{1,253}$)[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?(?:\.[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?)*$/
const IPV4_RE = /^(25[0-5]|2[0-4]\d|1?\d?\d)(\.(25[0-5]|2[0-4]\d|1?\d?\d)){3}$/
const IPV6_RE = /^\[?[0-9A-Fa-f:.]*:[0-9A-Fa-f:.]*\]?$/

/** Estado del formulario a partir de `item.egress` de la API (sin configuración = Sistema). */
export function routeForm(egress) {
  const e = egress && EGRESS_MODES.includes(egress.mode) ? egress : { mode: 'system' }
  const p = e.proxy || {}
  return {
    mode: e.mode,
    interface: e.interface || '',
    serverIp: e.server_ip || '',
    host: p.host || '',
    port: p.port ? String(p.port) : '',
    auth: PROXY_AUTH.includes(p.auth) ? p.auth : 'none',
    user: p.user || '',
    viaInterface: p.via_interface || '',
  }
}

/** Ruta para la API (PUT/POST /api/integrations). */
export function routePayload(f) {
  if (f.mode === 'interface') {
    const ip = (f.serverIp || '').trim()
    return { mode: 'interface', interface: f.interface, ...(ip ? { server_ip: ip } : {}) }
  }
  if (f.mode === 'proxy') {
    return {
      mode: 'proxy',
      proxy: {
        host: f.host.trim(),
        port: Number(f.port),
        auth: f.auth,
        user: f.auth === 'none' ? '' : f.user.trim(),
        via_interface: f.viaInterface || '',
      },
    }
  }
  return { mode: 'system' }
}

/** S2S-135: IP fija del servidor (opcional): solo una IPv4 o IPv6, sin nombre ni puerto. */
export function validIp(value) {
  const v = (value || '').trim().replace(/^\[(.*)\]$/, '$1')
  return IPV4_RE.test(v) || ((v.match(/:/g) || []).length >= 2 && IPV6_RE.test(v))   // «ip:puerto» no es IPv6
}

export function validHost(host) {
  const h = host.trim()
  if (!h || /:\/\/|\/|@/.test(h)) return false
  return IPV4_RE.test(h) || (h.includes(':') && IPV6_RE.test(h)) || HOST_RE.test(h)
}

/** Errores por campo (mismas claves que el backend: interface, proxy.host, proxy.port…). `L(es, en)`. */
export function validateRoute(f, { password = '', hasPassword = false } = {}, L = (es) => es) {
  const e = {}
  if (f.mode === 'interface' && !f.interface) e.interface = L('Elige una red del equipo', 'Choose a network on this computer')
  if (f.mode === 'interface' && (f.serverIp || '').trim() && !validIp(f.serverIp)) {
    e.server_ip = L('Escribe solo una IP (por ejemplo 10.50.0.204), sin nombre ni puerto',
      'Enter only an IP (for example 10.50.0.204), without a name or port')
  }
  if (f.mode !== 'proxy') return e
  if (!validHost(f.host)) {
    e['proxy.host'] = L('Escribe solo el nombre o la IP del proxy, sin http://, ruta ni usuario',
      'Enter only the proxy name or IP, without http://, path or user')
  }
  const port = Number(f.port)
  if (!/^\d+$/.test(String(f.port).trim()) || port < 1 || port > 65535) {
    e['proxy.port'] = L('El puerto del proxy va de 1 a 65535', 'The proxy port must be between 1 and 65535')
  }
  if (f.auth !== 'none') {
    const u = f.user.trim()
    if (!u || (f.auth === 'basic' && u.includes(':'))) {
      e['proxy.user'] = u ? L('Escribe el usuario del proxy (sin «:»)', 'Enter the proxy username (without “:”)')
        : L('Escribe el usuario del proxy', 'Enter the proxy username')
    } else if (f.auth === 'ntlm' && (u.endsWith('\\') || u.startsWith('@') || u.endsWith('@'))) {
      e['proxy.user'] = L('Escribe el usuario como DOMINIO\\usuario o usuario@dominio', 'Write the username as DOMAIN\\user or user@domain')
    }
    if (!password && !hasPassword) e['proxy.password'] = L('Escribe la contraseña del proxy', 'Enter the proxy password')
  }
  return e
}

/** Estado de una red elegida en este equipo: ok · down · noip · missing. */
export function interfaceStatus(id, interfaces) {
  const i = (interfaces || []).find((x) => x.id === id)
  if (!i) return 'missing'
  if (!i.up) return 'down'
  if (!(i.ipv4?.length || i.ipv6?.length)) return 'noip'
  return 'ok'
}

/** Aviso de política: hay una VPN activa y la ruta sale (o llega al proxy) por otra red. */
export function vpnBypass(f, interfaces) {
  const list = interfaces || []
  const vpnUp = list.some((i) => i.kind === 'vpn' && i.up)
  const chosen = f.mode === 'interface' ? f.interface : f.mode === 'proxy' ? f.viaInterface : ''
  if (!vpnUp || !chosen) return false
  const i = list.find((x) => x.id === chosen)
  return !!i && i.kind !== 'vpn'
}

/** Errores 422 por campo de la API (`detail: [{field, msg}]`) → { campo: mensaje }. */
export function apiFieldErrors(detail) {
  if (!Array.isArray(detail)) return {}
  const out = {}
  for (const d of detail) {
    const field = d?.field || (Array.isArray(d?.loc) && d.loc[1] === 'egress' ? d.loc.slice(2).join('.') : '')
    if (field && d.msg) out[field] = d.msg
  }
  return out
}

/** Texto corto de la ruta guardada, para la lista de conexiones y el resultado de la prueba. */
export function routeSummary(egress, L = (es) => es) {
  const f = routeForm(egress)
  if (f.mode === 'interface') return L(`Red ${f.interface}`, `Network ${f.interface}`)
  if (f.mode === 'proxy') {
    const via = f.viaInterface ? L(` por la red ${f.viaInterface}`, ` through network ${f.viaInterface}`) : ''
    return L(`Proxy ${f.host}:${f.port}${via}`, `Proxy ${f.host}:${f.port}${via}`)
  }
  return L('Sistema', 'System')
}

export const INTERFACE_KIND = {
  wifi: ['Wi-Fi', 'Wi-Fi'],
  ethernet: ['Ethernet', 'Ethernet'],
  vpn: ['VPN', 'VPN'],
  other: ['Otra', 'Other'],
}

// S2S-134: qué decir (y si ofrecer el botón) cuando la red elegida no tiene camino fuera de su subred porque una VPN
// de túnel completo se lleva todo el tráfico. `fix` viene de «Probar ruta».
export function routeFix(fix, L = (es) => es) {
  if (fix?.kind === "server-ip") {   // S2S-135: la VPN bloquea el DNS fuera del túnel (OpenVPN en Windows)
    return {
      text: L(
        `Tu VPN no deja preguntar al DNS por ${fix.interface} (en Windows, OpenVPN con «block-outside-dns»), pero el resto del tráfico sí puede salir por esa red. Escribe la IP del servidor en «IP del servidor», guarda y prueba otra vez: el certificado se sigue comprobando con su nombre.`,
        `Your VPN does not let DNS queries go through ${fix.interface} (on Windows, OpenVPN with “block-outside-dns”), but other traffic can still leave through that network. Enter the server IP in “Server IP”, save and test again: the certificate is still checked against its name.`,
      ),
      action: null,
      field: "server_ip",
    };
  }
  if (!fix || fix.kind !== "route") return null;
  const i = fix.interface;
  if (!fix.supported) {
    return {
      text: L(
        `Tu VPN se lleva todo el tráfico y el sistema no deja salir por ${i} fuera de su subred. Lo decide el cliente VPN: revisa si permite el acceso a la red local (túnel dividido) o usa un proxy alcanzable desde ${i}.`,
        `Your VPN takes all the traffic and the system does not let ${i} leave its subnet. The VPN client decides this: check whether it allows local network access (split tunnel) or use a proxy reachable from ${i}.`,
      ),
      action: null,
    };
  }
  if (fix.active) {
    return {
      text: L(
        `La ruta propia de ${i} está activa y aun así no hay camino: puede que la VPN bloquee con su cortafuegos el tráfico fuera del túnel.`,
        `The route of its own for ${i} is active and there is still no way out: the VPN may block traffic outside the tunnel with its firewall.`,
      ),
      action: null,
    };
  }
  if (fix.allowed) {
    return {
      text: L(
        `Ya permitiste salir por ${i}, pero su ruta propia no está activa (¿la red no tiene puerta de enlace?). Puedes volver a aplicarla.`,
        `You already allowed ${i}, but its route of its own is not active (does the network have no gateway?). You can apply it again.`,
      ),
      action: L("Volver a aplicar", "Apply again"),
    };
  }
  return {
    text: L(
      `Tu VPN manda todo el tráfico por su túnel y ${i} no tiene camino propio fuera de su subred. Spec2Ship puede añadir una ruta que solo usan sus conexiones por ${i}: la VPN y el resto de programas siguen igual. macOS pedirá tu contraseña de administrador una vez.`,
      `Your VPN sends all traffic through its tunnel and ${i} has no way out of its subnet. Spec2Ship can add a route used only by its connections through ${i}: the VPN and other programs stay the same. macOS will ask for your administrator password once.`,
    ),
    action: L(`Permitir salir por ${i} aunque haya VPN`, `Allow ${i} even with the VPN on`),
  };
}
