"""Esquema SQLite y migraciones incrementales de Spec2Ship."""

SCHEMA = """
PRAGMA foreign_keys = ON;
CREATE TABLE IF NOT EXISTS projects (
  id TEXT PRIMARY KEY,
  name TEXT NOT NULL,
  path TEXT NOT NULL UNIQUE,
  description TEXT DEFAULT '',
  stack TEXT DEFAULT '',
  color TEXT DEFAULT '',
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS tasks (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
  parent_id INTEGER REFERENCES tasks(id) ON DELETE CASCADE,
  code TEXT,
  title TEXT NOT NULL,
  description TEXT DEFAULT '',
  status TEXT NOT NULL DEFAULT 'pending'
    CHECK (status IN ('pending','planning','in_progress','testing','done')),
  priority TEXT NOT NULL DEFAULT 'medium'
    CHECK (priority IN ('low','medium','high','critical')),
  task_type TEXT NOT NULL DEFAULT 'feature'
    CHECK (task_type IN ('feature','modification','bugfix','refactor')),
  agent TEXT DEFAULT '',
  plan TEXT DEFAULT '',
  prerequisites TEXT NOT NULL DEFAULT '',
  technical_scope TEXT NOT NULL DEFAULT '[]',
  out_of_scope TEXT NOT NULL DEFAULT '',
  acceptance_criteria TEXT NOT NULL DEFAULT '[]',
  validation_strategy TEXT NOT NULL DEFAULT '',
  validation TEXT NOT NULL DEFAULT '',
  tags TEXT NOT NULL DEFAULT '[]',
  files TEXT NOT NULL DEFAULT '[]',
  position INTEGER NOT NULL DEFAULT 0,
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL,
  completed_at TEXT
);
CREATE UNIQUE INDEX IF NOT EXISTS ux_tasks_code ON tasks(project_id, code) WHERE code IS NOT NULL;
CREATE INDEX IF NOT EXISTS ix_tasks_project ON tasks(project_id, status);
CREATE INDEX IF NOT EXISTS ix_tasks_parent ON tasks(parent_id);
CREATE TABLE IF NOT EXISTS task_logs (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  project_id TEXT REFERENCES projects(id) ON DELETE CASCADE,
  task_id INTEGER REFERENCES tasks(id) ON DELETE CASCADE,
  kind TEXT NOT NULL DEFAULT 'log',
  level TEXT NOT NULL DEFAULT 'info',
  agent TEXT DEFAULT '',
  message TEXT NOT NULL,
  data TEXT NOT NULL DEFAULT '{}',
  source TEXT DEFAULT '',
  created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS ix_logs_task ON task_logs(task_id, created_at);
CREATE INDEX IF NOT EXISTS ix_logs_created ON task_logs(created_at);
CREATE TABLE IF NOT EXISTS test_runs (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  task_id INTEGER NOT NULL REFERENCES tasks(id) ON DELETE CASCADE,
  suite TEXT DEFAULT '',
  command TEXT DEFAULT '',
  status TEXT NOT NULL CHECK (status IN ('passed','failed','error','skipped')),
  passed INTEGER DEFAULT 0,
  failed INTEGER DEFAULT 0,
  skipped INTEGER DEFAULT 0,
  duration_ms INTEGER,
  output TEXT DEFAULT '',
  screenshots TEXT NOT NULL DEFAULT '[]',
  agent TEXT DEFAULT '',
  created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS graph_nodes (
  id TEXT PRIMARY KEY,
  type TEXT NOT NULL CHECK (type IN ('project','use_case')),
  project_id TEXT REFERENCES projects(id) ON DELETE CASCADE,
  label TEXT NOT NULL,
  description TEXT DEFAULT '',
  status TEXT NOT NULL DEFAULT 'planned' CHECK (status IN ('planned','implemented','tested')),
  tags TEXT NOT NULL DEFAULT '[]',
  meta TEXT NOT NULL DEFAULT '{}',
  source TEXT NOT NULL DEFAULT 'manual',
  updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS graph_edges (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  source TEXT NOT NULL REFERENCES graph_nodes(id) ON DELETE CASCADE,
  target TEXT NOT NULL REFERENCES graph_nodes(id) ON DELETE CASCADE,
  type TEXT NOT NULL CHECK (type IN ('belongs_to','depends_on','triggers','cross_project_link')),
  relation_label TEXT DEFAULT '',
  description TEXT DEFAULT '',
  origin TEXT NOT NULL DEFAULT 'manual',
  updated_at TEXT NOT NULL,
  UNIQUE (source, target, type)
);
CREATE TABLE IF NOT EXISTS qa_reports (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  task_id INTEGER NOT NULL UNIQUE REFERENCES tasks(id) ON DELETE CASCADE,
  project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
  intervention_type TEXT NOT NULL DEFAULT 'Nueva Funcionalidad',
  environment TEXT NOT NULL DEFAULT '',
  verdict TEXT NOT NULL DEFAULT 'APROBADO'
    CHECK (verdict IN ('APROBADO','APROBADO CON OBSERVACIONES','BLOQUEADO')),
  summary TEXT NOT NULL DEFAULT '',
  changes_trace TEXT NOT NULL DEFAULT '[]',
  test_matrix TEXT NOT NULL DEFAULT '[]',
  findings_resolved TEXT NOT NULL DEFAULT '[]',
  findings_pending TEXT NOT NULL DEFAULT '[]',
  commands_output TEXT NOT NULL DEFAULT '',
  evidence_links TEXT NOT NULL DEFAULT '[]',
  screenshots TEXT NOT NULL DEFAULT '[]',
  agent TEXT NOT NULL DEFAULT '',
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS ix_qa_reports_project ON qa_reports(project_id, updated_at DESC);
"""

MIGRATIONS = [
    # Analizador del código para la red: auto | flutter | js | python | manual
    "ALTER TABLE projects ADD COLUMN analyzer TEXT NOT NULL DEFAULT 'auto'",
    # Revisión de planes: '' (sin revisión) | pending_review | approved | changes_requested
    "ALTER TABLE tasks ADD COLUMN review_state TEXT NOT NULL DEFAULT ''",
    "ALTER TABLE tasks ADD COLUMN reviewed_at TEXT",
    """CREATE TABLE IF NOT EXISTS messages (
      id INTEGER PRIMARY KEY AUTOINCREMENT,
      project_id TEXT REFERENCES projects(id) ON DELETE CASCADE,
      task_id INTEGER REFERENCES tasks(id) ON DELETE CASCADE,
      sender TEXT NOT NULL,
      recipient TEXT NOT NULL DEFAULT '*',
      kind TEXT NOT NULL DEFAULT 'comment',
      body TEXT NOT NULL,
      reply_to INTEGER REFERENCES messages(id) ON DELETE SET NULL,
      created_at TEXT NOT NULL,
      read_at TEXT,
      read_by TEXT
    )""",
    "CREATE INDEX IF NOT EXISTS ix_messages_inbox ON messages(recipient, read_at)",
    "CREATE INDEX IF NOT EXISTS ix_messages_task ON messages(task_id, created_at)",
    """CREATE TABLE IF NOT EXISTS agents (
      name TEXT PRIMARY KEY,
      last_seen TEXT,
      last_project TEXT,
      requests INTEGER NOT NULL DEFAULT 0
    )""",
    # Papelera de tareas (borrado lógico; vaciado automático tras 30 días)
    "ALTER TABLE tasks ADD COLUMN deleted_at TEXT",
    "CREATE INDEX IF NOT EXISTS ix_tasks_deleted ON tasks(deleted_at)",
    "DROP INDEX IF EXISTS ux_tasks_code",
    "CREATE UNIQUE INDEX IF NOT EXISTS ux_tasks_code ON tasks(project_id, code) WHERE code IS NOT NULL AND deleted_at IS NULL",
    # Sprints
    "ALTER TABLE tasks ADD COLUMN sprint TEXT NOT NULL DEFAULT ''",
    "CREATE INDEX IF NOT EXISTS ix_tasks_sprint ON tasks(sprint)",
    # Dependencias entre tareas (task_id bloqueada por depends_on_id)
    """CREATE TABLE IF NOT EXISTS task_deps (
      task_id INTEGER NOT NULL REFERENCES tasks(id) ON DELETE CASCADE,
      depends_on_id INTEGER NOT NULL REFERENCES tasks(id) ON DELETE CASCADE,
      created_at TEXT NOT NULL,
      PRIMARY KEY (task_id, depends_on_id),
      CHECK (task_id != depends_on_id)
    )""",
    "CREATE INDEX IF NOT EXISTS ix_task_deps_target ON task_deps(depends_on_id)",
    # Conexión git del proyecto: '' = automática (por el servidor del remoto) o el id de una conexión (git_connections.py)
    "ALTER TABLE projects ADD COLUMN repo_connection TEXT NOT NULL DEFAULT ''",
    # Tiempo estimado de realización en horas (S2S-025.3)
    "ALTER TABLE tasks ADD COLUMN estimated_hours REAL",
    # Centro de notificaciones locales
    """CREATE TABLE IF NOT EXISTS notifications (
      id INTEGER PRIMARY KEY AUTOINCREMENT,
      kind TEXT NOT NULL DEFAULT 'info',
      title TEXT NOT NULL,
      body TEXT NOT NULL DEFAULT '',
      agent TEXT NOT NULL DEFAULT '',
      project_id TEXT NOT NULL DEFAULT '',
      task_id INTEGER,
      link TEXT NOT NULL DEFAULT '',
      level TEXT NOT NULL DEFAULT 'info',
      read_at TEXT,
      created_at TEXT NOT NULL
    )""",
    "CREATE INDEX IF NOT EXISTS ix_notifications_created ON notifications(created_at DESC)",
    "CREATE INDEX IF NOT EXISTS ix_notifications_unread ON notifications(read_at)",
    # Estándar global de planificación de tareas (GLOBAL_TASK_PLANNING_STANDARD)
    "ALTER TABLE tasks ADD COLUMN task_type TEXT NOT NULL DEFAULT 'feature'",
    "ALTER TABLE tasks ADD COLUMN prerequisites TEXT NOT NULL DEFAULT ''",
    "ALTER TABLE tasks ADD COLUMN technical_scope TEXT NOT NULL DEFAULT '[]'",
    "ALTER TABLE tasks ADD COLUMN out_of_scope TEXT NOT NULL DEFAULT ''",
    "ALTER TABLE tasks ADD COLUMN acceptance_criteria TEXT NOT NULL DEFAULT '[]'",
    "ALTER TABLE tasks ADD COLUMN validation_strategy TEXT NOT NULL DEFAULT ''",
    "ALTER TABLE tasks ADD COLUMN validation TEXT NOT NULL DEFAULT ''",
    # Estándar global de reportes QA (GLOBAL_QA_REPORT_STANDARD)
    """CREATE TABLE IF NOT EXISTS qa_reports (
      id INTEGER PRIMARY KEY AUTOINCREMENT,
      task_id INTEGER NOT NULL UNIQUE REFERENCES tasks(id) ON DELETE CASCADE,
      project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
      intervention_type TEXT NOT NULL DEFAULT 'Nueva Funcionalidad',
      environment TEXT NOT NULL DEFAULT '',
      verdict TEXT NOT NULL DEFAULT 'APROBADO'
        CHECK (verdict IN ('APROBADO','APROBADO CON OBSERVACIONES','BLOQUEADO')),
      summary TEXT NOT NULL DEFAULT '',
      changes_trace TEXT NOT NULL DEFAULT '[]',
      test_matrix TEXT NOT NULL DEFAULT '[]',
      findings_resolved TEXT NOT NULL DEFAULT '[]',
      findings_pending TEXT NOT NULL DEFAULT '[]',
      commands_output TEXT NOT NULL DEFAULT '',
      evidence_links TEXT NOT NULL DEFAULT '[]',
      agent TEXT NOT NULL DEFAULT '',
      created_at TEXT NOT NULL,
      updated_at TEXT NOT NULL
    )""",
    "CREATE INDEX IF NOT EXISTS ix_qa_reports_project ON qa_reports(project_id, updated_at DESC)",
    # Capturas de evidencia QA en test_runs y qa_reports
    "ALTER TABLE test_runs ADD COLUMN screenshots TEXT NOT NULL DEFAULT '[]'",
    "ALTER TABLE qa_reports ADD COLUMN screenshots TEXT NOT NULL DEFAULT '[]'",
    # S2S-089: auditoría en tiempo real de accesos de agentes
    """CREATE TABLE IF NOT EXISTS agent_access_logs (
      id INTEGER PRIMARY KEY AUTOINCREMENT,
      project_id TEXT NOT NULL DEFAULT '',
      task_id INTEGER,
      agent TEXT NOT NULL,
      client TEXT NOT NULL DEFAULT '',
      action TEXT NOT NULL DEFAULT '',
      method TEXT NOT NULL DEFAULT 'GET',
      path TEXT NOT NULL DEFAULT '',
      status INTEGER NOT NULL DEFAULT 200,
      ok INTEGER NOT NULL DEFAULT 1,
      duration_ms INTEGER NOT NULL DEFAULT 0,
      summary TEXT NOT NULL DEFAULT '',
      data TEXT NOT NULL DEFAULT '{}',
      created_at TEXT NOT NULL
    )""",
    "CREATE INDEX IF NOT EXISTS ix_agent_access_created ON agent_access_logs(created_at DESC)",
    "CREATE INDEX IF NOT EXISTS ix_agent_access_project ON agent_access_logs(project_id, created_at DESC)",
    "CREATE INDEX IF NOT EXISTS ix_agent_access_agent ON agent_access_logs(agent, created_at DESC)",
    # S2S-104: lecciones consolidadas e índice de búsqueda para tareas cerradas o con QA
    """CREATE TABLE IF NOT EXISTS task_lessons (
      task_id INTEGER PRIMARY KEY REFERENCES tasks(id) ON DELETE CASCADE,
      workspace_id TEXT NOT NULL DEFAULT 'default',
      project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
      code TEXT NOT NULL DEFAULT '',
      title TEXT NOT NULL DEFAULT '',
      status TEXT NOT NULL DEFAULT 'done',
      summary TEXT NOT NULL DEFAULT '',
      lessons TEXT NOT NULL DEFAULT '[]',
      modules TEXT NOT NULL DEFAULT '[]',
      updated_at TEXT NOT NULL
    )""",
    "CREATE INDEX IF NOT EXISTS ix_task_lessons_project ON task_lessons(project_id, updated_at DESC)",
    "CREATE INDEX IF NOT EXISTS ix_task_lessons_ws ON task_lessons(workspace_id, updated_at DESC)",
]
