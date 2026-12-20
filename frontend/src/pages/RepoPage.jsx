import { useEffect, useRef, useState } from 'react'
import { api } from '@/core/api'
import { useData, useToast } from '@/core/live'
import { ago, tint } from '@/shared/utils/util'
import { useT } from '@/core/i18n'
import { splitCommitSubject } from '@/shared/utils/commitTasks'
import Icon, { Spinner } from '@/shared/components/Icons'
import { GlassTabs } from '@/shared/components/Form'
import { ErrorLine } from '@/shared/components/Shared'
import { usePanelSession } from '@/shared/components/PairBrowser'
import { safeLink } from '@/features/integrations/utils/tls'
import RepoCommitPanel from '@/features/integrations/components/RepoCommitPanel'
import { pushButtonState } from '@/features/integrations/utils/repoCommit'

const PIPE = {
  success: ['correcto', 'passed', '#2FB67C'],
  failed: ['falló', 'failed', '#F05252'],
  running: ['en curso', 'running', '#4C8DFF'],
  pending: ['en cola', 'queued', '#D29922'],
  canceled: ['cancelado', 'canceled', '#8B93A1'],
  skipped: ['omitido', 'skipped', '#8B93A1'],
  created: ['creado', 'created', '#8B93A1'],
  manual: ['manual', 'manual', '#D29922'],
}

const PROVIDER_META = {
  gitlab: { name: 'GitLab', color: '#E24329', prTitleEs: 'Merge requests', prTitleEn: 'Merge requests', prPrefix: '!', pipeTitleEs: 'Pipelines', pipeTitleEn: 'Pipelines', openEs: 'Abrir en GitLab', openEn: 'Open in GitLab' },
  github: { name: 'GitHub', color: '#8B93A1', prTitleEs: 'Pull requests', prTitleEn: 'Pull requests', prPrefix: '#', pipeTitleEs: 'Ejecuciones de Actions', pipeTitleEn: 'Actions runs', openEs: 'Abrir en GitHub', openEn: 'Open in GitHub' },
}

export default function Repo({ project, projects, byId, go, setCrumb }) {
  const { lang, en, L } = useT()
  const [sel, setSel] = useState(project !== 'all' ? project : projects[0]?.id)
  useEffect(() => { if (project !== 'all') setSel(project) }, [project])
  useEffect(() => { if (!sel && projects[0]?.id) setSel(projects[0].id) }, [sel, projects])

  const p = byId[sel]
  useEffect(() => { setCrumb(`${L('repositorio', 'repository')} / ${p?.name ?? '—'}`) }, [p, setCrumb, en]) // eslint-disable-line react-hooks/exhaustive-deps

  const { data: r, error, reload: reloadRepo } = useData(sel ? `/api/repo/${sel}` : null, ['repo', 'task'])
  const { data: host, reload: reloadHost } = useData(sel ? `/api/repo/${sel}/hosting` : null, ['repo', 'settings', 'integration'])
  const { data: ints, reload: reloadInts } = useData('/api/integrations', ['integration'])
  const panelSession = usePanelSession()
  const toast = useToast()
  const [fetching, setFetching] = useState(false)
  const [pushing, setPushing] = useState(false)
  const [refreshingHost, setRefreshingHost] = useState(false)
  const gitConns = (ints?.integrations ?? []).filter((i) => i.provider)
  const commitAnimation = useListEntryAnimation(r?.commits, (c) => c.hash, Boolean(r))
  const mergeRequestAnimation = useListEntryAnimation(host?.merge_requests, (m) => m.iid, Boolean(host))
  const pipelineAnimation = useListEntryAnimation(host?.pipelines, (p) => p.id, Boolean(host))

  // Conexión del proyecto: '' = automática (la que coincide con el servidor del remoto) o una concreta.
  const chooseConnection = async (value) => {
    try {
      await api.patch(`/api/projects/${encodeURIComponent(sel)}`, { repo_connection: value })
      const c = gitConns.find((x) => x.id === value)
      toast(L('Conexión del proyecto guardada', 'Project connection saved'), c ? c.name : L('Automática según el remoto', 'Automatic from the remote'))
      reloadHost(); reloadInts()
    } catch (e) { toast(L('No se pudo cambiar la conexión', 'Could not change the connection'), e.message, true) }
  }

  const fetchNow = async () => {
    setFetching(true)
    try { await api.post(`/api/repo/${sel}/fetch`); toast(L('Repositorio actualizado', 'Repository updated'), 'git fetch --all --prune'); reloadRepo(); reloadHost() }
    catch (e) { toast(L('No se pudo traer los cambios', 'Fetch failed'), e.message, true) } finally { setFetching(false) }
  }
  const pushNow = async () => {
    if (!panelSession.paired) {
      toast(
        L('Navegador sin emparejar', 'Browser not paired'),
        L('Empareja este navegador con el panel para subir cambios al remoto.', 'Pair this browser with the panel to push changes to the remote.'),
        true,
      )
      return
    }
    setPushing(true)
    try {
      const res = await api.post(`/api/repo/${sel}/push`, { set_upstream: !r?.upstream })
      toast(L(`Cambios subidos a ${res.upstream}`, `Pushed to ${res.upstream}`), res.branch)
      reloadRepo()
      reloadHost()
    } catch (e) {
      toast(L('No se pudo subir al remoto', 'Push failed'), e.message, true)
    } finally {
      setPushing(false)
    }
  }
  const refreshHost = async () => {
    setRefreshingHost(true)
    try {
      try { await api.get(`/api/repo/${sel}/hosting?refresh=true`) }
      catch (e) { toast(L('No se pudo actualizar el proveedor remoto', 'Could not refresh remote provider'), e.message, true) }
      await reloadHost()
    } finally { setRefreshingHost(false) }
  }

  if (!projects.length) return <section style={{ padding: 20 }}><ErrorLine text={L('Registra un proyecto en Ajustes para ver su repositorio.', 'Register a project in Settings to view its repository.')} /></section>

  const provider = host?.provider ?? r?.provider ?? null
  const pm = provider ? PROVIDER_META[provider] : null
  const pushState = pushButtonState(r)
  const isInvalidKey = Boolean(host?.error && /inv[aá]lid|no es v[aá]lid|caduc[oó]|permiso|expired|token/i.test(host.error))
  const isConnError = Boolean(host?.error && provider && !isInvalidKey)

  const card = { background: 'var(--card)', border: '1px solid var(--line)', borderRadius: 12, padding: 14, display: 'flex', flexDirection: 'column', gap: 8, minWidth: 0 }
  const listCard = { ...card, height: 320, boxSizing: 'border-box' }
  const H = ({ children, n, right }) => (
    <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
      <span style={{ fontSize: 10.5, color: 'var(--muted)', letterSpacing: '.06em', textTransform: 'uppercase' }}>{children} <span className="mono">{n ?? ''}</span></span>
      <span style={{ marginLeft: 'auto' }}>{right}</span>
    </div>
  )
  return (
    <section style={{ padding: '16px 20px 40px', display: 'flex', flexDirection: 'column', gap: 14 }}>
      {isConnError && (
        <div role="alert" style={{ display: 'flex', alignItems: 'center', gap: 10, padding: '10px 14px', borderRadius: 10, border: '1px solid rgba(210,153,34,.45)', background: 'rgba(210,153,34,.09)', flexWrap: 'wrap' }}>
          <span style={{ width: 8, height: 8, borderRadius: '50%', background: '#D29922', flex: 'none' }} />
          <span style={{ flex: 1, fontSize: 12.5 }}>{host.error}</span>
          <button type="button" className="btnp" onClick={refreshHost} disabled={refreshingHost} aria-busy={refreshingHost} style={{ display: 'inline-flex', alignItems: 'center', gap: 6, padding: '5px 11px', borderRadius: 7, background: '#D29922', color: '#0B0D11', fontWeight: 500, fontSize: 12 }}>
            {refreshingHost && <Spinner size={11} />}{refreshingHost ? L('Actualizando…', 'Refreshing…') : L('Reintentar', 'Retry')}
          </button>
          <button type="button" className="hv" onClick={() => go('settings', 'integrations')} style={{ padding: '5px 10px', borderRadius: 7, border: '1px solid var(--line)', fontSize: 12 }}>{L('Ver integraciones', 'View integrations')}</button>
        </div>
      )}

      {project === 'all' && (
        <GlassTabs
          value={sel}
          onChange={setSel}
          label={L('Proyecto', 'Project')}
          style={{ alignSelf: 'flex-start' }}
          btnStyle={{ padding: '5px 10px' }}
          options={projects.map((x) => ({ id: x.id, label: x.short, dot: x.color }))}
        />
      )}

      {error && <ErrorLine text={error} />}

      <div style={{ ...card, flexDirection: 'row', alignItems: 'center', flexWrap: 'wrap', gap: 12 }}>
        <span style={{ width: 36, height: 36, borderRadius: 9, display: 'grid', placeItems: 'center', background: tint(p?.color, 0.16), color: p?.color, flex: 'none' }}><Icon name="git" size={18} /></span>
        <span style={{ display: 'flex', flexDirection: 'column', gap: 3, minWidth: 0, flex: 1 }}>
          <span style={{ display: 'flex', alignItems: 'center', gap: 8, flexWrap: 'wrap' }}>
            <span style={{ fontWeight: 600, fontSize: 15 }}>{p?.name}</span>
            <span className="mono" style={{ fontSize: 10.5, padding: '2px 8px', borderRadius: 999, background: pm ? tint(pm.color, 0.14) : 'var(--elev)', color: pm ? 'var(--fg)' : 'var(--muted)', border: '1px solid var(--line)' }}>
              {pm ? pm.name : L('Sin proveedor', 'No provider')}
            </span>
            {r && <span className="mono" style={{ fontSize: 11.5, padding: '2px 8px', borderRadius: 999, background: 'var(--elev)', border: '1px solid var(--line)' }}>⎇ {r.branch}</span>}
            {r?.upstream && (
              <span className="mono" style={{ fontSize: 11.5, color: r.ahead || r.behind ? '#D29922' : '#2FB67C' }}>
                {r.ahead || r.behind
                  ? `${r.ahead ? `↑${r.ahead} ${L('sin subir', 'ahead')}` : ''}${r.ahead && r.behind ? ' · ' : ''}${r.behind ? `↓${r.behind} ${L('por traer', 'behind')}` : ''}`
                  : L(`al día con ${r.upstream}`, `up to date with ${r.upstream}`)}
              </span>
            )}
          </span>
          <span className="mono trunc" style={{ fontSize: 11, color: 'var(--muted)' }}>
            {r ? `${r.remotes[0]?.url ?? L('sin remoto', 'no remote')} · ${L('última consulta al servidor', 'last fetched')} ${r.last_fetch ? ago(r.last_fetch, Date.now(), lang) : L('sin consultar', 'never')}` : L('cargando…', 'loading…')}
          </span>
        </span>
        {host && gitConns.length > 0 && (
          <label style={{ display: 'flex', alignItems: 'center', gap: 6, fontSize: 12, color: 'var(--muted)' }}
            title={L('Con qué cuenta y servidor se consultan las merge/pull requests y los pipelines de este proyecto', 'Which account and server are used for this project’s merge/pull requests and pipelines')}>
            {L('Conexión', 'Connection')}
            <select value={host.repo_connection ?? ''} onChange={(e) => chooseConnection(e.target.value)}
              style={{ padding: '5px 8px', borderRadius: 7, border: '1px solid var(--line)', background: 'var(--card)', color: 'var(--fg)', fontSize: 12, maxWidth: 260 }}>
              <option value="">{L('Automática', 'Automatic')}{!host.repo_connection ? ` · ${host.connection?.name ?? L('ninguna coincide', 'none matches')}` : ''}</option>
              {gitConns.map((c) => (
                <option key={c.id} value={c.id}>{c.name} · {c.host || c.url}{c.configured ? '' : L(' (sin clave)', ' (no token)')}</option>
              ))}
            </select>
          </label>
        )}
        {pm && host?.web_url && (
          <a className="hv" href={host.web_url} target="_blank" rel="noreferrer" style={{ display: 'inline-flex', alignItems: 'center', justifyContent: 'center', gap: 6, flex: 'none', whiteSpace: 'nowrap', padding: '6px 12px', borderRadius: 7, border: '1px solid var(--line)', fontSize: 12.5, textDecoration: 'none', color: 'var(--fg)' }}>
            <span>{en ? pm.openEn : pm.openEs}</span>
            <span aria-hidden="true" style={{ flex: 'none', lineHeight: 1 }}>↗</span>
          </a>
        )}
        {pushState.visible && (
          <button
            type="button"
            className="btnp"
            onClick={pushNow}
            disabled={pushing || !pushState.enabled || !panelSession.paired}
            title={
              !panelSession.paired
                ? L('Empareja este navegador con el panel para subir cambios', 'Pair this browser with the panel to push changes')
                : pushState.isPublish
                  ? L('Publica esta rama local en el remoto (git push -u)', 'Publish this local branch to the remote (git push -u)')
                  : L('Subir commits locales al remoto (git push)', 'Push local commits to the remote (git push)')
            }
            style={{
              display: 'inline-flex',
              alignItems: 'center',
              gap: 6,
              padding: '6px 12px',
              borderRadius: 7,
              background: pushState.enabled && panelSession.paired ? 'var(--acc)' : 'var(--elev)',
              color: pushState.enabled && panelSession.paired ? 'var(--accfg)' : 'var(--muted)',
              border: '1px solid var(--line)',
              fontWeight: 500,
              fontSize: 12.5,
              opacity: pushState.enabled && panelSession.paired ? 1 : 0.7,
            }}
          >
            {pushing ? <Spinner size={12} /> : <span aria-hidden="true">↑</span>}
            {pushing
              ? L('Subiendo…', 'Pushing…')
              : pushState.isPublish
                ? L('Publicar rama', 'Publish branch')
                : pushState.count > 0
                  ? L(`Subir cambios (${pushState.count})`, `Push changes (${pushState.count})`)
                  : L('Subir cambios', 'Push changes')}
          </button>
        )}
        <button type="button" className="hv" onClick={fetchNow} disabled={fetching || !r} title={L('git fetch --all --prune (no cambia tus archivos)', 'git fetch --all --prune (does not modify working files)')} style={{ display: 'inline-flex', alignItems: 'center', gap: 6, padding: '6px 12px', borderRadius: 7, border: '1px solid var(--line)', fontSize: 12.5 }}>
          <Icon name="refresh" size={13} />{fetching ? L('Consultando…', 'Fetching…') : L('Traer novedades', 'Fetch updates')}
        </button>
      </div>

      <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(380px, 1fr))', gap: 12, alignItems: 'start' }}>
        <div style={{ display: 'flex', flexDirection: 'column', gap: 12, minWidth: 0 }}>
          <RepoCommitPanel
            projectId={sel}
            repo={r}
            panelSession={panelSession}
            card={card}
            H={H}
            onCommitted={reloadRepo}
            onPushed={() => { reloadRepo(); reloadHost() }}
          />

          <div style={listCard}>
            <H n={r?.commits.length}>{L('Commits recientes', 'Recent commits')} · {r?.branch}</H>
            <div className="repo-list-body">
              {!r ? <div className="skel" style={{ height: 160 }} /> : r.commits.length ? r.commits.map((c, idx) => (
                <div key={c.hash} className={commitAnimation(c.hash)} style={{ '--i': idx, display: 'grid', gridTemplateColumns: '64px minmax(0, 1fr) auto', gap: 10, alignItems: 'baseline', padding: '3px 0' }}>
                  <span className="mono" style={{ fontSize: 11, color: 'var(--muted)' }}>{c.short}</span>
                  <span style={{ minWidth: 0 }}>
                    <span className="trunc" style={{ display: 'block' }} title={c.subject}>
                      {splitCommitSubject(c.subject, r.task_codes).map((seg, i) => seg.task ? (
                        <button key={i} type="button" className="hv mono" onClick={() => go('tasks', String(seg.task.id))} title={L(`Abrir tarea ${seg.task.code}`, `Open task ${seg.task.code}`)}
                          style={{ display: 'inline', padding: '0 5px', margin: '0 1px', borderRadius: 4, fontSize: 11.5, fontWeight: 500, color: 'var(--acc)', background: tint(p?.color, 0.14), border: '1px solid var(--line)' }}>
                          {seg.text}
                        </button>
                      ) : <span key={i}>{seg.text}</span>)}
                    </span>
                    {c.refs.length > 0 && <span style={{ display: 'flex', gap: 4, flexWrap: 'wrap', marginTop: 2 }}>{c.refs.slice(0, 4).map((x) => <span key={x} className="mono" style={{ fontSize: 10, padding: '0 5px', borderRadius: 4, border: '1px solid var(--line)', color: 'var(--muted)' }}>{x.replace('HEAD -> ', '')}</span>)}</span>}
                  </span>
                  <span className="mono" style={{ fontSize: 10.5, color: 'var(--muted)', whiteSpace: 'nowrap' }} title={`${c.author} · ${new Date(c.date).toLocaleString(lang)}`}>{ago(c.date, Date.now(), lang)}</span>
                </div>
              )) : <EmptyList icon="git" title={L('No hay commits recientes', 'No recent commits')} description={L('Los commits recientes aparecerán aquí.', 'Recent commits will show up here.')} />}
            </div>
          </div>
        </div>

        <div style={{ display: 'flex', flexDirection: 'column', gap: 12, minWidth: 0 }}>
          <HostingPanel host={host} pm={pm} card={card} listCard={listCard} H={H} go={go} onRefresh={refreshHost} refreshing={refreshingHost} mergeRequestAnimation={mergeRequestAnimation} pipelineAnimation={pipelineAnimation} />
          <div style={card}>
            <H n={r?.branches.length}>{L('Ramas locales', 'Local branches')}</H>
            {!r ? <div className="skel" style={{ height: 80 }} /> : r.branches.map((b) => (
              <div key={b.name} style={{ display: 'flex', alignItems: 'center', gap: 8, padding: '3px 0' }}>
                <span className="mono trunc" style={{ fontSize: 12, fontWeight: b.current ? 600 : 400, color: b.current ? '#2FB67C' : 'var(--fg)' }}>{b.current ? '● ' : ''}{b.name}</span>
                {b.track && <span className="mono" style={{ fontSize: 10.5, color: '#D29922' }}>{b.track.replace('ahead', '↑').replace('behind', '↓')}</span>}
                {!b.upstream && <span className="mono" style={{ fontSize: 10.5, color: 'var(--muted)' }}>{L('solo local', 'local only')}</span>}
                <span className="mono" style={{ marginLeft: 'auto', fontSize: 10.5, color: 'var(--muted)', whiteSpace: 'nowrap' }}>{ago(b.date, Date.now(), lang)}</span>
              </div>
            ))}
          </div>
        </div>
      </div>
    </section>
  )
}

function HostingPanel({ host, pm, isInvalidKey, card, listCard, H, go, onRefresh, refreshing, mergeRequestAnimation, pipelineAnimation }) {
  const { lang, en, L } = useT()
  if (!host) return <div style={card}><H>{L('Proveedor remoto', 'Remote host')}</H><div className="skel" style={{ height: 80 }} /></div>

  if (!pm) {
    return (
      <div style={{ ...card, borderStyle: 'dashed' }}>
        <H>{L('Sin proveedor', 'No provider')}</H>
        <span style={{ fontWeight: 600, fontSize: 13 }}>{L('El repositorio no tiene un remoto de GitLab ni de GitHub', 'This repository has no GitLab or GitHub remote')}</span>
        <span style={{ fontSize: 12, color: 'var(--muted)', lineHeight: 1.5 }}>{L('Los commits y las ramas locales siguen disponibles.', 'Local commits and branches remain available.')}</span>
      </div>
    )
  }

  const prTitle = en ? pm.prTitleEn : pm.prTitleEs
  const pipeTitle = en ? pm.pipeTitleEn : pm.pipeTitleEs

  if (!host.configured) {
    return (
      <div style={{ ...card, borderStyle: 'dashed' }}>
        <H>{pm.name}</H>
        <span style={{ fontWeight: 600, fontSize: 13 }}>
          {host.missing_host
            ? L(`No hay ninguna conexión de ${pm.name} para ${host.missing_host}`, `There is no ${pm.name} connection for ${host.missing_host}`)
            : host.connection && !host.connection.primary
              ? L(`La conexión «${host.connection.name}» no tiene clave`, `The “${host.connection.name}” connection has no token`)
              : L(`Para ver las ${prTitle.toLowerCase()} y los ${pipeTitle.toLowerCase()}, conecta ${pm.name}`, `Connect ${pm.name} to view ${prTitle.toLowerCase()} and ${pipeTitle.toLowerCase()}`)}
        </span>
        {host.missing_host && (
          <span style={{ fontSize: 12, color: 'var(--muted)', lineHeight: 1.5 }}>
            {L(`Añade en Integraciones «Otra conexión de ${pm.name}» con la dirección https://${host.missing_host} y su clave; este proyecto la usará automáticamente.`,
              `In Integrations, add “Another ${pm.name} connection” with https://${host.missing_host} and its token; this project will use it automatically.`)}
          </span>
        )}
        <span style={{ fontSize: 12, color: 'var(--muted)', lineHeight: 1.5 }}>{L('Usamos una clave de solo lectura guardada únicamente en este equipo.', 'Uses a read-only token stored locally on this machine.')}</span>
        <button type="button" className="btnp" onClick={() => go('settings', 'integrations')} style={{ alignSelf: 'flex-start', padding: '6px 12px', borderRadius: 7, background: 'var(--acc)', color: 'var(--accfg)', fontWeight: 500, fontSize: 12.5 }}>
          {L('Configurar', 'Configure')}
        </button>
      </div>
    )
  }

  if (isInvalidKey) {
    return (
      <div style={{ ...card, borderColor: 'rgba(240,82,82,.45)' }}>
        <H>{pm.name}</H>
        <span style={{ fontSize: 12.5, color: '#F05252', lineHeight: 1.5 }}>{host.error}</span>
        {safeLink(host.token_url) && (
          <a data-testid="repo-token-link" href={safeLink(host.token_url)} target="_blank" rel="noopener noreferrer" style={{ fontSize: 12.5, color: 'var(--acc)' }}>
            {L('Crear token con los permisos correctos', 'Create a token with the right permissions')} ↗
          </a>
        )}
        <button type="button" className="btnp" onClick={() => go('settings', 'integrations')} style={{ alignSelf: 'flex-start', padding: '6px 12px', borderRadius: 7, background: 'var(--acc)', color: 'var(--accfg)', fontWeight: 500, fontSize: 12.5 }}>
          {L('Configurar', 'Configure')}
        </button>
      </div>
    )
  }

  if (host.error) {
    return (
      <div style={{ ...card, borderColor: 'rgba(240,82,82,.4)' }}>
        <H>{pm.name}</H>
        <span style={{ fontSize: 12.5, color: '#F05252', lineHeight: 1.5 }}>{host.error}</span>
        <button type="button" className="hv" onClick={onRefresh} disabled={refreshing} aria-busy={refreshing} style={{ display: 'inline-flex', alignItems: 'center', gap: 6, alignSelf: 'flex-start', padding: '5px 11px', borderRadius: 7, border: '1px solid var(--line)', fontSize: 12 }}>
          {refreshing && <Spinner size={11} />}{refreshing ? L('Actualizando…', 'Refreshing…') : L('Reintentar', 'Retry')}
        </button>
      </div>
    )
  }

  return (
    <>
      <div style={listCard}>
        <H n={host.merge_requests.length} right={<button type="button" className="hv" onClick={onRefresh} disabled={refreshing} aria-busy={refreshing} title={`${L('actualizado', 'updated')} ${ago(host.fetched_at, Date.now(), lang)}`} style={{ display: 'inline-flex', alignItems: 'center', gap: 6, padding: '2px 8px', borderRadius: 6, border: '1px solid var(--line)', fontSize: 11.5 }}>
          {refreshing && <Spinner size={10} />}{refreshing ? L('Actualizando…', 'Refreshing…') : L('Actualizar', 'Refresh')}
        </button>}>
          {L(`${prTitle} abiertas`, `Open ${prTitle.toLowerCase()}`)}
        </H>
        <div className="repo-list-body">
          {host.merge_requests.length ? host.merge_requests.map((m, idx) => (
            <a key={m.iid} href={m.web_url} target="_blank" rel="noreferrer" className={`hv ${mergeRequestAnimation(m.iid)}`} style={{ '--i': idx, display: 'flex', flexDirection: 'column', gap: 2, padding: '6px 8px', margin: '0 -8px', borderRadius: 6, textDecoration: 'none', color: 'var(--fg)' }}>
              <span style={{ display: 'flex', gap: 8, alignItems: 'baseline' }}>
                <span className="mono" style={{ fontSize: 11, color: 'var(--muted)' }}>{pm.prPrefix}{m.iid}</span>
                <span className="trunc" style={{ flex: 1 }}>{m.title}</span>
                {m.draft && <span className="mono" style={{ fontSize: 10, padding: '1px 5px', borderRadius: 4, background: 'var(--elev)', color: 'var(--muted)' }}>{L('borrador', 'draft')}</span>}
                {m.conflicts && <span className="mono" style={{ fontSize: 10, padding: '1px 5px', borderRadius: 4, background: 'rgba(240,82,82,.14)', color: '#F05252' }}>{L('conflictos', 'conflicts')}</span>}
              </span>
              <span className="mono" style={{ fontSize: 10.5, color: 'var(--muted)' }}>{m.source} → {m.target} · {m.author} · {ago(m.updated_at, Date.now(), lang)}</span>
            </a>
          )) : <EmptyList icon="gantt" title={L(`No hay ${prTitle.toLowerCase()} abiertas`, `No open ${prTitle.toLowerCase()}`)} description={L('Las solicitudes abiertas aparecerán aquí.', 'Open requests will show up here.')} />}
        </div>
      </div>

      <div style={listCard}>
        <H n={host.pipelines.length}>{pipeTitle}</H>
        <div className="repo-list-body">
          {host.pipelines.length ? host.pipelines.map((x, idx) => {
            const entry = PIPE[x.status] ?? [x.status, x.status, '#8B93A1']
            const label = en ? entry[1] : entry[0]
            const c = entry[2]
            return (
              <a key={x.id} href={x.web_url} target="_blank" rel="noreferrer" className={`hv ${pipelineAnimation(x.id)}`} style={{ '--i': idx, display: 'flex', alignItems: 'center', gap: 8, padding: '4px 8px', margin: '0 -8px', borderRadius: 6, textDecoration: 'none', color: 'var(--fg)' }}>
                <span className={x.status === 'running' ? 'pulse' : ''} style={{ width: 8, height: 8, borderRadius: '50%', background: c, flex: 'none' }} />
                <span className="mono" style={{ fontSize: 11.5, minWidth: 70, color: c }}>{label}</span>
                <span className="mono trunc" style={{ fontSize: 11.5, flex: 1 }}>{x.name ? `${x.name} · ` : ''}{x.ref} · {x.sha}</span>
                <span className="mono" style={{ fontSize: 10.5, color: 'var(--muted)' }}>{ago(x.updated_at, Date.now(), lang)}</span>
              </a>
            )
          }) : <EmptyList icon="bolt" title={L(`Sin ${pipeTitle.toLowerCase()}`, `No ${pipeTitle.toLowerCase()}`)} description={L('Las ejecuciones de CI/CD aparecerán aquí.', 'CI/CD runs will show up here.')} />}
        </div>
      </div>
    </>
  )
}

function EmptyList({ icon, title, description }) {
  return (
    <div className="repo-empty-list" role="status">
      <span className="repo-empty-list-icon"><Icon name={icon} size={16} /></span>
      <span className="repo-empty-list-title">{title}</span>
      <span className="repo-empty-list-description">{description}</span>
    </div>
  )
}

function useListEntryAnimation(items, getKey, loaded) {
  const previousKeys = useRef(null)
  const initialKeys = useRef(new Set())
  const addedKeys = useRef(new Set())
  const keys = loaded ? (items ?? []).map(getKey) : []

  if (!loaded) {
    previousKeys.current = null
    initialKeys.current = new Set()
    addedKeys.current = new Set()
    return () => ''
  }

  const currentKeys = new Set(keys)
  if (previousKeys.current === null) {
    previousKeys.current = currentKeys
    initialKeys.current = currentKeys
    return () => 'stagger-item'
  }

  const added = keys.filter((key) => !previousKeys.current.has(key))
  const removed = [...previousKeys.current].some((key) => !currentKeys.has(key))
  if (added.length || removed) {
    addedKeys.current = new Set(added)
    previousKeys.current = currentKeys
  }

  return (key) => addedKeys.current.has(key)
    ? 'repo-list-added'
    : initialKeys.current.has(key) ? 'stagger-item' : ''
}
