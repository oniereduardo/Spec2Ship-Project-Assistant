# 📋 Estándar Global de Planificación de Tareas (`GLOBAL_TASK_PLANNING_STANDARD`)

> Regla global permanente y obligatoria para **todos los proyectos registrados o futuros** en Spec2Ship, independientemente del lenguaje, framework o stack tecnológico.
>
> **Flujo y artefactos por proyecto:** las etapas activas, los artefactos por etapa y si la metodología exige revisión formal los define la regla del proyecto (`projects/<id>/rules/00-methodology.md`, generada a partir de su proyecto lógico). Consulta siempre `00-methodology.md` antes de planificar.

Toda tarea nueva o refactorizada debe alinearse con la tarjeta del Kanban —donde el icono superior izquierdo ya identifica el proyecto, junto con el código de tarea, estimación en horas, complejidad, prioridad y progreso de subtareas (`completadas/total`)— y estructurarse estrictamente bajo las 5 secciones siguientes:

---

## 1. Ficha de la Tarea (sin repetir nombre de proyecto)

- **Código y Título:** Código único de tarea (ej. `S2S-020`) y título claro orientado a acción. No repetir el nombre del proyecto dentro del título ni de la ficha, ya que la tarjeta Kanban lo identifica visualmente.
- **Tipo:** `Nueva Funcionalidad` | `Modificación` | `Bugfix` | `Refactor`
- **Estimación, Complejidad y Prioridad:** Horas estimadas, complejidad (`Baja` ≤ 2 h / `Media` 2–6 h / `Alta` 6–16 h / `Crítica` 16–40 h) y prioridad (`Urgente` / `Alta` / `Media` / `Baja`), sincronizadas con la tarjeta. Formato: `- **Estimación, Complejidad y Prioridad:** 6 h · Complejidad **Alta** · Prioridad **Media**`. La complejidad decide el tiempo asignado y si el plan necesita aprobación; la prioridad, el orden de implementación. Cómo elegirlas: `core-rules/05-task-classification-standard.md`.
- **Rol requerido:** Rol del catálogo de Agentes que necesita la tarea (`developer`, `docs`, `devops`, `tester`, `designer`, `researcher`…); decide a qué agente se asigna (`core-rules/06-multi-agent-coordination-standard.md`). Formato: `- **Rol requerido:** `developer``. Puede omitirse si es `developer`.
- **Objetivo / Valor:** Qué problema resuelve o qué capacidad habilita (máximo 2 líneas).
- **Dependencias / Prerrequisitos:** Tareas previas, variables de entorno, servicios externos o herramientas requeridas.

## 2. Alcance Técnico e Impacto

- **Archivos a crear / modificar:** Lista explícita de rutas relativas al proyecto y responsabilidad exacta de cada cambio.
- **Fuera de alcance (Out of Scope):** Qué **NO** se modificará en esta tarea para evitar desviaciones de alcance.

## 3. Criterios de Aceptación Verificables (Contrato de Prueba)

Condiciones binarias (cumple / no cumple) que cubran obligatoriamente el flujo principal y al menos un caso borde o de error:

- `CA-01 [Flujo Principal]: Dado <contexto>, cuando <acción>, entonces <resultado verificable>.`
- `CA-02 [Caso Borde / Error]: Dado <condición de fallo>, cuando <acción>, entonces <manejo esperado>.`

## 4. Plan de Ejecución Atómico (Subtareas)

Pasos secuenciales y comprobables que alimenten el contador de progreso de la tarjeta (`completadas/total`), cada uno vinculado a una validación inmediata:

- `[ ] Paso 1: <descripción técnica> -> Validación rápida: <verificación inmediata>`
- `[ ] Paso 2: <descripción técnica> -> Validación rápida: <verificación inmediata>`

## 5. Estrategia de Validación

Qué pruebas automatizadas (unitarias, integración o UI) se añadirán o actualizarán y qué suites del proyecto deben pasar en verde antes de mover la tarea a `PRUEBAS / QA`.
