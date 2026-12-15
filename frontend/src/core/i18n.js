import { useSettings } from '@/core/settings'

let currentLang = 'es'
export function setCurrentLang(l) {
  currentLang = l === 'en' ? 'en' : 'es'
}
export function getCurrentLang() {
  return currentLang
}

/**
 * Helper bilingüe directo: devuelve `en` si el idioma activo es inglés, `es` en caso contrario.
 * Admite interpolación `{clave}` opcional.
 */
export function bi(lang, es, en, vars) {
  let out = lang === 'en' ? en : es
  if (vars) {
    for (const [k, v] of Object.entries(vars)) {
      out = out.replaceAll(`{${k}}`, String(v ?? ''))
    }
  }
  return out
}

// Etiquetas compartidas de estados, columnas, prioridades y casos de uso.
export const STATUS_EN = {
  pending: 'Pending',
  planning: 'Planning',
  in_progress: 'Implementation',
  testing: 'Testing / QA',
  done: 'Done',
}

export const COLUMN_EN = {
  planning: 'Planning',
  implementation: 'Implementation',
  testing: 'Testing / QA',
  done: 'Done',
}

export const PRIORITY_EN = {
  critical: 'Urgent',
  high: 'High',
  medium: 'Medium',
  low: 'Low',
}

export const TASK_TYPE_EN = {
  feature: 'New Feature',
  modification: 'Modification',
  bugfix: 'Bugfix',
  refactor: 'Refactor',
}

export const UCST_EN = {
  planned: 'Planned',
  implemented: 'Implemented',
  tested: 'Tested',
}

export function statusLabel(key, lang = currentLang) {
  const es = { pending: 'Pendiente', planning: 'Planificación', in_progress: 'Implementación', testing: 'Pruebas / QA', done: 'Completada' }
  return (lang === 'en' ? STATUS_EN[key] : es[key]) ?? key
}

export function columnLabel(id, lang = currentLang) {
  const es = { planning: 'Planificación', implementation: 'Implementación', testing: 'Pruebas / QA', done: 'Completadas' }
  return (lang === 'en' ? COLUMN_EN[id] : es[id]) ?? id
}

export function priorityLabel(key, lang = currentLang) {
  const es = { critical: 'Urgente', high: 'Alta', medium: 'Media', low: 'Baja' }
  return (lang === 'en' ? PRIORITY_EN[key] : es[key]) ?? key
}

const COMPLEXITY_LABELS = {
  es: { critical: 'Crítica', high: 'Alta', medium: 'Media', low: 'Baja' },
  en: { critical: 'Critical', high: 'High', medium: 'Medium', low: 'Low' },
}

export function complexityLabel(key, lang = currentLang) {
  return COMPLEXITY_LABELS[lang === 'en' ? 'en' : 'es'][key] ?? key
}

export function taskTypeLabel(key, lang = currentLang) {
  const es = { feature: 'Nueva Funcionalidad', modification: 'Modificación', bugfix: 'Bugfix', refactor: 'Refactor' }
  return (lang === 'en' ? TASK_TYPE_EN[key] : es[key]) ?? key
}

export function ucStatusLabel(key, lang = currentLang) {
  const es = { planned: 'Planificado', implemented: 'Implementado', tested: 'Testeado' }
  return (lang === 'en' ? UCST_EN[key] : es[key]) ?? key
}

// Diccionario directo ES -> EN para textos estáticos comunes en toda la UI.
const DICT_EN = {
  // Navegación y shell
  'Proyecto': 'Project',
  'Todos los proyectos': 'All projects',
  'Atajos': 'Shortcuts',
  'Dashboard': 'Dashboard',
  'Tablero de tareas': 'Task board',
  'Agentes': 'Agents',
  'Repositorio': 'Repository',
  'Guías y reglas': 'Guides & rules',
  'Artefactos': 'Artifacts',
  'Habilidades': 'Skills',
  'Habilidades globales': 'Global skills',
  'MCPs': 'MCPs',
  'Red de casos de uso': 'Use-case network',
  'Grafo de memoria': 'Memory graph',
  'Acciones': 'Actions',
  'Ajustes': 'Settings',
  'Buscar o saltar a…': 'Search or jump to…',
  'Sin conexión': 'Offline',
  'Conectando…': 'Connecting…',
  'Pausado': 'Paused',
  'En vivo': 'Live',
  'Sin agentes': 'No agents',
  'Seleccionar proyecto': 'Select project',
  'Secciones': 'Sections',
  'Pausar o reanudar actualización en vivo': 'Pause or resume live updates',
  'Cambiar entre modo oscuro y claro': 'Switch between dark and light mode',
  'Sin conexión con Spec2Ship': 'Disconnected from Spec2Ship',
  'Reintentar ahora': 'Retry now',
  'Reconectando': 'Reconnecting',

  // Botones y acciones comunes
  'General': 'General',
  'Integraciones': 'Integrations',
  'Reporte y Basecamp': 'Report & Basecamp',
  'Sistema': 'System',
  'Papelera': 'Trash',
  'Copias de seguridad': 'Backups',
  'Idioma': 'Language',
  'Apariencia': 'Appearance',
  'Tema': 'Theme',
  'Oscuro': 'Dark',
  'Claro': 'Light',
  'Densidad': 'Density',
  'Cómoda': 'Comfortable',
  'Compacta': 'Compact',
  'Guardar': 'Save',
  'Guardando…': 'Saving…',
  'Guardar cambios': 'Save changes',
  'Cancelar': 'Cancel',
  'Cerrar': 'Close',
  'Listo': 'Done',
  'Reintentar': 'Retry',
  'Configurar': 'Configure',
  'Editar': 'Edit',
  'Eliminar': 'Delete',
  'Quitar': 'Remove',
  'Añadir': 'Add',
  'Crear': 'Create',
  'Copiar': 'Copy',
  'Copiado': 'Copied',
  'Mostrar': 'Show',
  'Ocultar': 'Hide',
  'Regenerar': 'Regenerate',
  'Probar': 'Test',
  'Probando…': 'Testing…',
  'Ejecutar': 'Run',
  'Ejecutando': 'Running',
  'Ejecutando…': 'Running…',
  'Continuar': 'Continue',
  'Atrás': 'Back',
  'Saltar este paso': 'Skip this step',
  'Saltar el asistente': 'Skip wizard',
  'Restaurar': 'Restore',
  'Actualizar': 'Refresh',
  'Aplicar': 'Apply',
  'Aplicando…': 'Applying…',
  'Enviar': 'Send',
  'Enviando…': 'Sending…',
  'Guardar nota': 'Save note',
  'Limpiar filtros': 'Clear filters',

  // Estados y etiquetas
  'En línea': 'Online',
  'Reciente': 'Recent',
  'Inactivo': 'Idle',
  'Nunca conectado': 'Never connected',
  'Automático': 'Automatic',
  'Automático · sin instalar': 'Automatic · not installed',
  'Manual': 'Manual',
  'Sin buzón': 'No inbox',
  'Configurada': 'Configured',
  'Sin configurar': 'Not configured',
  'Con error': 'Error',
  'Próximamente': 'Coming soon',
  'Correcto': 'Success',
  'Falló': 'Failed',
  'Tiempo agotado': 'Timed out',
  'Sin ejecutar': 'Not run',
  'Nueva tarea': 'New task',
  'Nueva acción': 'New action',
  'Añadir agente': 'Add agent',
  'Ver integraciones': 'View integrations',
  'Abrir el panel': 'Open dashboard',
  'Ver artefacto ↗': 'View artifact ↗',
  'Cerrar resultado': 'Close output',
  'Retirar entrega automática': 'Remove automatic delivery',
  'Disponible solo para Claude Code, Antigravity y OpenCode': 'Available only for Claude Code, Antigravity, and OpenCode',
  'Se hace una copia automática al día y se guardan las 14 últimas': 'An automatic backup is made once a day and the last 14 are kept',
}

export function translate(lang, text, vars) {
  let out = lang === 'en' && DICT_EN[text] ? DICT_EN[text] : text
  if (vars) {
    for (const [k, v] of Object.entries(vars)) {
      out = out.replaceAll(`{${k}}`, String(v ?? ''))
    }
  }
  return out
}

export function useT() {
  const { settings } = useSettings()
  const lang = settings?.language === 'en' ? 'en' : 'es'
  const en = lang === 'en'
  const t = (text, vars) => translate(lang, text, vars)
  const L = (esText, enText, vars) => bi(lang, esText, enText, vars)
  return { lang, en, t, L }
}
