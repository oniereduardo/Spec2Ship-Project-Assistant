import { useEffect, useMemo, useRef, useState } from 'react'
import { api } from '@/core/api'
import { useToast } from '@/core/live'
import { useT } from '@/core/i18n'
import { tint } from '@/shared/utils/util'
import Icon, { Spinner } from '@/shared/components/Icons'
import { Btn, inputStyle } from '@/shared/components/Form'
import { PairBrowser } from '@/shared/components/PairBrowser'
import { insertTaskCode, parseDiffLines, syncSelection, togglePath } from '../utils/repoCommit'

const CHANGE = { modified: ['M', '#4C8DFF'], staged: ['S', '#2FB67C'], untracked: ['N', '#D29922'] }

const DIFF_STYLE = {
  add: { background: 'rgba(47,182,124,.14)', color: '#2FB67C' },
  del: { background: 'rgba(240,82,82,.14)', color: '#F05252' },
  hunk: { background: 'rgba(76,141,255,.1)', color: '#4C8DFF' },
  meta: { color: 'var(--muted)' },
  ctx: { color: 'var(--fg)' },
}

export default function RepoCommitPanel({
  projectId,
  repo,
  panelSession,
  card,
  H,
  onCommitted,
  onPushed,
}) {
  const { L } = useT()
  const toast = useToast()
  const changes = repo?.changes ?? []
  const taskCodes = useMemo(() => Object.keys(repo?.task_codes ?? {}), [repo?.task_codes])

  const initRef = useRef(false)
  const prevProjRef = useRef(projectId)
  const [selected, setSelected] = useState(() => new Set())
  const [message, setMessage] = useState('')
  const [taskCode, setTaskCode] = useState('')
  const [busy, setBusy] = useState('')
  const [commitNote, setCommitNote] = useState(null)

  const [diffPath, setDiffPath] = useState('')
  const [diffData, setDiffData] = useState(null)
  const [diffLoading, setDiffLoading] = useState(false)
  const [diffError, setDiffError] = useState('')

  useEffect(() => {
    if (prevProjRef.current !== projectId) {
      prevProjRef.current = projectId
      initRef.current = false
      setMessage('')
      setTaskCode('')
      setCommitNote(null)
      setDiffPath('')
      setDiffData(null)
      setDiffError('')
    }
  }, [projectId])

  useEffect(() => {
    if (!repo) return
    setSelected((prev) => syncSelection(prev, changes, initRef.current))
    if (changes.length > 0) initRef.current = true
    else initRef.current = false
    if (diffPath && !changes.some((c) => c.path === diffPath)) {
      setDiffPath('')
      setDiffData(null)
    }
  }, [repo, changes, diffPath])

  const openDiff = async (path) => {
    if (diffPath === path) {
      setDiffPath('')
      setDiffData(null)
      setDiffError('')
      return
    }
    setDiffPath(path)
    setDiffData(null)
    setDiffError('')
    setDiffLoading(true)
    try {
      const r = await api.get(`/api/repo/${encodeURIComponent(projectId)}/diff?path=${encodeURIComponent(path)}`)
      setDiffData(r)
    } catch (e) {
      setDiffError(e.message)
    } finally {
      setDiffLoading(false)
    }
  }

  const pickTask = (code) => {
    setTaskCode(code)
    if (code) setMessage((prev) => insertTaskCode(prev, code))
  }

  const runCommit = async ({ alsoPush = false } = {}) => {
    const paths = [...selected]
    if (!paths.length || !message.trim()) return
    setBusy(alsoPush ? 'commit-push' : 'commit')
    setCommitNote(null)
    let committed = null
    try {
      committed = await api.post(`/api/repo/${encodeURIComponent(projectId)}/commit`, {
        message: message.trim(),
        paths,
      })
      setMessage('')
      setTaskCode('')
      setDiffPath('')
      setDiffData(null)
      toast(
        L(`Commit ${committed.short} creado`, `Commit ${committed.short} created`),
        committed.subject,
      )
      await onCommitted?.()
    } catch (e) {
      toast(L('No se pudo hacer commit', 'Commit failed'), e.message, true)
      setBusy('')
      return
    }

    if (alsoPush) {
      try {
        const pushed = await api.post(`/api/repo/${encodeURIComponent(projectId)}/push`, {
          set_upstream: !repo?.upstream,
        })
        toast(
          L(`Cambios subidos a ${pushed.upstream}`, `Pushed to ${pushed.upstream}`),
          committed.short,
        )
        await onPushed?.()
      } catch (e) {
        setCommitNote({
          ok: false,
          text: L(
            `El commit local ${committed.short} se creó, pero el push falló: ${e.message}`,
            `Local commit ${committed.short} was created, but push failed: ${e.message}`,
          ),
        })
        toast(L('Commit creado, pero push falló', 'Commit created, but push failed'), e.message, true)
      }
    }
    setBusy('')
  }

  const paired = Boolean(panelSession?.paired)
  const canSubmit = paired && selected.size > 0 && message.trim().length > 0 && !busy
  const hasRemote = Boolean(repo?.remotes?.length)
  const diffLines = useMemo(() => parseDiffLines(diffData?.diff), [diffData?.diff])

  return (
    <div style={{ ...card, minHeight: 320 }} data-testid="repo-commit-panel">
      <H
        n={changes.length}
        right={
          changes.length > 0 && (
            <span style={{ display: 'inline-flex', gap: 6, alignItems: 'center' }}>
              <button
                type="button"
                className="hv"
                onClick={() => setSelected(new Set(changes.map((c) => c.path)))}
                style={{ padding: '2px 7px', borderRadius: 5, border: '1px solid var(--line)', fontSize: 11 }}
              >
                {L('Todos', 'All')}
              </button>
              <button
                type="button"
                className="hv"
                onClick={() => setSelected(new Set())}
                style={{ padding: '2px 7px', borderRadius: 5, border: '1px solid var(--line)', fontSize: 11 }}
              >
                {L('Ninguno', 'None')}
              </button>
            </span>
          )
        }
      >
        {L('Cambios sin commitear', 'Uncommitted changes')}
      </H>

      <div className="repo-list-body" style={{ maxHeight: 210 }}>
        {!repo ? (
          <div className="skel" style={{ height: 60 }} />
        ) : changes.length ? (
          changes.map((c) => {
            const checked = selected.has(c.path)
            const active = diffPath === c.path
            return (
              <div
                key={c.path}
                style={{
                  display: 'flex',
                  alignItems: 'center',
                  gap: 8,
                  padding: '3px 6px',
                  margin: '0 -6px',
                  borderRadius: 6,
                  background: active ? 'var(--elev)' : 'transparent',
                }}
              >
                <input
                  type="checkbox"
                  checked={checked}
                  aria-label={c.path}
                  onChange={() => setSelected((prev) => togglePath(prev, c.path))}
                  style={{ accentColor: 'var(--acc)', flex: 'none', cursor: 'pointer' }}
                />
                <span
                  className="mono"
                  style={{
                    width: 16,
                    height: 16,
                    borderRadius: 4,
                    display: 'grid',
                    placeItems: 'center',
                    fontSize: 10,
                    fontWeight: 600,
                    background: tint(CHANGE[c.kind]?.[1] ?? '#4C8DFF', 0.16),
                    color: CHANGE[c.kind]?.[1] ?? '#4C8DFF',
                    flex: 'none',
                  }}
                >
                  {CHANGE[c.kind]?.[0] ?? 'M'}
                </span>
                <button
                  type="button"
                  onClick={() => openDiff(c.path)}
                  title={L(`Ver diff de ${c.path}`, `View diff for ${c.path}`)}
                  className="mono trunc"
                  style={{
                    fontSize: 11.5,
                    flex: 1,
                    textAlign: 'left',
                    color: active ? 'var(--acc)' : 'var(--fg)',
                    cursor: 'pointer',
                  }}
                >
                  {c.path}
                </button>
              </div>
            )
          })
        ) : (
          <div className="repo-empty-list" role="status">
            <span className="repo-empty-list-icon">
              <Icon name="check" size={16} />
            </span>
            <span className="repo-empty-list-title">{L('Sin cambios locales', 'No local changes')}</span>
            <span className="repo-empty-list-description">
              {L('El árbol de trabajo está limpio.', 'The working tree is clean.')}
            </span>
          </div>
        )}
      </div>

      {diffPath && (
        <div
          data-testid="repo-diff-viewer"
          style={{
            border: '1px solid var(--line)',
            borderRadius: 8,
            background: 'var(--bg)',
            overflow: 'hidden',
          }}
        >
          <div
            style={{
              display: 'flex',
              alignItems: 'center',
              gap: 8,
              padding: '5px 10px',
              borderBottom: '1px solid var(--line)',
              background: 'var(--elev)',
              fontSize: 11,
            }}
          >
            <span className="mono trunc" style={{ flex: 1, color: 'var(--muted)' }}>
              {diffPath}
              {diffData?.truncated ? ` · ${L('truncado', 'truncated')}` : ''}
            </span>
            <button
              type="button"
              className="hv"
              onClick={() => {
                setDiffPath('')
                setDiffData(null)
              }}
              style={{ padding: '1px 6px', borderRadius: 4, fontSize: 11 }}
            >
              ✕
            </button>
          </div>
          {diffLoading && (
            <div style={{ padding: 10, display: 'flex', alignItems: 'center', gap: 8, fontSize: 11.5, color: 'var(--muted)' }}>
              <Spinner size={12} /> {L('Cargando diff…', 'Loading diff…')}
            </div>
          )}
          {diffError && (
            <div role="alert" style={{ padding: 10, fontSize: 11.5, color: '#F05252' }}>
              {diffError}
            </div>
          )}
          {!diffLoading && !diffError && diffData && (
            diffData.binary ? (
              <div style={{ padding: 10, fontSize: 11.5, color: 'var(--muted)' }}>
                {L('Archivo binario (sin vista previa de texto).', 'Binary file (no text preview).')}
              </div>
            ) : diffLines.length ? (
              <pre
                className="mono"
                style={{
                  margin: 0,
                  padding: '6px 0',
                  fontSize: 11,
                  lineHeight: 1.45,
                  maxHeight: 220,
                  overflow: 'auto',
                }}
              >
                {diffLines.map((ln, idx) => (
                  <div key={idx} style={{ padding: '0 10px', whiteSpace: 'pre', ...(DIFF_STYLE[ln.kind] ?? {}) }}>
                    {ln.text || ' '}
                  </div>
                ))}
              </pre>
            ) : (
              <div style={{ padding: 10, fontSize: 11.5, color: 'var(--muted)' }}>
                {L('Sin diferencias de texto.', 'No text differences.')}
              </div>
            )
          )}
        </div>
      )}

      {changes.length > 0 && (
        <div style={{ display: 'flex', flexDirection: 'column', gap: 8, paddingTop: 6, borderTop: '1px solid var(--line)' }}>
          <div style={{ display: 'flex', alignItems: 'center', gap: 8, flexWrap: 'wrap' }}>
            <span className="mono" style={{ fontSize: 10.5, color: 'var(--muted)', flex: 1 }}>
              {L('M modificado · S preparado · N nuevo · clic para ver diff', 'M modified · S staged · N untracked · click to view diff')}
            </span>
            {taskCodes.length > 0 && (
              <select
                aria-label={L('Vincular tarea al commit', 'Link task to commit')}
                value={taskCode}
                onChange={(e) => pickTask(e.target.value)}
                style={{ ...inputStyle, width: 'auto', padding: '3px 8px', fontSize: 11.5 }}
              >
                <option value="">{L('+ Vincular tarea', '+ Link task')}</option>
                {taskCodes.slice(0, 40).map((code) => (
                  <option key={code} value={code}>
                    [{code}]
                  </option>
                ))}
              </select>
            )}
          </div>

          <textarea
            rows={2}
            value={message}
            onChange={(e) => setMessage(e.target.value)}
            onKeyDown={(e) => {
              if ((e.metaKey || e.ctrlKey) && e.key === 'Enter' && canSubmit) {
                e.preventDefault()
                runCommit({ alsoPush: false })
              }
            }}
            placeholder={L(
              'feat(alcance): [CÓDIGO] resumen del cambio',
              'feat(scope): [CODE] summary of the change',
            )}
            style={{ ...inputStyle, resize: 'vertical', fontSize: 12 }}
          />

          {panelSession?.loaded && !paired && (
            <div
              role="note"
              style={{
                padding: '8px 10px',
                borderRadius: 8,
                border: '1px solid rgba(210,153,34,.45)',
                background: 'rgba(210,153,34,.08)',
                display: 'flex',
                flexDirection: 'column',
                gap: 6,
              }}
            >
              <span style={{ fontSize: 11.5, color: '#D29922' }}>
                {L(
                  'Empareja este navegador con el panel para habilitar commit y push desde aquí.',
                  'Pair this browser with the panel to enable commit and push from here.',
                )}
              </span>
              <PairBrowser intro={false} onPaired={panelSession.reload} />
            </div>
          )}

          {commitNote && (
            <div
              role="alert"
              style={{
                padding: '7px 10px',
                borderRadius: 7,
                border: '1px solid rgba(210,153,34,.45)',
                background: 'rgba(210,153,34,.08)',
                color: '#D29922',
                fontSize: 11.5,
              }}
            >
              {commitNote.text}
            </div>
          )}

          <div style={{ display: 'flex', gap: 8, alignItems: 'center', flexWrap: 'wrap' }}>
            <Btn
              primary
              type="button"
              disabled={!canSubmit}
              loading={busy === 'commit'}
              onClick={() => runCommit({ alsoPush: false })}
            >
              {L(`Hacer commit (${selected.size})`, `Commit (${selected.size})`)}
            </Btn>
            {hasRemote && (
              <Btn
                type="button"
                disabled={!canSubmit}
                loading={busy === 'commit-push'}
                onClick={() => runCommit({ alsoPush: true })}
              >
                {repo?.upstream
                  ? L('Commit y Push', 'Commit & Push')
                  : L('Commit y Publicar', 'Commit & Publish')}
              </Btn>
            )}
          </div>
        </div>
      )}
    </div>
  )
}
