// S2S-117 CA-05: qué va a pasar al restablecer el acceso a PostgreSQL, antes de hacerlo. Si Spec2Ship corre como
// administrador el sistema no pregunta nada (ni UAC ni el diálogo de macOS/Linux), así que la confirmación del panel
// es la única ocasión de cancelar.
const ES = (es) => es

export function resetConfirmation(platform, elevated, L = ES) {
  const windows = platform === 'windows'
  const steps = [
    windows
      ? L('Se pone una contraseña nueva al usuario «postgres». Otros programas que usen la actual tendrán que usar la nueva.',
        'The “postgres” user gets a new password. Other programs using the current one will need the new one.')
      : L('Se crea tu usuario de PostgreSQL con una contraseña nueva y la base spec2ship.',
        'Your PostgreSQL user is created with a new password, plus the spec2ship database.'),
    L('Spec2Ship se reinicia y copia tus proyectos y tareas de SQLite a PostgreSQL. SQLite se conserva como copia.',
      'Spec2Ship restarts and copies your projects and tasks from SQLite to PostgreSQL. SQLite is kept as a copy.'),
  ]
  let warning = null
  if (elevated) {
    warning = L('Spec2Ship se ejecuta como administrador: el sistema no volverá a pedir permiso. Esta es la única confirmación.',
      'Spec2Ship runs as administrator: the system won’t ask for permission again. This is the only confirmation.')
  } else if (windows) {
    warning = L('Después Windows pedirá permiso de administrador (UAC). Si lo rechazas, Spec2Ship sigue con SQLite.',
      'Windows will then ask for administrator permission (UAC). If you decline, Spec2Ship stays on SQLite.')
  }
  return {
    always: true, // aunque el usuario haya desactivado «confirmar antes de ejecutar»
    danger: true,
    eyebrow: L('Base de datos', 'Database'),
    title: windows
      ? L('¿Restablecer la contraseña de PostgreSQL y pasar a PostgreSQL?', 'Reset the PostgreSQL password and switch to PostgreSQL?')
      : L('¿Preparar el acceso a PostgreSQL y pasar a PostgreSQL?', 'Set up PostgreSQL access and switch to PostgreSQL?'),
    steps,
    warning,
    ok: windows ? L('Restablecer y pasar', 'Reset and switch') : L('Preparar y pasar', 'Set up and switch'),
  }
}
