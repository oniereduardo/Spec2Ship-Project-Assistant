import { useCallback, useEffect, useState } from "react";
import { api } from "@/core/api";
import { useT } from "@/core/i18n";
import { Btn, Field, PasswordInput, Seg, inputStyle } from "@/shared/components/Form";
import { INTERFACE_KIND, interfaceStatus, routeFix, vpnBypass } from "../utils/egress";
import { safeLink, tokenHint } from "../utils/tls";
import TlsTrustBlock from "./TlsTrustBlock";

const box = (ok) => ({
  padding: "9px 12px",
  borderRadius: 8,
  border: `1px solid ${ok ? "rgba(47,182,124,.4)" : "rgba(240,82,82,.45)"}`,
  background: ok ? "rgba(47,182,124,.08)" : "rgba(240,82,82,.08)",
  color: ok ? "#2FB67C" : "#F05252",
  fontSize: 12.5,
  lineHeight: 1.5,
});

const AUTH_LABEL = { basic: "Basic", digest: "Digest", ntlm: "NTLM" };

const warnBox = {
  padding: "8px 10px",
  borderRadius: 8,
  border: "1px solid rgba(210,153,34,.45)",
  background: "rgba(210,153,34,.08)",
  color: "#D29922",
  fontSize: 12,
  lineHeight: 1.5,
};

/** S2S-126: «Salida» de una conexión de GitLab/GitHub: Sistema, Red concreta o Proxy (con su autenticación).
 *  `value` es el formulario de utils/egress (routeForm); `errors` usa las claves del backend (interface, proxy.host…). */
export default function EgressFields({
  value,
  onChange,
  errors = {},
  password,
  onPassword,
  hasPassword = false,
  onTest,
  testing = false,
  testResult = null,
  initialInterfaces = null,
  connId = "",
  apiBase = "",
  hintText = null,
  trusted = null,
  onTrustChanged,
}) {
  const { L } = useT();
  const [interfaces, setInterfaces] = useState(initialInterfaces);
  const [loadErr, setLoadErr] = useState("");
  const set = (patch) => onChange({ ...value, ...patch });

  const load = useCallback(async () => {
    setLoadErr("");
    try {
      const r = await api.get("/api/integrations/network/interfaces");
      setInterfaces(r.interfaces || []);
    } catch (e) {
      setLoadErr(e.message);
      setInterfaces([]);
    }
  }, []);
  useEffect(() => {
    if (value.mode !== "system" && interfaces === null) load();
  }, [value.mode, interfaces, load]);

  const kindLabel = (k) => {
    const pair = INTERFACE_KIND[k] || INTERFACE_KIND.other;
    return L(pair[0], pair[1]);
  };
  const optionText = (i) => {
    const ip = i.ipv4?.[0] || i.ipv6?.[0] || L("sin IP", "no IP");
    const kind = kindLabel(i.kind);
    const parts = [i.label.includes(i.id) ? i.label : `${i.label} (${i.id})`];
    if (!i.label.toLowerCase().includes(kind.toLowerCase())) parts.push(kind);
    parts.push(i.up ? ip : L("desactivada", "down"));
    return parts.join(" · ");
  };

  const ifaceOptions = (selected, optional = false) => {
    const list = interfaces || [];
    const missing = selected && !list.some((i) => i.id === selected);
    return (
      <>
        <option value="">
          {optional
            ? L("— Ninguna: la que elija el sistema —", "— None: the one the system picks —")
            : L("— Elige una red —", "— Choose a network —")}
        </option>
        {missing && (
          <option value={selected}>
            {L(`${selected} (no está en este equipo ahora)`, `${selected} (not on this computer now)`)}
          </option>
        )}
        {list.map((i) => (
          <option key={i.id} value={i.id}>
            {optionText(i)}
          </option>
        ))}
      </>
    );
  };

  const statusNote = (id) => {
    if (!id || interfaces === null) return null;
    const s = interfaceStatus(id, interfaces);
    if (s === "ok") return null;
    const text = {
      missing: L(
        "Esta red no está en el equipo ahora (¿VPN desconectada?). Mientras falte, la conexión fallará: nunca sale por otra red.",
        "This network is not on the computer now (VPN disconnected?). While it is missing the connection fails: it never uses another network.",
      ),
      down: L(
        "Esta red está desactivada: la conexión fallará hasta que se active.",
        "This network is down: the connection fails until it comes up.",
      ),
      noip: L(
        "Esta red no tiene dirección IP: la conexión fallará hasta que la tenga.",
        "This network has no IP address: the connection fails until it gets one.",
      ),
    }[s];
    return (
      <div role="status" data-testid="egress-iface-status" style={warnBox}>
        {text}
      </div>
    );
  };

  const needsAuth = value.auth !== "none";
  const bypass = interfaces && vpnBypass(value, interfaces);

  return (
    <fieldset
      data-testid="egress-fields"
      style={{ border: "1px solid var(--line, rgba(127,127,127,.25))", borderRadius: 10, padding: "10px 12px 12px", margin: 0, display: "flex", flexDirection: "column", gap: 10, minWidth: 0 }}
    >
      <legend style={{ fontSize: 12, fontWeight: 600, padding: "0 6px" }}>
        {L("Salida de red", "Network route")}
      </legend>
      <span style={{ fontSize: 11.5, color: "var(--muted)", lineHeight: 1.5 }}>
        {hintText ??
          L(
            "Por dónde sale esta conexión hacia su servidor (API y git fetch). Cada conexión tiene la suya; si falla, no se prueba otra.",
            "How this connection reaches its server (API and git fetch). Each connection has its own; if it fails, no other route is tried.",
          )}
      </span>
      <Seg
        label={L("Salida de red", "Network route")}
        value={value.mode}
        onChange={(mode) => set({ mode })}
        options={[
          ["system", L("Sistema", "System")],
          ["interface", L("Red concreta", "Specific network")],
          ["proxy", "Proxy"],
        ]}
      />

      {value.mode === "system" && (
        <span style={{ fontSize: 11.5, color: "var(--muted)" }}>
          {L(
            "Usa la red y el proxy del sistema, como hasta ahora.",
            "Uses the system network and proxy, as before.",
          )}
        </span>
      )}

      {value.mode === "interface" && (
        <>
          <Field label={L("Red", "Network")} error={errors.interface}>
            <select
              aria-label={L("Red de salida", "Outbound network")}
              value={value.interface}
              onChange={(e) => set({ interface: e.target.value })}
              style={inputStyle}
            >
              {ifaceOptions(value.interface)}
            </select>
          </Field>
          {statusNote(value.interface)}
          {/* S2S-135: si la VPN bloquea el DNS fuera del túnel, la IP del servidor evita preguntarlo */}
          <Field label={L("IP del servidor (opcional)", "Server IP (optional)")} error={errors.server_ip}>
            <input
              className="mono"
              aria-label={L("IP del servidor", "Server IP")}
              data-testid="egress-server-ip"
              value={value.serverIp || ""}
              onChange={(e) => set({ serverIp: e.target.value })}
              placeholder="10.50.0.204"
              autoComplete="off"
              style={inputStyle}
            />
          </Field>
          <span style={{ fontSize: 11.5, color: "var(--muted)", lineHeight: 1.45 }}>
            {L(
              "Solo si tu VPN bloquea el DNS fuera de su túnel. Con ella no se pregunta el nombre; el certificado se sigue comprobando con el nombre del servidor.",
              "Only if your VPN blocks DNS outside its tunnel. With it the name is not looked up; the certificate is still checked against the server name.",
            )}
          </span>
        </>
      )}

      {value.mode === "proxy" && (
        <>
          <div style={{ display: "grid", gridTemplateColumns: "1fr 110px", gap: 10 }}>
            <Field label={L("Proxy (nombre o IP)", "Proxy (name or IP)")} error={errors["proxy.host"]}>
              <input
                className="mono"
                value={value.host}
                onChange={(e) => set({ host: e.target.value })}
                placeholder={L("proxy.empresa.com", "proxy.company.com")}
                autoComplete="off"
                style={inputStyle}
              />
            </Field>
            <Field label={L("Puerto", "Port")} error={errors["proxy.port"]}>
              <input
                className="mono"
                inputMode="numeric"
                value={value.port}
                onChange={(e) => set({ port: e.target.value.replace(/\D/g, "").slice(0, 5) })}
                placeholder="8080"
                style={inputStyle}
              />
            </Field>
          </div>
          <label style={{ display: "flex", alignItems: "center", gap: 8, fontSize: 12 }}>
            <input
              type="checkbox"
              checked={needsAuth}
              onChange={(e) => set({ auth: e.target.checked ? "basic" : "none" })}
              style={{ accentColor: "var(--acc)" }}
            />
            {L("Requiere autenticación", "Requires authentication")}
          </label>
          {errors["proxy.auth"] && (
            <span role="alert" style={{ fontSize: 11.5, color: "var(--bad)" }}>{errors["proxy.auth"]}</span>
          )}
          {needsAuth && (
            <>
              <Seg
                label={L("Método de autenticación del proxy", "Proxy authentication method")}
                value={value.auth}
                onChange={(auth) => set({ auth })}
                options={[
                  ["basic", "Basic"],
                  ["digest", "Digest"],
                  ["ntlm", "NTLM"],
                ]}
              />
              <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: 10 }}>
                <Field
                  label={L("Usuario del proxy", "Proxy username")}
                  error={errors["proxy.user"]}
                  hint={
                    value.auth === "ntlm"
                      ? L("DOMINIO\\usuario o usuario@dominio", "DOMAIN\\user or user@domain")
                      : undefined
                  }
                >
                  <input
                    value={value.user}
                    onChange={(e) => set({ user: e.target.value })}
                    autoComplete="off"
                    style={inputStyle}
                  />
                </Field>
                <Field
                  label={L("Contraseña del proxy", "Proxy password")}
                  error={errors["proxy.password"]}
                  hint={hasPassword ? L("Vacía = conservar la guardada.", "Blank = keep the saved one.") : undefined}
                >
                  <PasswordInput
                    autoComplete="new-password"
                    value={password}
                    onChange={(e) => onPassword(e.target.value)}
                    placeholder={hasPassword ? L("•••••••• (guardada)", "•••••••• (saved)") : ""}
                  />
                </Field>
              </div>
            </>
          )}
          <Field
            label={L("Llegar al proxy por la red", "Reach the proxy through network")}
            error={errors["proxy.via_interface"]}
            hint={L(
              "Opcional. P. ej. la Ethernet física con la VPN activa.",
              "Optional. E.g. the physical Ethernet while the VPN is on.",
            )}
          >
            <select
              aria-label={L("Red para llegar al proxy", "Network to reach the proxy")}
              value={value.viaInterface}
              onChange={(e) => set({ viaInterface: e.target.value })}
              style={inputStyle}
            >
              {ifaceOptions(value.viaInterface, true)}
            </select>
          </Field>
          {statusNote(value.viaInterface)}
        </>
      )}

      {bypass && (
        <div role="note" data-testid="egress-vpn-warning" style={warnBox}>
          {L(
            "Hay una VPN activa y esta ruta sale por otra red. Puede ir contra la política de tu empresa, y algunos clientes VPN bloquean el tráfico fuera del túnel.",
            "A VPN is active and this route uses another network. It may go against your company policy, and some VPN clients block traffic outside the tunnel.",
          )}
        </div>
      )}
      {loadErr && (
        <span role="alert" style={{ fontSize: 11.5, color: "var(--bad)" }}>
          {L(`No se pudieron listar las redes: ${loadErr}`, `Could not list the networks: ${loadErr}`)}
        </span>
      )}

      <div style={{ display: "flex", gap: 8, alignItems: "center" }}>
        {value.mode !== "system" && (
          <Btn type="button" onClick={load} disabled={testing}>
            {L("Actualizar redes", "Refresh networks")}
          </Btn>
        )}
        {onTest && (
          <Btn type="button" onClick={onTest} loading={testing} disabled={testing} style={{ marginLeft: "auto" }}>
            {L("Probar ruta", "Test route")}
          </Btn>
        )}
      </div>

      {testResult && (
        <div role={testResult.ok ? "status" : "alert"} data-testid="egress-test-result" style={box(testResult.ok)}>
          <div style={{ color: testResult.error ? "#F05252" : "#2FB67C" }}>
            {testResult.error ? "✕ " : "✓ "}
            {testResult.error ||
              L(
                `Ruta correcta hacia ${testResult.host}:${testResult.port}`,
                `Route OK to ${testResult.host}:${testResult.port}`,
              )}
          </div>
          {testResult.latency_ms != null && (
            <div className="mono" style={{ fontSize: 11.5, marginTop: 4, color: "var(--muted)" }}>
              {[
                testResult.interface &&
                  L(
                    `red ${testResult.interface_label || testResult.interface}`,
                    `network ${testResult.interface_label || testResult.interface}`,
                  ),
                testResult.local_ip && L(`IP local ${testResult.local_ip}`, `local IP ${testResult.local_ip}`),
                testResult.dns?.length > 0 && L(`DNS de la red ${testResult.dns.join(", ")}`,
                  `network DNS ${testResult.dns.join(", ")}`),
                testResult.server_ip && L(`IP fija ${testResult.server_ip} (sin DNS)`,
                  `fixed IP ${testResult.server_ip} (no DNS)`),
                `${testResult.latency_ms} ms`,
                testResult.proxy_auth &&
                  (testResult.proxy_auth === "none"
                    ? L("proxy sin autenticación", "proxy without authentication")
                    : L(
                        `proxy ${AUTH_LABEL[testResult.proxy_auth] || testResult.proxy_auth} aceptado`,
                        `proxy ${AUTH_LABEL[testResult.proxy_auth] || testResult.proxy_auth} accepted`,
                      )),
              ]
                .filter(Boolean)
                .join(" · ")}
            </div>
          )}
          {testResult.api && (
            <div data-testid="egress-test-api" style={{ marginTop: 4, color: testResult.api.ok ? "#2FB67C" : "#F05252" }}>
              {testResult.api.ok ? "✓ " : "✕ "}
              {L("API por la misma ruta: ", "API through the same route: ")}
              {testResult.api.detail}
            </div>
          )}
          {testResult.api?.token && (
            <TokenHint token={testResult.api.token} />
          )}
          {!testResult.error && !testResult.api && testResult.stage === "route" && (
            <div style={{ marginTop: 4, color: "var(--muted)" }}>
              {L("Añade la clave para probar también la API.", "Add the token to also test the API.")}
            </div>
          )}
        </div>
      )}
      {testResult?.fix && <RouteFix fix={testResult.fix} onDone={onTest} />}
      {/* S2S-128: certificado de la conexión (confiar, dejar de confiar, importar) */}
      <TlsTrustBlock connId={connId} tls={testResult?.tls ?? null} trusted={trusted} apiBase={apiBase} onChanged={onTrustChanged} />
    </fieldset>
  );
}

/** S2S-134: la red elegida no tiene camino fuera de su subred (VPN de túnel completo): qué pasa y, en macOS, el
 *  botón que añade su ruta propia (diálogo de administrador una vez) y vuelve a probar. */
function RouteFix({ fix, onDone }) {
  const { L } = useT();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const info = routeFix(fix, L);
  if (!info) return null;
  const allow = async () => {
    setBusy(true);
    setError("");
    try {
      await api.post("/api/integrations/network/routes", { interface: fix.interface });
      onDone?.();
    } catch (e) {
      setError(e.message);
    } finally {
      setBusy(false);
    }
  };
  return (
    <div data-testid="egress-route-fix" style={{ padding: "8px 10px", borderRadius: 8, border: "1px solid rgba(210,153,34,.45)",
      background: "rgba(210,153,34,.08)", color: "#D29922", fontSize: 12, lineHeight: 1.5, display: "flex",
      flexDirection: "column", gap: 8 }}>
      <span>{info.text}</span>
      {info.action && (
        <div>
          <Btn type="button" onClick={allow} loading={busy} disabled={busy}>{info.action}</Btn>
        </div>
      )}
      {error && <span role="alert" style={{ color: "#F05252" }}>{error}</span>}
    </div>
  );
}

/** S2S-128: permiso que le falta al token y enlace para crear uno con los permisos marcados. */
export function TokenHint({ token }) {
  const { L } = useT();
  const text = tokenHint(token, L);
  if (!text) return null;
  const href = safeLink(token.create_url);
  return (
    <div data-testid="token-hint" style={{ ...warnBox, marginTop: 6 }}>
      {text}{" "}
      {href && (
        <a href={href} target="_blank" rel="noopener noreferrer" style={{ color: "inherit", textDecoration: "underline" }}>
          {L("Crear token con los permisos correctos", "Create a token with the right permissions")}
        </a>
      )}
    </div>
  );
}
