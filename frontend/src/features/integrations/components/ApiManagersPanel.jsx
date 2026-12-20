import { useMemo, useState } from 'react'
import { api } from '@/core/api'
import { useData, useToast } from '@/core/live'
import { useT } from '@/core/i18n'
import { useConfirm } from '@/shared/components/Confirm'
import { Btn, Field, Modal, Seg, inputStyle } from '@/shared/components/Form'
import Icon from '@/shared/components/Icons'
import PathBrowseButton from '@/shared/components/PathBrowseButton'
import EgressFields from './EgressFields'
import { apiFieldErrors, routeForm, routePayload, routeSummary, validateRoute } from '../utils/egress'

const PLATFORMS = [
  ['swagger_url', 'Swagger / OpenAPI', 'Swagger / OpenAPI'],
  ['wso2', 'WSO2 API Manager', 'WSO2 API Manager'],
  ['api_gateway', 'API Gateway', 'API Gateway'],
  ['file', 'Archivo local', 'Local file'],
]

const SECURITY_MODES = [
  ['none', 'Sin seguridad', 'None'],
  ['wso2_is', 'WSO2 Identity Server', 'WSO2 Identity Server'],
  ['oauth2_client_credentials', 'OAuth2 Client Credentials', 'OAuth2 Client Credentials'],
  ['oauth2_password', 'OAuth2 Password (IdP)', 'OAuth2 Password (IdP)'],
  ['bearer', 'Bearer Token', 'Bearer Token'],
  ['api_key', 'API Key', 'API Key'],
  ['basic', 'HTTP Basic', 'HTTP Basic'],
]

const SECRET_META = {
  token: ['Token Bearer', 'Bearer token', 'password'],
  api_key: ['API Key', 'API Key', 'password'],
  username: ['Usuario IdP', 'IdP username', 'text'],
  password: ['Contraseña IdP', 'IdP password', 'password'],
  client_id: ['Client ID (IdP)', 'Client ID (IdP)', 'text'],
  client_secret: ['Client Secret (IdP)', 'Client Secret (IdP)', 'password'],
  am_username: ['Usuario AM', 'AM username', 'text'],
  am_password: ['Contraseña AM', 'AM password', 'password'],
  am_client_id: ['Client ID (AM)', 'Client ID (AM)', 'text'],
  am_client_secret: ['Client Secret (AM)', 'Client Secret (AM)', 'password'],
}

const AM_SECRET_FIELDS = ['am_username', 'am_password', 'am_client_id', 'am_client_secret']

function secretsForSecurity(secType) {
  if (secType === 'wso2_is') return ['username', 'password', 'client_id', 'client_secret']
  if (secType === 'bearer') return ['token']
  if (secType === 'api_key') return ['api_key']
  if (secType === 'basic') return ['username', 'password']
  if (secType === 'oauth2_client_credentials') return ['client_id', 'client_secret']
  if (secType === 'oauth2_password') return ['username', 'password', 'client_id', 'client_secret']
  return []
}

const list = (s) => [...new Set(String(s ?? '').split(/[,\n]/).map((x) => x.trim()).filter(Boolean))]
const lines = (s) => String(s ?? '').split('\n').map((x) => x.trim()).filter(Boolean)

function ApiManagerModal({ manager, projects, agents, onClose, onSaved }) {
  const { L } = useT()
  const toast = useToast()
  const [current, setCurrent] = useState(manager ?? {})
  const editing = !!current?.id
  const m = current
  const sec0 = m.security ?? {}
  const w0 = m.wso2 ?? {}
  const [f, setF] = useState({
    name: m.name ?? '',
    description: m.description ?? '',
    project_id: m.project_id ?? projects[0]?.id ?? '',
    platform: m.platform ?? 'swagger_url',
    graph_role: m.graph_role ?? 'consumer',
    base_url: m.base_url ?? '',
    spec_url: m.spec_url ?? '',
    spec_file: m.spec_file ?? '',
    verify_tls: m.verify_tls ?? true,
    auto_sync_graph: m.auto_sync_graph ?? true,
    auto_plan_new_endpoints: m.auto_plan_new_endpoints ?? false,
    sec_type: sec0.type ?? (m.platform === 'wso2' ? 'wso2_is' : 'none'),
    idp_name: sec0.idp_name ?? '',
    token_url: sec0.token_url ?? '',
    scope: sec0.scope ?? '',
    api_key_name: sec0.api_key_name ?? 'X-API-Key',
    api_key_in: sec0.api_key_in ?? 'header',
    am_url: w0.am_url ?? '',
    is_url: w0.is_url ?? '',
    token_path: w0.token_path ?? '/oauth2/token',
    api_id: w0.api_id ?? '',
    w_scope: w0.scope ?? 'openid apim:subscribe apim:api_view profile email',
    environment: w0.environment ?? 'Default',
    dirs: (m.scan?.dirs ?? []).join(', '),
    strip: (m.scan?.strip_prefixes ?? []).join(', '),
    ignore: (m.scan?.ignore ?? []).join('\n'),
    agent: m.plan?.agent ?? '',
    priority: m.plan?.priority ?? 'medium',
    subtasks: (m.plan?.subtasks ?? []).map((x) => (x.agent ? `${x.title} | ${x.agent}` : x.title)).join('\n'),
  })
  const [secValues, setSecValues] = useState({})
  const [clearSec, setClearSec] = useState([])
  const [busy, setBusy] = useState(false)
  const [route, setRoute] = useState(() => routeForm(m.egress))
  const [proxyPassword, setProxyPassword] = useState('')
  const [routeErr, setRouteErr] = useState({})
  const [routeTest, setRouteTest] = useState(null)
  const [testingRoute, setTestingRoute] = useState(false)

  const set = (k) => (v) => setF((o) => ({
    ...o,
    [k]: v?.target ? (v.target.type === 'checkbox' ? v.target.checked : v.target.value) : v,
  }))
  const stored = m.secrets ?? {}
  const idpSecFields = secretsForSecurity(f.sec_type)
  const allowedSecFields = [...idpSecFields, ...(f.platform === 'wso2' ? AM_SECRET_FIELDS : [])]
  const hasNetwork = f.platform !== 'file' || Boolean(f.base_url.trim())

  const persist = async () => {
    if (!f.project_id) {
      toast(L('Elige un proyecto', 'Choose a project'), '', true)
      return null
    }
    if (hasNetwork) {
      const rErr = validateRoute(route, { password: proxyPassword, hasPassword: !!m.egress?.proxy?.has_password }, L)
      setRouteErr(rErr)
      if (Object.keys(rErr).length) return null
    } else {
      setRouteErr({})
    }
    const body = {
      name: f.name.trim() || undefined,
      description: f.description,
      project_id: f.project_id,
      platform: f.platform,
      graph_role: f.graph_role,
      base_url: f.base_url.trim(),
      spec_url: f.spec_url.trim(),
      spec_file: f.spec_file.trim(),
      verify_tls: !!f.verify_tls,
      auto_sync_graph: !!f.auto_sync_graph,
      auto_plan_new_endpoints: !!f.auto_plan_new_endpoints,
      security: {
        type: f.sec_type,
        idp_name: f.idp_name.trim(),
        token_url: f.token_url.trim(),
        scope: f.scope.trim(),
        api_key_name: f.api_key_name.trim() || 'X-API-Key',
        api_key_in: f.api_key_in,
        extra_headers: sec0.extra_headers ?? {},
      },
      wso2: {
        am_url: f.am_url.trim(),
        is_url: f.is_url.trim(),
        token_path: f.token_path.trim() || '/oauth2/token',
        api_id: f.api_id.trim(),
        scope: f.w_scope.trim(),
        fallback_scope: w0.fallback_scope ?? 'openid profile email',
        environment: f.environment.trim() || 'Default',
      },
      scan: { dirs: list(f.dirs), strip_prefixes: list(f.strip), ignore: lines(f.ignore) },
      plan: {
        agent: f.agent.trim(),
        priority: f.priority,
        subtasks: lines(f.subtasks).map((ln) => {
          const [title, agent] = ln.split('|').map((x) => x.trim())
          return { title, agent: agent ?? '' }
        }),
      },
      secrets: Object.fromEntries(Object.entries(secValues).filter(([k, v]) => v && allowedSecFields.includes(k))),
      clear_secrets: clearSec,
      ...(hasNetwork ? { egress: routePayload(route), ...(proxyPassword ? { proxy_password: proxyPassword } : {}) } : {}),
    }
    const saved = editing
      ? await api.put(`/api/api-managers/${encodeURIComponent(m.id)}`, body)
      : await api.post('/api/api-managers', body)
    setCurrent(saved)
    setProxyPassword('')
    return saved
  }

  const save = async (e) => {
    e?.preventDefault()
    setBusy(true)
    try {
      const saved = await persist()
      if (!saved) return
      toast(
        editing ? L('Integración guardada', 'Integration saved') : L('API Manager conectado', 'API Manager connected'),
        L('Credenciales guardadas en el llavero del sistema', 'Credentials stored in the system keychain'),
      )
      onSaved?.()
      onClose()
    } catch (err) {
      const fields = apiFieldErrors(err.detail)
      if (Object.keys(fields).length) setRouteErr(fields)
      toast(L('No se pudo guardar', 'Could not save'), err.message, true)
    } finally {
      setBusy(false)
    }
  }

  const testRoute = async () => {
    setRouteTest(null)
    setTestingRoute(true)
    try {
      const saved = await persist()
      if (!saved) return
      onSaved?.()
      setRouteTest(await api.post(`/api/api-managers/${encodeURIComponent(saved.id)}/egress/test`, {}))
    } catch (err) {
      const fields = apiFieldErrors(err.detail)
      if (Object.keys(fields).length) setRouteErr(fields)
      else setRouteTest({ ok: false, error: err.message })
    } finally {
      setTestingRoute(false)
    }
  }

  const grid2 = { display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(220px, 1fr))', gap: 10 }
  const sectionCard = {
    border: '1px solid var(--line)',
    borderRadius: 10,
    padding: 12,
    display: 'flex',
    flexDirection: 'column',
    gap: 10,
    background: 'var(--bg)',
  }
  const renderSecretGrid = (keys) => (
    <div style={grid2}>
      {keys.map((k) => {
        const [es, en, itype] = SECRET_META[k]
        return (
          <Field
            key={k}
            label={L(es, en)}
            hint={stored[k] && !clearSec.includes(k)
              ? <span>{L('guardado', 'stored')} · <button type="button" className="hv" onClick={() => setClearSec((c) => [...c, k])} style={{ color: '#F05252', fontSize: 11 }}>{L('quitar', 'remove')}</button></span>
              : clearSec.includes(k) ? L('se quitará al guardar', 'will be removed on save') : null}
          >
            <input
              type={itype}
              autoComplete="off"
              className="mono"
              value={secValues[k] ?? ''}
              onChange={(e) => {
                setSecValues((o) => ({ ...o, [k]: e.target.value }))
                setClearSec((c) => c.filter((x) => x !== k))
              }}
              placeholder={stored[k] ? `•••••••• ${L('(sin cambios)', '(unchanged)')}` : ''}
              style={inputStyle}
            />
          </Field>
        )
      })}
    </div>
  )

  return (
    <Modal
      title={editing ? L(`Editar ${m.name}`, `Edit ${m.name}`) : L('Conectar API Manager o Swagger', 'Connect API Manager or Swagger')}
      kicker={L('Integrador de contratos API · Grafo Neuronal', 'API contract integrator · Neural Graph')}
      onClose={onClose}
      width={760}
      footer={<>
        <span className="mono" style={{ fontSize: 10.5, color: 'var(--muted)' }}>
          {L('Los secretos se guardan en el llavero y nunca se exponen a agentes ni UI', 'Secrets are kept in the keychain and never exposed to agents or UI')}
        </span>
        <span style={{ marginLeft: 'auto' }} />
        <Btn type="button" onClick={onClose}>{L('Cancelar', 'Cancel')}</Btn>
        <Btn primary type="submit" form="apim-form" loading={busy}>{editing ? L('Guardar', 'Save') : L('Conectar', 'Connect')}</Btn>
      </>}
    >
      <form id="apim-form" onSubmit={save} style={{ display: 'flex', flexDirection: 'column', gap: 12 }}>
        {/* 1. Proyecto y plataforma */}
        <div style={sectionCard}>
          <div>
            <div style={{ fontSize: 12.5, fontWeight: 600 }}>{L('1. Proyecto y plataforma', '1. Project & platform')}</div>
            <div style={{ fontSize: 11.5, color: 'var(--muted)', marginTop: 2 }}>
              {L('Define a qué proyecto pertenece el contrato y qué plataforma lo aloja.', 'Choose which project owns this contract and where it is hosted.')}
            </div>
          </div>
          <div style={grid2}>
            <Field label={L('Proyecto', 'Project')}>
              <select value={f.project_id} onChange={set('project_id')} style={inputStyle}>
                <option value="">{L('elige…', 'choose…')}</option>
                {projects.map((p) => <option key={p.id} value={p.id}>{p.name ?? p.id}</option>)}
              </select>
            </Field>
            <Field label={L('Nombre', 'Name')} hint={L('opcional', 'optional')}>
              <input value={f.name} onChange={set('name')} placeholder={L('API Manager · Proyecto', 'API Manager · Project')} style={inputStyle} />
            </Field>
          </div>
          <div style={grid2}>
            <Field group label={L('Plataforma', 'Platform')}>
              <Seg
                label={L('Plataforma', 'Platform')}
                value={f.platform}
                onChange={(val) => setF((o) => ({
                  ...o,
                  platform: val,
                  sec_type: val === 'wso2' && o.sec_type === 'none' ? 'wso2_is' : o.sec_type,
                }))}
                options={PLATFORMS.map(([id, es, en]) => [id, L(es, en)])}
              />
            </Field>
            <Field group label={L('Rol en el Grafo Neuronal', 'Neural Graph role')}>
              <Seg
                label={L('Rol', 'Role')}
                value={f.graph_role}
                onChange={set('graph_role')}
                options={[
                  ['consumer', L('Consumidor (Frontend/App)', 'Consumer (Frontend/App)')],
                  ['provider', L('Proveedor (Backend)', 'Provider (Backend)')],
                ]}
              />
            </Field>
          </div>
        </div>

        {/* 2. API Manager / Origen del contrato */}
        <div style={sectionCard} data-testid="apim-source-section">
          <div style={{ display: 'flex', alignItems: 'center', gap: 8, flexWrap: 'wrap' }}>
            <div style={{ flex: 1, minWidth: 220 }}>
              <div style={{ fontSize: 12.5, fontWeight: 600 }}>
                {f.platform === 'wso2'
                  ? L('2. WSO2 API Manager (descarga del contrato)', '2. WSO2 API Manager (contract download)')
                  : f.platform === 'file'
                    ? L('2. Archivo local del contrato', '2. Local contract file')
                    : L('2. Servidor OpenAPI / API Gateway', '2. OpenAPI / API Gateway server')}
              </div>
              <div style={{ fontSize: 11.5, color: 'var(--muted)', marginTop: 2 }}>
                {f.platform === 'wso2'
                  ? L(
                      'Configuración exclusiva del API Manager (DevPortal/Publisher) para consultar y descargar el contrato OpenAPI.',
                      'Settings exclusively for WSO2 API Manager (DevPortal/Publisher) to query and download the OpenAPI contract.',
                    )
                  : L(
                      'Ubicación del contrato OpenAPI/Swagger y URL base usada para probar endpoints en vivo.',
                      'Location of the OpenAPI/Swagger contract and base URL used for live endpoint probes.',
                    )}
              </div>
            </div>
            {f.platform === 'wso2' && stored.dcr_client_id && (
              <span className="mono" style={{ fontSize: 10.5, padding: '2px 7px', borderRadius: 5, background: 'rgba(47,182,124,.12)', color: '#2FB67C' }}>
                {L('Cliente DCR guardado', 'DCR client saved')}
              </span>
            )}
          </div>

          {(f.platform === 'swagger_url' || f.platform === 'api_gateway') && (
            <div style={grid2}>
              <Field label={L('URL del contrato OpenAPI / Swagger', 'OpenAPI / Swagger spec URL')} hint="http(s)://…/v3/api-docs">
                <input className="mono" value={f.spec_url} onChange={set('spec_url')} placeholder="https://api.example.com/v3/api-docs" style={inputStyle} />
              </Field>
              <Field label={L('URL base para probar endpoints', 'Base URL for live endpoint probes')} hint={L('opcional; si está vacía se infiere del contrato', 'optional; inferred from spec if empty')}>
                <input className="mono" value={f.base_url} onChange={set('base_url')} placeholder="https://gateway.example.com/api/v1" style={inputStyle} />
              </Field>
            </div>
          )}

          {f.platform === 'file' && (
            <div style={grid2}>
              <Field label={L('Archivo del contrato', 'Contract file')} hint={L('ruta relativa al proyecto o absoluta', 'project-relative or absolute path')}>
                <div style={{ display: 'flex', gap: 6 }}>
                  <input className="mono" value={f.spec_file} onChange={set('spec_file')} placeholder="docs/openapi.json" style={{ ...inputStyle, flex: 1 }} />
                  <PathBrowseButton
                    mode="file"
                    value={f.spec_file}
                    projectId={f.project_id}
                    relativeToProject={!!f.project_id}
                    extensions={['json', 'yaml', 'yml']}
                    onSelect={(selected) => set('spec_file')(selected)}
                    title={L('Selecciona el archivo OpenAPI / Swagger', 'Select OpenAPI / Swagger file')}
                  />
                </div>
              </Field>
              <Field label={L('URL base para probar endpoints', 'Base URL for live endpoint probes')} hint={L('opcional', 'optional')}>
                <input className="mono" value={f.base_url} onChange={set('base_url')} placeholder="http://localhost:8080" style={inputStyle} />
              </Field>
            </div>
          )}

          {f.platform === 'wso2' && (
            <>
              <div style={grid2}>
                <Field label="WSO2 API Manager URL">
                  <input className="mono" value={f.am_url} onChange={set('am_url')} placeholder="https://am.company.com" style={inputStyle} />
                </Field>
                <Field label="API ID">
                  <input className="mono" value={f.api_id} onChange={set('api_id')} placeholder="xxxxxxxx-xxxx-xxxx-xxxx-xxxxxxxxxxxx" style={inputStyle} />
                </Field>
                <Field label={L('Entorno (Gateway)', 'Environment (Gateway)')}>
                  <input className="mono" value={f.environment} onChange={set('environment')} placeholder="Default" style={inputStyle} />
                </Field>
                <Field label={L('URL base del Gateway', 'Gateway base URL')} hint={L('opcional para pruebas en vivo', 'optional for live probes')}>
                  <input className="mono" value={f.base_url} onChange={set('base_url')} placeholder="https://gw.company.com/api/1.0" style={inputStyle} />
                </Field>
              </div>
              <div style={{ borderTop: '1px solid var(--line)', paddingTop: 10, display: 'flex', flexDirection: 'column', gap: 8 }}>
                <div>
                  <div style={{ fontSize: 12, fontWeight: 600 }}>
                    {L('Credenciales del API Manager (DevPortal / Publisher)', 'API Manager credentials (DevPortal / Publisher)')}
                  </div>
                  <div style={{ fontSize: 11, color: 'var(--muted)', marginTop: 2 }}>
                    {L(
                      'Cuenta con permiso para consultar el contrato en WSO2 AM (y registrar cliente DCR). Si queda vacío, se reutilizan las del IdP.',
                      'Account allowed to fetch the contract in WSO2 AM (and register a DCR client). If left blank, IdP credentials are reused.',
                    )}
                  </div>
                </div>
                {renderSecretGrid(AM_SECRET_FIELDS)}
              </div>
            </>
          )}
        </div>

        {/* 3. Proveedor de Identidad (IdP) y seguridad de la API */}
        <div style={sectionCard} data-testid="apim-idp-section">
          <div>
            <div style={{ fontSize: 12.5, fontWeight: 600 }}>
              {L('3. Proveedor de Identidad (IdP) y seguridad de la API', '3. Identity Provider (IdP) & API security')}
            </div>
            <div style={{ fontSize: 11.5, color: 'var(--muted)', marginTop: 2 }}>
              {L(
                'Autenticación contra el Identity Server (WSO2 IS, Keycloak, Auth0…) usada para emitir tokens y probar endpoints en vivo.',
                'Authentication against the Identity Server (WSO2 IS, Keycloak, Auth0…) used to issue tokens and run live endpoint probes.',
              )}
            </div>
          </div>

          <div style={grid2}>
            <Field label={L('Tipo de seguridad', 'Security type')}>
              <select value={f.sec_type} onChange={set('sec_type')} style={inputStyle}>
                {SECURITY_MODES.map(([id, es, en]) => <option key={id} value={id}>{L(es, en)}</option>)}
              </select>
            </Field>
            <Field label={L('Proveedor de identidad', 'Identity provider')} hint={L('opcional (WSO2 IS, Keycloak, Auth0, Okta…)', 'optional (WSO2 IS, Keycloak, Auth0, Okta…)')}>
              <input value={f.idp_name} onChange={set('idp_name')} placeholder="WSO2 Identity Server / Keycloak" style={inputStyle} />
            </Field>
          </div>

          {f.sec_type === 'wso2_is' && (
            <>
              <div style={grid2}>
                <Field label="WSO2 Identity Server URL" hint={L('opcional; si está vacía usa la URL del API Manager', 'optional; defaults to API Manager URL')}>
                  <input className="mono" value={f.is_url} onChange={set('is_url')} placeholder="https://is.company.com" style={inputStyle} />
                </Field>
                <Field label={L('Ruta de token', 'Token path')}>
                  <input className="mono" value={f.token_path} onChange={set('token_path')} placeholder="/oauth2/token" style={inputStyle} />
                </Field>
              </div>
              <Field label="Scope">
                <input className="mono" value={f.w_scope} onChange={set('w_scope')} placeholder="openid apim:subscribe apim:api_view profile email" style={inputStyle} />
              </Field>
            </>
          )}

          {(f.sec_type === 'oauth2_client_credentials' || f.sec_type === 'oauth2_password') && (
            <div style={grid2}>
              <Field label={L('URL del token (IdP)', 'Token URL (IdP)')}>
                <input className="mono" value={f.token_url} onChange={set('token_url')} placeholder="https://idp.company.com/oauth2/token" style={inputStyle} />
              </Field>
              <Field label="Scope" hint={L('opcional', 'optional')}>
                <input className="mono" value={f.scope} onChange={set('scope')} placeholder="openid profile api:read" style={inputStyle} />
              </Field>
            </div>
          )}

          {f.sec_type === 'api_key' && (
            <div style={grid2}>
              <Field label={L('Nombre de cabecera / parámetro', 'Header / query param name')}>
                <input className="mono" value={f.api_key_name} onChange={set('api_key_name')} placeholder="X-API-Key" style={inputStyle} />
              </Field>
              <Field group label={L('Ubicación', 'Location')}>
                <Seg label={L('Ubicación', 'Location')} value={f.api_key_in} onChange={set('api_key_in')} options={[['header', 'Header'], ['query', 'Query']]} />
              </Field>
            </div>
          )}

          {idpSecFields.length > 0 && renderSecretGrid(idpSecFields)}
        </div>

        {hasNetwork && (
          <EgressFields
            value={route}
            onChange={(r) => {
              setRoute(r)
              setRouteTest(null)
            }}
            errors={routeErr}
            password={proxyPassword}
            onPassword={setProxyPassword}
            hasPassword={!!m.egress?.proxy?.has_password}
            onTest={testRoute}
            testing={testingRoute || busy}
            testResult={routeTest}
            connId={m.id || ''}
            apiBase={m.id ? `/api/api-managers/${encodeURIComponent(m.id)}` : ''}
            hintText={L(
              'Por dónde sale este integrador hacia el contrato, el IdP y las pruebas en vivo. Si falla, no se prueba otra salida.',
              'How this integrator reaches the contract, IdP, and live endpoint probes. If it fails, no other route is tried.',
            )}
            trusted={m.tls_trusted ?? null}
            onTrustChanged={(trusted) => {
              setCurrent((prev) => ({ ...prev, tls_trusted: trusted }))
              onSaved?.()
              testRoute()
            }}
          />
        )}

        <div style={{ display: 'flex', gap: 16, flexWrap: 'wrap', fontSize: 12 }}>
          <label style={{ display: 'flex', gap: 7, alignItems: 'center', cursor: 'pointer' }}>
            <input type="checkbox" checked={f.auto_sync_graph} onChange={set('auto_sync_graph')} />
            {L('Alimentar el Grafo Neuronal al sincronizar', 'Feed Neural Memory Graph on sync')}
          </label>
          <label style={{ display: 'flex', gap: 7, alignItems: 'center', cursor: 'pointer' }}>
            <input type="checkbox" checked={f.auto_plan_new_endpoints} onChange={set('auto_plan_new_endpoints')} />
            {L('Planificar automáticamente tareas para endpoints nuevos', 'Auto-plan tasks for new endpoints')}
          </label>
        </div>

        <details style={{ border: '1px solid var(--line)', borderRadius: 8, padding: '8px 12px' }}>
          <summary style={{ cursor: 'pointer', fontSize: 12, color: 'var(--muted)' }}>
            {L('Opciones avanzadas de escaneo y plantilla de tareas', 'Advanced scan & task planning template')}
          </summary>
          <div style={{ display: 'flex', flexDirection: 'column', gap: 10, marginTop: 10 }}>
            <div style={grid2}>
              <Field label={L('Carpetas a revisar', 'Folders to scan')}><input className="mono" value={f.dirs} onChange={set('dirs')} placeholder="lib, frontend/src" style={inputStyle} /></Field>
              <Field label={L('Prefijos a quitar', 'Prefixes to strip')}><input className="mono" value={f.strip} onChange={set('strip')} placeholder="/gateway/v1" style={inputStyle} /></Field>
            </div>
            <Field label={L('Ignorar (regex por línea)', 'Ignore (regex per line)')}><textarea rows={2} className="mono" value={f.ignore} onChange={set('ignore')} placeholder={'^GET /actuator\n/health$'} style={{ ...inputStyle, resize: 'vertical' }} /></Field>
            <div style={grid2}>
              <Field label={L('Agente por defecto', 'Default agent')}>
                <select value={f.agent} onChange={set('agent')} style={inputStyle}>
                  <option value="">{L('Sin asignar', 'Unassigned')}</option>
                  {[...new Set([...agents, f.agent].filter(Boolean))].map((a) => <option key={a} value={a}>{a}</option>)}
                </select>
              </Field>
              <Field group label={L('Prioridad', 'Priority')}>
                <Seg label={L('Prioridad', 'Priority')} value={f.priority} onChange={set('priority')} options={[['low', L('Baja', 'Low')], ['medium', L('Media', 'Medium')], ['high', L('Alta', 'High')]]} />
              </Field>
            </div>
            <Field label={L('Subtareas por capa («Título | Agente»)', 'Subtasks per layer (“Title | Agent”)')}>
              <textarea rows={3} className="mono" value={f.subtasks} onChange={set('subtasks')} placeholder={'Modelos y cliente API: {endpoints} | Antigravity\nPruebas de {tag} | OpenCode'} style={{ ...inputStyle, resize: 'vertical' }} />
            </Field>
            {hasNetwork && (
              <label style={{ display: 'flex', gap: 8, alignItems: 'center', fontSize: 12, color: '#D29922' }}>
                <input type="checkbox" checked={!f.verify_tls} onChange={(e) => setF((o) => ({ ...o, verify_tls: !e.target.checked }))} />
                {L(
                  'Omitir verificación TLS (solo entornos dev; preferible confiar en el certificado en Salida de red)',
                  'Skip TLS verification (dev environments only; prefer trusting the certificate under Network route)',
                )}
              </label>
            )}
          </div>
        </details>
      </form>
    </Modal>
  )
}

function LiveProbeBox({ manager, suggestedEndpoints }) {
  const { L } = useT()
  const [method, setMethod] = useState('GET')
  const [path, setPath] = useState(suggestedEndpoints[0]?.path ?? '/api/v1/health')
  const [queryText, setQueryText] = useState('')
  const [bodyText, setBodyText] = useState('')
  const [busy, setBusy] = useState(false)
  const [res, setRes] = useState(null)
  const [err, setErr] = useState('')

  const runProbe = async (e) => {
    e?.preventDefault()
    setBusy(true)
    setErr('')
    try {
      const query_params = {}
      for (const pair of queryText.split('&').map((s) => s.trim()).filter(Boolean)) {
        const [k, ...rest] = pair.split('=')
        if (k) query_params[k.trim()] = rest.join('=').trim()
      }
      let body = null
      if (bodyText.trim() && method !== 'GET' && method !== 'HEAD') {
        try { body = JSON.parse(bodyText) } catch { body = bodyText }
      }
      const r = await api.post(`/api/api-managers/${encodeURIComponent(manager.id)}/probe-endpoint`, {
        method,
        path: path.trim(),
        query_params,
        body,
      })
      setRes(r)
    } catch (e2) {
      setErr(e2.message)
      setRes(null)
    } finally {
      setBusy(false)
    }
  }

  return (
    <form onSubmit={runProbe} style={{ border: '1px solid var(--line)', borderRadius: 8, padding: 10, background: 'var(--elev)', display: 'flex', flexDirection: 'column', gap: 8 }}>
      <div style={{ display: 'flex', gap: 6, flexWrap: 'wrap', alignItems: 'center' }}>
        <select value={method} onChange={(e) => setMethod(e.target.value)} className="mono" style={{ ...inputStyle, width: 92, padding: '6px 8px' }}>
          {['GET', 'POST', 'PUT', 'PATCH', 'DELETE'].map((m) => <option key={m} value={m}>{m}</option>)}
        </select>
        <input
          className="mono"
          list={`apim-eps-${manager.id}`}
          value={path}
          onChange={(e) => setPath(e.target.value)}
          placeholder="/api/v1/resource"
          style={{ ...inputStyle, flex: '1 1 220px', padding: '6px 8px' }}
        />
        <datalist id={`apim-eps-${manager.id}`}>
          {suggestedEndpoints.slice(0, 60).map((ep) => <option key={ep.signature} value={ep.path} />)}
        </datalist>
        <input
          className="mono"
          value={queryText}
          onChange={(e) => setQueryText(e.target.value)}
          placeholder="page=1&limit=10"
          style={{ ...inputStyle, width: 150, padding: '6px 8px' }}
        />
        <Btn primary type="submit" loading={busy}>{L('Ejecutar prueba', 'Run probe')}</Btn>
      </div>
      {method !== 'GET' && method !== 'HEAD' && (
        <textarea
          rows={3}
          className="mono"
          value={bodyText}
          onChange={(e) => setBodyText(e.target.value)}
          placeholder='{"amount": 100}'
          style={{ ...inputStyle, fontSize: 11.5, resize: 'vertical' }}
        />
      )}
      {err && <div style={{ fontSize: 12, color: '#F05252' }}>{err}</div>}
      {res && (
        <div style={{ display: 'flex', flexDirection: 'column', gap: 6 }}>
          <div className="mono" style={{ fontSize: 11.5, display: 'flex', gap: 10, flexWrap: 'wrap', alignItems: 'center' }}>
            <span style={{ color: res.ok ? '#2FB67C' : '#F05252', fontWeight: 700 }}>HTTP {res.status_code || 'ERR'}</span>
            <span style={{ color: 'var(--muted)' }}>{res.duration_ms} ms</span>
            <span style={{ color: 'var(--muted)' }}>auth={res.auth_type}</span>
            <span className="trunc" style={{ color: 'var(--muted)', maxWidth: 360 }} title={res.url}>{res.url}</span>
          </div>
          {res.error && <div style={{ fontSize: 12, color: '#F05252' }}>{res.error}</div>}
          <pre className="mono" style={{ margin: 0, padding: 8, borderRadius: 6, background: 'var(--bg)', border: '1px solid var(--line)', fontSize: 11, maxHeight: 200, overflow: 'auto' }}>
            {res.response_json !== null && res.response_json !== undefined
              ? JSON.stringify(res.response_json, null, 2)
              : (res.response_text || L('(sin cuerpo)', '(empty body)'))}
          </pre>
        </div>
      )}
    </form>
  )
}

export default function ApiManagersPanel() {
  const { L } = useT()
  const toast = useToast()
  const confirm = useConfirm()
  const { data, reload } = useData('/api/api-managers', ['integration', 'mcp', 'graph'])
  const { data: projs } = useData('/api/projects', ['project'])
  const { data: agentsData } = useData('/api/agents/config', ['agent'])

  const [modal, setModal] = useState(null)
  const [busyId, setBusyId] = useState('')
  const [expanded, setExpanded] = useState(null)
  const [probeOpen, setProbeOpen] = useState({})
  const [syncOut, setSyncOut] = useState({})
  const [allowDcrById, setAllowDcrById] = useState({})
  const [filterProj, setFilterProj] = useState('')

  const projects = Array.isArray(projs) ? projs : []
  const agents = useMemo(() => (agentsData?.agents ?? []).map((a) => a.name).filter(Boolean), [agentsData])
  const managers = useMemo(() => {
    const all = data?.managers ?? []
    return filterProj ? all.filter((m) => m.project_id === filterProj) : all
  }, [data, filterProj])
  const projById = useMemo(() => Object.fromEntries(projects.map((p) => [p.id, p])), [projects])

  const migrateLegacy = async () => {
    setBusyId('__migrate')
    try {
      const r = await api.post('/api/api-managers/migrate-legacy', {})
      toast(
        L(`${r.migrated.length} conectores OpenAPI migrados`, `${r.migrated.length} OpenAPI connectors migrated`),
        L('Secretos conservados en el llavero', 'Keychain secrets preserved'),
      )
      reload()
    } catch (err) {
      toast(L('Error al migrar', 'Migration failed'), err.message, true)
    } finally {
      setBusyId('')
    }
  }

  const testOne = async (m) => {
    setBusyId(`test:${m.id}`)
    try {
      const r = await api.post(`/api/api-managers/${encodeURIComponent(m.id)}/test`, { allow_dcr: !!allowDcrById[m.id] })
      if (r.ok) {
        toast(
          L(`Conexión verificada · ${r.api?.title || m.name}`, `Connection verified · ${r.api?.title || m.name}`),
          L(`${r.endpoints_count} endpoints (${r.duration_ms} ms)`, `${r.endpoints_count} endpoints (${r.duration_ms} ms)`),
        )
      } else {
        toast(L('No se pudo conectar', 'Connection failed'), r.error || '', true)
      }
    } catch (err) {
      toast(L('No se pudo conectar', 'Connection failed'), err.message, true)
    } finally {
      setBusyId('')
    }
  }

  const syncOne = async (m, autoPlan = false) => {
    setBusyId(`sync:${m.id}`)
    try {
      const r = await api.post(`/api/api-managers/${encodeURIComponent(m.id)}/sync`, {
        auto_plan: autoPlan,
        allow_dcr: !!allowDcrById[m.id],
      })
      setSyncOut((o) => ({ ...o, [m.id]: r }))
      setExpanded(m.id)
      toast(
        L(`Memoria neuronal actualizada (${r.graph?.contracts_detected ?? 0} contratos)`, `Neural memory synced (${r.graph?.contracts_detected ?? 0} contracts)`),
        r.auto_planned_tasks?.length
          ? L(`${r.auto_planned_tasks.length} tareas creadas`, `${r.auto_planned_tasks.length} tasks created`)
          : L(`${r.counts?.missing ?? 0} endpoints pendientes`, `${r.counts?.missing ?? 0} missing endpoints`),
      )
      reload()
    } catch (err) {
      toast(L('Error al sincronizar', 'Sync failed'), err.message, true)
    } finally {
      setBusyId('')
    }
  }

  const planOne = async (m) => {
    setBusyId(`plan:${m.id}`)
    try {
      const r = await api.post(`/api/api-managers/${encodeURIComponent(m.id)}/plan`, { allow_dcr: !!allowDcrById[m.id] })
      toast(
        r.created?.length
          ? L(`${r.created.length} tareas planificadas`, `${r.created.length} tasks planned`)
          : L('Sin endpoints nuevos pendientes', 'No new missing endpoints'),
        (r.created ?? []).map((t) => t.code).join(', '),
      )
      reload()
    } catch (err) {
      toast(L('No se pudo planificar', 'Planning failed'), err.message, true)
    } finally {
      setBusyId('')
    }
  }

  const removeOne = async (m) => {
    const ok = await confirm({
      title: L(`Quitar «${m.name}»`, `Remove “${m.name}”`),
      detail: L('Se eliminará la integración y sus credenciales del llavero.', 'The integration and its keychain credentials will be removed.'),
      danger: true,
    })
    if (!ok) return
    try {
      await api.del(`/api/api-managers/${encodeURIComponent(m.id)}`)
      toast(L('Integración eliminada', 'Integration removed'))
      reload()
    } catch (err) {
      toast(L('No se pudo eliminar', 'Could not remove'), err.message, true)
    }
  }

  return (
    <div style={{ border: '1px solid var(--line)', borderRadius: 12, background: 'var(--surf)', overflow: 'hidden', marginTop: 18 }}>
      <div style={{ padding: '14px 18px', borderBottom: '1px solid var(--line)', display: 'flex', alignItems: 'center', gap: 10, flexWrap: 'wrap' }}>
        <div style={{ flex: 1, minWidth: 240 }}>
          <div style={{ fontWeight: 600, fontSize: 14 }}>
            {L('API Managers & Swaggers (Grafo Neuronal)', 'API Managers & Swaggers (Neural Graph)')}
          </div>
          <div style={{ fontSize: 12, color: 'var(--muted)', marginTop: 2 }}>
            {L(
              'Conecta WSO2, Swaggers o API Gateways por proyecto para alimentar contratos en la memoria neuronal, probar endpoints autenticados y planificar tareas automáticamente.',
              'Connect WSO2, Swaggers, or API Gateways per project to feed contracts into neural memory, probe live authenticated endpoints, and auto-plan tasks.',
            )}
          </div>
        </div>
        {projects.length > 1 && (
          <select value={filterProj} onChange={(e) => setFilterProj(e.target.value)} style={{ ...inputStyle, width: 165, padding: '6px 8px', fontSize: 12 }}>
            <option value="">{L('Todos los proyectos', 'All projects')}</option>
            {projects.map((p) => <option key={p.id} value={p.id}>{p.name ?? p.id}</option>)}
          </select>
        )}
        <Btn primary type="button" onClick={() => setModal({})}>+ {L('Conectar API Manager / Swagger', 'Connect API Manager / Swagger')}</Btn>
      </div>

      {data?.legacy_count > 0 && (
        <div style={{ padding: '10px 18px', background: 'rgba(210,153,34,.08)', borderBottom: '1px solid var(--line)', display: 'flex', alignItems: 'center', gap: 10, flexWrap: 'wrap' }}>
          <span style={{ fontSize: 12, color: 'var(--txt)', flex: 1 }}>
            {L(
              `Detectados ${data.legacy_count} conector(es) OpenAPI heredados en MCPs (${(data.legacy_ids ?? []).join(', ')}). Migralos aquí conservando todas sus credenciales del llavero.`,
              `Detected ${data.legacy_count} legacy OpenAPI connector(s) in MCPs (${(data.legacy_ids ?? []).join(', ')}). Migrate them here while keeping all keychain credentials.`,
            )}
          </span>
          <Btn type="button" loading={busyId === '__migrate'} onClick={migrateLegacy}>
            {L('Migrar conectores heredados', 'Migrate legacy connectors')}
          </Btn>
        </div>
      )}

      {managers.length === 0 ? (
        <div style={{ padding: '20px 18px', fontSize: 12.5, color: 'var(--muted)' }}>
          {L(
            'Aún no hay API Managers ni Swaggers conectados. Conecta uno para que los agentes consulten contratos desde la red neuronal y prueben endpoints reales.',
            'No API Managers or Swaggers connected yet. Connect one so agents can inspect contracts from the neural graph and test live endpoints.',
          )}
        </div>
      ) : (
        managers.map((m, idx) => {
          const isOpen = expanded === m.id
          const sec = m.security ?? {}
          const last = syncOut[m.id] ?? m.last_run
          const counts = last?.counts
          const eps = (syncOut[m.id]?.groups ?? []).flatMap((g) => g.endpoints ?? [])
          const proj = projById[m.project_id]
          return (
            <div key={m.id} style={{ borderTop: idx === 0 ? 'none' : '1px solid var(--line)', padding: '12px 18px', display: 'flex', flexDirection: 'column', gap: 10 }}>
              <div style={{ display: 'flex', alignItems: 'center', gap: 10, flexWrap: 'wrap' }}>
                <button type="button" onClick={() => setExpanded(isOpen ? null : m.id)} style={{ flex: 1, minWidth: 220, textAlign: 'left', display: 'flex', flexDirection: 'column', gap: 3 }}>
                  <div style={{ display: 'flex', alignItems: 'center', gap: 8, flexWrap: 'wrap' }}>
                    <strong style={{ fontSize: 13 }}>{m.name}</strong>
                    <span className="mono" style={{ fontSize: 10.5, padding: '1px 6px', borderRadius: 4, border: '1px solid var(--line)', color: 'var(--acc)' }}>
                      {proj?.name ?? m.project_id}
                    </span>
                    <span className="mono" style={{ fontSize: 10.5, padding: '1px 6px', borderRadius: 4, background: 'var(--elev)', color: 'var(--muted)' }}>
                      {m.platform}
                    </span>
                    <span className="mono" style={{ fontSize: 10.5, padding: '1px 6px', borderRadius: 4, background: sec.type && sec.type !== 'none' ? 'rgba(47,182,124,.12)' : 'var(--elev)', color: sec.type && sec.type !== 'none' ? '#2FB67C' : 'var(--muted)' }}>
                      {sec.idp_name || sec.type || 'none'}
                    </span>
                    {m.egress?.mode && m.egress.mode !== 'system' && (
                      <span className="mono" style={{ fontSize: 10.5, padding: '1px 6px', borderRadius: 4, background: 'rgba(76,141,255,.12)', color: '#4C8DFF' }}>
                        {routeSummary(m.egress, L)}
                      </span>
                    )}
                  </div>
                  <div className="mono trunc" style={{ fontSize: 11, color: 'var(--muted)' }}>
                    {m.base_url || m.spec_url || m.wso2?.am_url || m.spec_file || '—'}
                    {counts ? ` · ${counts.total} endpoints (${counts.implemented} ok · ${counts.missing} ${L('pendientes', 'missing')})` : ''}
                  </div>
                </button>
                <div style={{ display: 'flex', gap: 6, flexWrap: 'wrap', alignItems: 'center' }}>
                  {m.platform === 'wso2' && !m.secrets?.dcr_client_id && (
                    <label
                      style={{ display: 'inline-flex', alignItems: 'center', gap: 5, fontSize: 11.5, color: allowDcrById[m.id] ? '#D29922' : 'var(--muted)', cursor: 'pointer', marginRight: 4 }}
                      title={L(
                        'Registra un cliente OAuth en WSO2 API Manager (una sola vez, guardado en el llavero) para leer APIs privadas',
                        'Registers an OAuth client in WSO2 API Manager once (stored in keychain) to read private APIs',
                      )}
                    >
                      <input
                        type="checkbox"
                        checked={!!allowDcrById[m.id]}
                        onChange={(e) => setAllowDcrById((o) => ({ ...o, [m.id]: e.target.checked }))}
                        style={{ accentColor: '#D29922' }}
                      />
                      {L('Permitir registro DCR en WSO2', 'Allow WSO2 DCR registration')}
                    </label>
                  )}
                  <Btn type="button" loading={busyId === `test:${m.id}`} onClick={() => testOne(m)}>{L('Probar', 'Test')}</Btn>
                  <Btn primary type="button" loading={busyId === `sync:${m.id}`} onClick={() => syncOne(m, false)}>{L('Sincronizar a memoria', 'Sync to memory')}</Btn>
                  <Btn type="button" loading={busyId === `plan:${m.id}`} onClick={() => planOne(m)}>{L('Planificar', 'Plan')}</Btn>
                  <Btn type="button" onClick={() => { setExpanded(m.id); setProbeOpen((o) => ({ ...o, [m.id]: !o[m.id] })) }}>
                    {L('Probar endpoint', 'Probe endpoint')}
                  </Btn>
                  <button type="button" className="hv" onClick={() => setModal(m)} title={L('Editar', 'Edit')} style={{ padding: '5px 8px', borderRadius: 6, border: '1px solid var(--line)' }}>
                    <Icon name="edit" size={13} />
                  </button>
                  <button type="button" className="hv" onClick={() => removeOne(m)} title={L('Eliminar', 'Remove')} style={{ padding: '5px 8px', borderRadius: 6, border: '1px solid rgba(240,82,82,.35)', color: '#F05252' }}>
                    <Icon name="trash" size={13} />
                  </button>
                </div>
              </div>

              {isOpen && (
                <div style={{ display: 'flex', flexDirection: 'column', gap: 8, paddingTop: 4 }}>
                  {probeOpen[m.id] && <LiveProbeBox manager={m} suggestedEndpoints={eps} />}
                  {syncOut[m.id]?.groups?.length > 0 && (
                    <div style={{ display: 'flex', flexDirection: 'column', gap: 4, maxHeight: 240, overflow: 'auto' }}>
                      {syncOut[m.id].groups.map((g) => (
                        <details key={g.tag} open={g.missing > 0 && syncOut[m.id].groups.length <= 5} style={{ border: '1px solid var(--line)', borderRadius: 7, padding: '6px 10px', background: 'var(--bg)' }}>
                          <summary style={{ cursor: 'pointer', fontSize: 12, display: 'flex', gap: 8 }}>
                            <strong>{g.tag}</strong>
                            <span className="mono" style={{ color: 'var(--muted)' }}>{g.endpoints.length} endpoints · {g.missing} {L('pendientes', 'missing')}</span>
                          </summary>
                          <div style={{ display: 'flex', flexDirection: 'column', gap: 3, marginTop: 6 }}>
                            {g.endpoints.map((ep) => (
                              <div key={ep.signature} className="mono" style={{ fontSize: 11, display: 'flex', justifyContent: 'space-between', gap: 8 }}>
                                <span className="trunc">{ep.signature}</span>
                                <span style={{ color: ep.state === 'implemented' ? '#2FB67C' : ep.state === 'missing' ? '#D29922' : 'var(--muted)' }}>
                                  {ep.state}{ep.task ? ` · ${ep.task}` : ''}
                                </span>
                              </div>
                            ))}
                          </div>
                        </details>
                      ))}
                    </div>
                  )}
                </div>
              )}
            </div>
          )
        })
      )}

      {modal && (
        <ApiManagerModal
          manager={modal}
          projects={projects}
          agents={agents}
          onClose={() => setModal(null)}
          onSaved={reload}
        />
      )}
    </div>
  )
}
