import { useEffect, useState } from 'react'
import { api } from '@/core/api'
import { useToast } from '@/core/live'
import { useT } from '@/core/i18n'
import { useConfirm } from '@/shared/components/Confirm'
import { Btn, Field, inputStyle } from '@/shared/components/Form'

/* Plantillas de módulo (~/.ai-orchestrator/templates): eligen proyecto y componente, piden las variables,
   enseñan qué archivos se crearían y los generan sin sobrescribir nada. */

export default function ModuleTemplates({ templates, projects, dir }) {
  const { L } = useT()
  const [sel, setSel] = useState(templates[0]?.id ?? null)
  const t = templates.find((x) => x.id === sel) ?? templates[0] ?? null
  return (
    <div style={{ display: 'grid', gridTemplateColumns: 'minmax(220px, 300px) minmax(0, 1fr)', gap: 14, alignItems: 'start' }}>
      <div style={{ display: 'flex', flexDirection: 'column', gap: 8 }}>
        {templates.map((x) => (
          <button key={x.id} type="button" onClick={() => setSel(x.id)} className="hv"
            style={{ textAlign: 'left', padding: '10px 12px', borderRadius: 9, border: `1px solid ${t?.id === x.id ? 'var(--acc)' : 'var(--line)'}`, background: 'var(--card)', display: 'flex', flexDirection: 'column', gap: 4 }}>
            <span style={{ fontWeight: 600 }}>{x.name}</span>
            <span style={{ fontSize: 12, color: 'var(--muted)' }}>{x.description}</span>
            <span className="mono" style={{ fontSize: 10.5, color: 'var(--muted)' }}>{x.id} · {x.files} {L('archivos', 'files')}{x.analyzers?.length ? ` · ${x.analyzers.join(', ')}` : ''}</span>
          </button>
        ))}
        {!templates.length && <span style={{ fontSize: 12.5, color: 'var(--muted)' }}>{L('No hay plantillas.', 'No templates.')}</span>}
      </div>
      {t ? <TemplateRunner key={t.id} t={t} projects={projects} /> : <span />}
    </div>
  )
}

function TemplateRunner({ t, projects }) {
  const { L } = useT()
  const toast = useToast()
  const confirm = useConfirm()
  const [project, setProject] = useState('')
  const [targets, setTargets] = useState(null)
  const [target, setTarget] = useState('')
  const [values, setValues] = useState({})
  const [pv, setPv] = useState(null)
  const [done, setDone] = useState(null)
  const [busy, setBusy] = useState(null)
  const [err, setErr] = useState('')

  useEffect(() => {
    setTargets(null); setTarget(''); setPv(null); setDone(null); setErr('')
    if (!project) return
    api.get(`/api/templates/${t.id}/targets?project_id=${encodeURIComponent(project)}`)
      .then((r) => { setTargets(r.targets); setTarget(r.targets[0]?.path ?? '') })
      .catch((e) => setErr(e.message))
  }, [project, t.id])
  const detected = targets?.find((x) => x.path === target)?.detected ?? {}
  const body = () => ({ project_id: project, target, values: Object.fromEntries(Object.entries(values).filter(([, v]) => v.trim())) })

  const preview = async () => {
    setBusy('preview'); setErr(''); setDone(null)
    try { setPv(await api.post(`/api/templates/${t.id}/preview`, body())) } catch (e) { setErr(e.message); setPv(null) } finally { setBusy(null) }
  }
  const generate = async () => {
    const n = pv.files.filter((f) => !f.exists).length
    const ok = await confirm({
      title: L(`Crear ${n} archivos en ${project}`, `Create ${n} files in ${project}`),
      detail: L('Los archivos que ya existen no se tocan.', 'Existing files are left untouched.'),
      command: pv.files.filter((f) => !f.exists).slice(0, 6).map((f) => f.path).join('\n') + (n > 6 ? `\n… +${n - 6}` : ''),
    })
    if (!ok) return
    setBusy('generate')
    try {
      const r = await api.post(`/api/templates/${t.id}/generate`, body())
      setDone(r); setPv(null)
      toast(L(`Módulo generado: ${r.created.length} archivos`, `Module generated: ${r.created.length} files`), r.skipped.length ? L(`${r.skipped.length} ya existían`, `${r.skipped.length} already existed`) : project)
    } catch (e) { toast(L('No se pudo generar', 'Could not generate'), e.message, true) } finally { setBusy(null) }
  }

  const grid = { display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(200px, 1fr))', gap: 10 }
  const newCount = pv ? pv.files.filter((f) => !f.exists).length : 0
  return (
    <div style={{ border: '1px solid var(--line)', borderRadius: 10, background: 'var(--card)', padding: 14, display: 'flex', flexDirection: 'column', gap: 12 }}>
      <div style={grid}>
        <Field label={L('Proyecto', 'Project')}>
          <select value={project} onChange={(e) => setProject(e.target.value)} style={inputStyle}>
            <option value="">{L('elige…', 'choose…')}</option>
            {projects.map((p) => <option key={p.id} value={p.id}>{p.short ?? p.name ?? p.id}</option>)}
          </select>
        </Field>
        {targets && targets.length > 1 && (
          <Field label={L('Componente', 'Component')}>
            <select value={target} onChange={(e) => { setTarget(e.target.value); setPv(null) }} className="mono" style={inputStyle}>
              {targets.map((x) => <option key={x.path} value={x.path}>{x.path} · {x.analyzer}</option>)}
            </select>
          </Field>
        )}
      </div>
      {targets && !targets.length && <div style={{ fontSize: 12.5, color: 'var(--warn)' }}>{L(`Ningún componente de este proyecto encaja con la plantilla (${t.analyzers.join(', ')}).`, `No component of this project fits the template (${t.analyzers.join(', ')}).`)}</div>}
      {project && targets?.length > 0 && (
        <div style={grid}>
          {t.variables.map((v) => (
            <Field key={v.name} label={v.label || v.name} hint={detected[v.name] ? L(`detectado: ${detected[v.name]}`, `detected: ${detected[v.name]}`) : v.default ? L(`por defecto: ${v.default}`, `default: ${v.default}`) : v.example ? L(`ej.: ${v.example}`, `e.g. ${v.example}`) : null}>
              <input className="mono" value={values[v.name] ?? ''} placeholder={detected[v.name] || v.example || ''}
                onChange={(e) => { setValues((o) => ({ ...o, [v.name]: e.target.value })); setPv(null) }} style={inputStyle} />
            </Field>
          ))}
        </div>
      )}
      {err && <div style={{ fontSize: 12.5, color: 'var(--bad)' }}>{err}</div>}
      <div style={{ display: 'flex', gap: 8, justifyContent: 'flex-end' }}>
        <Btn type="button" onClick={preview} disabled={!project || !targets?.length || !!busy} loading={busy === 'preview'}>{L('Vista previa', 'Preview')}</Btn>
        <Btn primary type="button" onClick={generate} disabled={!pv || !newCount || !!busy} loading={busy === 'generate'}>{L(`Generar ${newCount || ''} archivos`.replace('  ', ' '), `Generate ${newCount || ''} files`.replace('  ', ' '))}</Btn>
      </div>
      {pv && (
        <div className="mono" style={{ fontSize: 11.5, border: '1px solid var(--line)', borderRadius: 8, padding: 10, background: 'var(--bg)', maxHeight: 320, overflow: 'auto', display: 'flex', flexDirection: 'column', gap: 2 }}>
          {pv.files.map((f) => <span key={f.path} style={{ color: f.exists ? 'var(--muted)' : 'var(--fg)' }}>{f.exists ? '= ' : '+ '}{f.path}{f.exists ? L('  (ya existe, no se toca)', '  (exists, untouched)') : ''}</span>)}
        </div>
      )}
      {done && (
        <div style={{ fontSize: 12.5, display: 'flex', flexDirection: 'column', gap: 4 }}>
          <span style={{ color: 'var(--ok)' }}>✓ {L(`${done.created.length} archivos creados en`, `${done.created.length} files created in`)} <span className="mono">{done.target}</span>{done.skipped.length ? L(` · ${done.skipped.length} ya existían`, ` · ${done.skipped.length} already existed`) : ''}</span>
          {done.next_steps.map((s) => <span key={s} style={{ color: 'var(--muted)' }}>→ {s.replace(/`/g, '')}</span>)}
        </div>
      )}
    </div>
  )
}
