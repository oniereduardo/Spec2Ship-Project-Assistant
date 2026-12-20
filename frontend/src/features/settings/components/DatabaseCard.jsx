import { useEffect, useRef, useState } from "react";
import { api, baseUrl } from "@/core/api";
import { useData, useToast } from "@/core/live";
import { useT } from "@/core/i18n";
import { Btn, inputStyle } from "@/shared/components/Form";
import { Spinner } from "@/shared/components/Icons";
import { Card, CardHead } from "@/shared/components/Shared";
import { useConfirm } from "@/shared/components/Confirm";
import { resetConfirmation } from "../utils/databaseReset";
import { usePanelSession } from "@/shared/components/PairBrowser";

const NEEDS_PASSWORD = ["auth", "role"];
const CAN_RETRY = ["no-server", "no-db", "migration-failed", "error", "pending-migration"];

// S2S-120: qué pide cada sistema al restablecer el acceso
const RESET_TEXT = {
  windows: [
    "¿No la recuerdas? Spec2Ship puede restablecerla: Windows pedirá permiso de administrador. Otros programas que usen la contraseña de «postgres» tendrán que usar la nueva.",
    "Don't remember it? Spec2Ship can reset it: Windows will ask for administrator permission. Other programs using the “postgres” password will need the new one.",
  ],
  darwin: [
    "¿No la sabes? Spec2Ship puede crear tu usuario de PostgreSQL con una contraseña nueva y la base spec2ship. Si PostgreSQL no es de Homebrew, macOS pedirá tu contraseña de administrador.",
    "Don't know it? Spec2Ship can create your PostgreSQL user with a new password and the spec2ship database. If PostgreSQL isn't from Homebrew, macOS will ask for your administrator password.",
  ],
  linux: [
    "¿No la sabes? Spec2Ship puede crear tu usuario de PostgreSQL con una contraseña nueva y la base spec2ship. El sistema pedirá permiso de administrador; sin escritorio te dará el comando para la terminal.",
    "Don't know it? Spec2Ship can create your PostgreSQL user with a new password and the spec2ship database. The system will ask for administrator permission; without a desktop it gives you the terminal command.",
  ],
};

const box = (color) => ({
  padding: "10px 12px",
  borderRadius: 8,
  border: `1px solid ${color}55`,
  background: `${color}14`,
  fontSize: 12.5,
  lineHeight: 1.5,
});

/** S2S-117: base de datos de Spec2Ship y paso a PostgreSQL sin ejecutar scripts (Ajustes › Sistema). */
export function DatabaseCard() {
  const { L } = useT();
  const toast = useToast();
  const session = usePanelSession();
  const confirm = useConfirm();
  const { data: st, reload } = useData("/api/system/database", ["database"]);
  const [password, setPassword] = useState("");
  const [busy, setBusy] = useState("");
  const [waiting, setWaiting] = useState(false);
  const pidRef = useRef(null);

  const switching = ["waiting-admin", "restarting"].includes(st?.switch?.status);
  useEffect(() => {
    if (st?.pid && !waiting) pidRef.current = st.pid;
  }, [st?.pid, waiting]);

  // Mientras se espera a UAC o al reinicio: se consulta el estado y, cuando el backend vuelve con otro pid, se recarga.
  useEffect(() => {
    if (!waiting && !switching) return undefined;
    let sawOffline = false;
    const id = setInterval(async () => {
      try {
        const res = await fetch(`${baseUrl()}/api/health`, { cache: "no-store" });
        if (!res.ok) throw new Error(String(res.status));
        const h = await res.json();
        if ((h.pid && pidRef.current && h.pid !== pidRef.current) || sawOffline) {
          clearInterval(id);
          setTimeout(() => window.location.reload(), 600);
          return;
        }
        reload();
      } catch {
        sawOffline = true;
      }
    }, 1500);
    return () => clearInterval(id);
  }, [waiting, switching, reload]);

  useEffect(() => {
    if (st?.switch?.status === "error") setWaiting(false);
  }, [st?.switch?.status]);

  const copyCommand = async (cmd) => {
    try {
      await navigator.clipboard.writeText(cmd);
      toast(L("Comando copiado", "Command copied"));
    } catch {
      toast(L("No se pudo copiar: selecciónalo a mano", "Could not copy: select it manually"), "error");
    }
  };

  const run = async (kind, path, body = {}) => {
    setBusy(kind);
    try {
      await api.post(path, body);
      setPassword("");
      setWaiting(true);
      reload();
    } catch (e) {
      toast(e.message, "error");
    } finally {
      setBusy("");
    }
  };

  if (!st) return null;
  const state = st.state ?? {};
  const reason = state.reason ?? "";
  const migrated = state.migrated;
  const onPg = st.engine === "postgresql";
  const paired = session.paired;

  // S2S-123: el puerto solo se nombra cuando no es el habitual (otro PostgreSQL ocupaba el 5432)
  const pgPort = st.pg_port && st.pg_port !== 5432 ? L(`, puerto ${st.pg_port}`, `, port ${st.pg_port}`) : "";
  const title = onPg ? `PostgreSQL 16 (spec2ship${pgPort})` : "SQLite";
  return (
    <Card>
      <CardHead
        title={L("Base de datos", "Database")}
        sub={L(`Spec2Ship usa ${title}.`, `Spec2Ship uses ${title}.`)}
      />
      <div style={{ padding: "14px 18px", display: "flex", flexDirection: "column", gap: 10 }}>
        {onPg && migrated?.at && (
          <div style={{ ...box("#2FB67C"), color: "#2FB67C" }}>
            {L(
              `Datos copiados desde SQLite: ${migrated.projects ?? 0} proyectos y ${migrated.tasks ?? 0} tareas. SQLite queda como copia en ${migrated.sqlite_path || st.sqlite_path}.`,
              `Data copied from SQLite: ${migrated.projects ?? 0} projects and ${migrated.tasks ?? 0} tasks. SQLite is kept as a copy at ${migrated.sqlite_path || st.sqlite_path}.`,
            )}
          </div>
        )}

        {onPg && state.ignored_pgpassword && (
          <div data-testid="db-ignored-pgpassword" style={{ ...box("#F0B429") }}>
            {L(
              "La variable de entorno PGPASSWORD de este equipo tiene una contraseña que PostgreSQL rechaza. Spec2Ship la ignora y usa la que guardó (pgpass). Bórrala o actualízala si otro programa la usa.",
              "This computer's PGPASSWORD environment variable holds a password PostgreSQL rejects. Spec2Ship ignores it and uses the saved one (pgpass). Remove or update it if another program uses it.",
            )}
          </div>
        )}

        {!onPg && reason && reason !== "forced" && (
          <div style={{ ...box("#F0B429") }}>
            <strong>{L("Sigue con SQLite: ", "Still on SQLite: ")}</strong>
            {state.message}
            {state.detail ? <span style={{ display: "block", color: "var(--muted)", marginTop: 4 }}>{state.detail}</span> : null}
            {NEEDS_PASSWORD.includes(reason) && (
              <span style={{ display: "block", marginTop: 4 }}>
                {L(
                  "Escribe la contraseña de PostgreSQL y Spec2Ship se reiniciará, creará la base y copiará tus datos (SQLite se conserva).",
                  "Enter the PostgreSQL password and Spec2Ship will restart, create the database and copy your data (SQLite is kept).",
                )}
              </span>
            )}
          </div>
        )}

        {switching && (
          <div style={{ ...box("#3B82F6"), display: "flex", alignItems: "center", gap: 8 }}>
            <Spinner />
            <span>{st.switch.step}</span>
          </div>
        )}
        {st.switch?.status === "error" && st.switch.error && (
          <div style={{ ...box("#F05252"), color: "#F05252" }}>
            {st.switch.error}
            {st.switch.command && (
              <div style={{ display: "flex", gap: 8, alignItems: "center", marginTop: 8, flexWrap: "wrap" }}>
                <code className="mono" style={{ flex: 1, minWidth: 220, padding: "6px 8px", borderRadius: 6, background: "var(--elev)", color: "var(--text)", fontSize: 11.5, wordBreak: "break-all" }}>
                  {st.switch.command}
                </code>
                <Btn type="button" onClick={() => copyCommand(st.switch.command)}>
                  {L("Copiar", "Copy")}
                </Btn>
              </div>
            )}
          </div>
        )}

        {!onPg && !switching && (NEEDS_PASSWORD.includes(reason) || CAN_RETRY.includes(reason)) && !paired && (
          <span style={{ fontSize: 12, color: "var(--muted)" }}>
            {L(
              "Empareja este navegador (Ajustes › General) para cambiar la base de datos desde aquí.",
              "Pair this browser (Settings › General) to change the database from here.",
            )}
          </span>
        )}

        {!onPg && !switching && paired && NEEDS_PASSWORD.includes(reason) && (
          <form
            onSubmit={(e) => {
              e.preventDefault();
              if (password) run("save", "/api/system/database/credentials", { password, user: "postgres" });
            }}
            style={{ display: "flex", gap: 8, flexWrap: "wrap", alignItems: "center" }}
          >
            <input
              type="password"
              autoComplete="current-password"
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              placeholder={L("Contraseña de «postgres»", "“postgres” password")}
              aria-label={L("Contraseña de «postgres»", "“postgres” password")}
              style={{ ...inputStyle, flex: 1, minWidth: 220 }}
            />
            <Btn primary type="submit" loading={busy === "save"} disabled={!password || Boolean(busy)}>
              {L("Guardar y pasar a PostgreSQL", "Save and switch to PostgreSQL")}
            </Btn>
          </form>
        )}

        {!onPg && !switching && paired && st.can_reset && NEEDS_PASSWORD.includes(reason) && (
          <div style={{ display: "flex", alignItems: "center", gap: 10, flexWrap: "wrap", fontSize: 12, color: "var(--muted)" }}>
            <span style={{ flex: 1, minWidth: 220 }}>
              {L(
                ...RESET_TEXT[st.platform === "windows" ? "windows" : st.platform === "darwin" ? "darwin" : "linux"],
              )}
            </span>
            <Btn type="button" loading={busy === "reset"} disabled={Boolean(busy)}
              onClick={async () => {
                const { steps, ...opts } = resetConfirmation(st.platform, st.elevated, L);
                const detail = steps.map((t, i) => (
                  <span key={i} style={{ display: "block", marginTop: i ? 6 : 0 }}>{`${i + 1}. ${t}`}</span>
                ));
                if (await confirm({ ...opts, detail }))
                  run("reset", "/api/system/database/reset-postgres", { confirm: true });
              }}>
              {st.platform === "windows"
                ? L("Restablecer la contraseña", "Reset the password")
                : L("Preparar el acceso", "Set up access")}
            </Btn>
          </div>
        )}

        {!onPg && !switching && paired && CAN_RETRY.includes(reason) && (
          <div style={{ display: "flex", justifyContent: "flex-end" }}>
            <Btn type="button" loading={busy === "retry"} disabled={Boolean(busy)}
              onClick={() => run("retry", "/api/system/database/retry")}>
              {L("Reintentar el paso a PostgreSQL", "Retry switching to PostgreSQL")}
            </Btn>
          </div>
        )}
      </div>
    </Card>
  );
}

export default DatabaseCard;
