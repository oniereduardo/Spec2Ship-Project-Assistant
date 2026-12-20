import { useCallback } from 'react'
import { api } from '@/core/api'
import { statusLabel, useT } from '@/core/i18n'
import { useConfirm } from '@/shared/components/Confirm'

// S2S-097: el backend rechaza (409) cerrar una tarea con dependencias abiertas.
// Desde el panel, el usuario puede cerrarla igualmente tras confirmarlo; el cierre queda en el historial.
export function useTaskPatch() {
  const confirm = useConfirm()
  const { L, lang } = useT()
  return useCallback(async (id, body) => {
    try {
      return await api.patch(`/api/tasks/${id}`, body)
    } catch (e) {
      const isOpenDeps = /depende de tareas abiertas|open dependencies/i.test(e?.message || '')
      if (e.status !== 409 || body.status !== 'done' || body.force_reason || !isOpenDeps) throw e
      const deps = (/\((.*)\)\./s.exec(e.message)?.[1] ?? e.message)
        .replace(/\((pending|planning|in_progress|testing)\)/g, (_, st) => `(${statusLabel(st, lang)})`)
      const ok = await confirm({
        always: true,
        danger: true,
        eyebrow: L('Confirmar cierre', 'Confirm closing'),
        title: L('Cerrar con dependencias abiertas', 'Close with open dependencies'),
        detail: L('Esta tarea depende de tareas que aún no están completadas:', 'This task depends on tasks that are not completed yet:'),
        prefix: '⛓',
        command: deps,
        warning: L('Si la cierras igualmente, quedará registrado en su historial.', 'If you close it anyway, it will be recorded in its history.'),
        ok: L('Cerrar igualmente', 'Close anyway'),
      })
      if (!ok) return null
      return api.patch(`/api/tasks/${id}`, {
        ...body,
        force_reason: L('Cerrada desde el panel por el usuario, tras confirmarlo', 'Closed from the dashboard by the user, after confirming'),
      })
    }
  }, [confirm, L, lang])
}
