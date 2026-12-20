import { useCallback, useEffect, useRef, useState } from "react";
import { api, baseUrl } from "@/core/api";
import { useData, useToast } from "@/core/live";
import { useT } from "@/core/i18n";
import { ago, tint } from "@/shared/utils/util";
import { Btn } from "@/shared/components/Form";
import Icon, { Spinner } from "@/shared/components/Icons";
import { Card, CardHead } from "@/shared/components/Shared";

/** Tarjeta de actualizaciones de Spec2Ship (Ajustes › Sistema). */
export function UpdateCard() {
  const { lang, L } = useT();
  const toast = useToast();
  const { data: st, reload } = useData("/api/updates/status", ["update"]);
  const [checking, setChecking] = useState(false);
  const [starting, setStarting] = useState(false);

  const isChecking = checking || st?.status === "checking";
  const isAvailable = st?.status === "available";
  const isReady = st?.status === "ready_to_apply";
  const isBusy =
    isChecking ||
    starting ||
    st?.status === "downloading" ||
    st?.status === "applying" ||
    st?.status === "restarting";
  const canAuto = st?.can_auto_update !== false;

  const checkNow = async () => {
    if (isBusy) return;
    setChecking(true);
    try {
      const r = await api.post("/api/updates/check", {});
      reload();
      if (r?.status === "available") {
        toast(
          L(
            `Actualización v${r.latest_version} disponible`,
            `Update v${r.latest_version} available`,
          ),
        );
      } else if (r?.status === "up_to_date") {
        toast(
          L("Spec2Ship está actualizado", "Spec2Ship is up to date"),
          `v${r.current_version}`,
        );
      }
    } catch (e) {
      toast(
        L("No se pudo verificar actualizaciones", "Could not check for updates"),
        e.message,
        true,
      );
    } finally {
      setChecking(false);
    }
  };

  const downloadNow = async () => {
    if (isBusy || !canAuto) return;
    setStarting(true);
    try {
      await api.post("/api/updates/download", {});
      reload();
    } catch (e) {
      toast(
        L("No se pudo iniciar la descarga", "Could not start download"),
        e.message,
        true,
      );
    } finally {
      setStarting(false);
    }
  };

  return (
    <Card>
      <CardHead
        title={L("Actualizaciones", "Updates")}
        sub={L(
          "Verifica nuevas versiones en GitHub Releases al iniciar o de forma manual.",
          "Checks for new versions on GitHub Releases at startup or manually.",
        )}
        right={
          isAvailable && canAuto ? (
            <Btn
              primary
              type="button"
              onClick={downloadNow}
              disabled={isBusy}
              loading={starting}
              style={{ padding: "6px 12px", fontSize: 12 }}
            >
              {L("Actualizar ahora", "Update now")}
            </Btn>
          ) : (
            <div style={{ display: "inline-flex", alignItems: "center", gap: 8 }}>
              {isChecking && <Spinner size={14} />}
              <Btn
                type="button"
                onClick={checkNow}
                disabled={isBusy}
                style={{ padding: "6px 12px", fontSize: 12 }}
              >
                {L("Verificar actualizaciones", "Check for updates")}
              </Btn>
            </div>
          )
        }
      />

      <div style={{ padding: "14px 18px", display: "flex", flexDirection: "column", gap: 12 }}>
        <div
          style={{
            display: "flex",
            alignItems: "center",
            justifyContent: "space-between",
            gap: 12,
            flexWrap: "wrap",
          }}
        >
          <div style={{ display: "flex", alignItems: "center", gap: 8, flexWrap: "wrap" }}>
            <span style={{ fontSize: 12.5, color: "var(--muted)" }}>
              {L("Versión actual:", "Current version:")}
            </span>
            <span
              className="mono"
              style={{
                fontSize: 12,
                fontWeight: 600,
                padding: "2px 8px",
                borderRadius: 99,
                background: "var(--elev)",
                border: "1px solid var(--line)",
              }}
            >
              v{st?.current_version || "0.2.0"}
            </span>
            {st?.status === "up_to_date" && (
              <span
                style={{
                  fontSize: 11.5,
                  color: "#2FB67C",
                  display: "inline-flex",
                  alignItems: "center",
                  gap: 4,
                }}
              >
                <Icon name="check" size={12} stroke={2.4} />
                {L("Actualizado", "Up to date")}
              </span>
            )}
            {st?.is_git_repo === false && (
              <span
                className="mono"
                style={{
                  fontSize: 10.5,
                  padding: "2px 7px",
                  borderRadius: 99,
                  background: "rgba(210,153,34,.14)",
                  color: "#D29922",
                  border: "1px solid rgba(210,153,34,.35)",
                }}
              >
                {L("Instalación manual (ZIP)", "Manual install (ZIP)")}
              </span>
            )}
          </div>
          {st?.checked_at && (
            <span className="mono" style={{ fontSize: 11, color: "var(--muted)" }}>
              {L("Última comprobación:", "Last check:")} {ago(st.checked_at, lang)}
            </span>
          )}
        </div>

        {st?.error && (
          <div
            style={{
              padding: "9px 12px",
              borderRadius: 8,
              border: "1px solid rgba(240,82,82,.35)",
              background: "rgba(240,82,82,.1)",
              color: "#F05252",
              fontSize: 12,
            }}
          >
            {st.error}
          </div>
        )}

        {/* Banner informativo cuando se detecta una actualización */}
        {(isAvailable || isReady) && (
          <div
            style={{
              padding: "13px 14px",
              borderRadius: 10,
              border: `1px solid ${tint("#7C7CF0", 0.4)}`,
              background: tint("#7C7CF0", 0.08),
              display: "flex",
              flexDirection: "column",
              gap: 8,
            }}
          >
            <div
              style={{
                display: "flex",
                alignItems: "center",
                justifyContent: "space-between",
                gap: 8,
                flexWrap: "wrap",
              }}
            >
              <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
                <span
                  style={{
                    width: 8,
                    height: 8,
                    borderRadius: "50%",
                    background: "var(--acc)",
                    flex: "none",
                  }}
                />
                <span style={{ fontWeight: 600, fontSize: 13 }}>
                  {L("Nueva versión disponible:", "New version available:")}{" "}
                  <span className="mono">v{st.latest_version}</span>
                </span>
              </div>
              {st.release_url && (
                <a
                  href={st.release_url}
                  target="_blank"
                  rel="noreferrer"
                  style={{ fontSize: 11.5, color: "var(--acc)", textDecoration: "underline" }}
                >
                  {L("Ver en GitHub", "View on GitHub")}
                </a>
              )}
            </div>

            {st.release_notes ? (
              <div
                style={{
                  fontSize: 12,
                  color: "var(--fg)",
                  lineHeight: 1.5,
                  whiteSpace: "pre-wrap",
                  maxHeight: 180,
                  overflowY: "auto",
                  padding: "8px 10px",
                  borderRadius: 7,
                  background: "var(--bg)",
                  border: "1px solid var(--line)",
                }}
              >
                {st.release_notes}
              </div>
            ) : (
              <span style={{ fontSize: 12, color: "var(--muted)" }}>
                {L(
                  "Esta versión incluye mejoras y correcciones publicadas en el repositorio.",
                  "This release includes improvements and fixes published in the repository.",
                )}
              </span>
            )}

            {/* Aviso cuando la instalación se hizo desde ZIP sin Git */}
            {!canAuto && (
              <div
                style={{
                  padding: "10px 12px",
                  borderRadius: 8,
                  border: "1px solid rgba(210,153,34,.4)",
                  background: "rgba(210,153,34,.1)",
                  display: "flex",
                  flexDirection: "column",
                  gap: 6,
                  fontSize: 12,
                }}
              >
                <div style={{ display: "flex", alignItems: "center", gap: 6, fontWeight: 600, color: "#D29922" }}>
                  <Icon name="alert" size={14} stroke={2.1} />
                  {L(
                    "Actualización automática deshabilitada (instalación sin Git)",
                    "Automatic update disabled (non-Git installation)",
                  )}
                </div>
                <div style={{ color: "var(--fg)", lineHeight: 1.5 }}>
                  {L(
                    "Detectamos que instalaste Spec2Ship descargando el ZIP directo en lugar de usar Git. Para aplicar la nueva actualización manualmente:",
                    "We detected you installed Spec2Ship from a direct ZIP instead of Git. To apply the update manually:",
                  )}
                </div>
                <ol style={{ margin: "2px 0 0 18px", padding: 0, lineHeight: 1.55, color: "var(--fg)" }}>
                  <li>
                    {L("Descarga el ZIP actualizado desde ", "Download the updated ZIP from ")}
                    <a
                      href={st.zip_url || st.release_url}
                      target="_blank"
                      rel="noreferrer"
                      style={{ color: "var(--acc)", textDecoration: "underline" }}
                    >
                      {L("la página de la release", "the release page")}
                    </a>
                    .
                  </li>
                  <li>
                    {L(
                      "Descomprime y sobrescribe los archivos en la carpeta de Spec2Ship (tus proyectos, tareas y configuración no se pierden).",
                      "Unzip and overwrite the files in the Spec2Ship folder (your projects, tasks, and settings are preserved).",
                    )}
                  </li>
                  <li>
                    {L(
                      "Reinicia el servidor de Spec2Ship y recarga esta pestaña.",
                      "Restart the Spec2Ship server and reload this tab.",
                    )}
                  </li>
                </ol>
              </div>
            )}
          </div>
        )}
      </div>
    </Card>
  );
}

/**
 * Overlay y modal bloqueante global del ciclo de actualización:
 * - downloading: overlay con barra de progreso.
 * - ready_to_apply: modal persistente no cerrable (sobrevive F5) con botón «Aplicar actualización».
 * - applying / restarting: overlay vivo con pasos progresivos; espera a que el nuevo backend responda y recarga la pestaña.
 */
export function UpdateOverlay() {
  const { L } = useT();
  const toast = useToast();
  const { data: st, reload } = useData("/api/updates/status", ["update"]);
  const [applyingReq, setApplyingReq] = useState(false);
  const [waitingRestart, setWaitingRestart] = useState(false);
  const [restartMsg, setRestartMsg] = useState("");
  const [liveSteps, setLiveSteps] = useState([]);
  const [liveProgress, setLiveProgress] = useState(0);
  const prevPidRef = useRef(null);
  const targetVersionRef = useRef("");

  const status = waitingRestart ? "restarting" : st?.status || "idle";

  // Mantener pasos sincronizados mientras se descarga o aplica
  useEffect(() => {
    if (!st) return;
    if (st.pid && !prevPidRef.current) prevPidRef.current = st.pid;
    if (st.latest_version) targetVersionRef.current = st.latest_version;
    if (Array.isArray(st.steps_log) && st.steps_log.length) {
      setLiveSteps(st.steps_log);
    } else if (st.step) {
      setLiveSteps((prev) => (prev[prev.length - 1] === st.step ? prev : [...prev, st.step]));
    }
    if (typeof st.progress === "number" && st.progress > 0) {
      setLiveProgress(st.progress);
    }
    if (st.status === "restarting") {
      setWaitingRestart(true);
    }
  }, [st]);

  // Polling frecuente mientras descarga o aplica (el script escribe update_state.json fuera del proceso FastAPI)
  useEffect(() => {
    if (!["downloading", "applying", "restarting"].includes(status)) return undefined;
    let alive = true;
    const id = setInterval(async () => {
      if (!alive) return;
      try {
        const res = await fetch(`${baseUrl()}/api/updates/status`, { cache: "no-store" });
        if (!res.ok) throw new Error("offline");
        const data = await res.json();
        if (!alive) return;
        if (Array.isArray(data.steps_log) && data.steps_log.length) setLiveSteps(data.steps_log);
        if (typeof data.progress === "number") setLiveProgress(data.progress);
        if (data.status === "restarting") {
          setWaitingRestart(true);
          setRestartMsg(L("Reiniciando servidor de Spec2Ship…", "Restarting Spec2Ship server…"));
        } else if (data.status === "ready_to_apply" || data.status === "available" || data.status === "error") {
          reload();
        } else if (waitingRestart && data.pid && prevPidRef.current && data.pid !== prevPidRef.current) {
          setRestartMsg(L("Servidor reiniciado · Recargando interfaz…", "Server restarted · Reloading interface…"));
          setLiveProgress(100);
          setTimeout(() => window.location.reload(), 600);
        }
      } catch {
        // Durante el reinicio el backend se detiene brevemente: seguimos vivos en el front esperando reconexión
        if (status === "applying" || status === "restarting") {
          setWaitingRestart(true);
          setRestartMsg(L("Reiniciando servidor · Esperando reconexión…", "Restarting server · Waiting for reconnection…"));
          setLiveProgress((p) => Math.max(p, 92));
        }
      }
    }, 650);
    return () => {
      alive = false;
      clearInterval(id);
    };
  }, [status, waitingRestart, reload, L]);

  // Polling dedicado a /api/health cuando estamos esperando que el backend vuelva tras el reinicio
  useEffect(() => {
    if (!waitingRestart) return undefined;
    let alive = true;
    let sawOffline = false;
    const id = setInterval(async () => {
      if (!alive) return;
      try {
        const res = await fetch(`${baseUrl()}/api/health`, { cache: "no-store" });
        if (!res.ok) {
          sawOffline = true;
          return;
        }
        const h = await res.json();
        if (!alive) return;
        const pidChanged = Boolean(h.pid && prevPidRef.current && h.pid !== prevPidRef.current);
        const verChanged = Boolean(targetVersionRef.current && h.version === targetVersionRef.current);
        if (pidChanged || verChanged || sawOffline) {
          setRestartMsg(L("Servidor reiniciado · Recargando pestaña…", "Server restarted · Reloading tab…"));
          setLiveProgress(100);
          clearInterval(id);
          setTimeout(() => window.location.reload(), 600);
        }
      } catch {
        sawOffline = true;
      }
    }, 600);
    return () => {
      alive = false;
      clearInterval(id);
    };
  }, [waitingRestart, L]);

  const applyNow = useCallback(async () => {
    if (applyingReq) return;
    setApplyingReq(true);
    prevPidRef.current = st?.pid || prevPidRef.current;
    try {
      await api.post("/api/updates/apply", {});
      reload();
    } catch (e) {
      toast(
        L("No se pudo aplicar la actualización", "Could not apply update"),
        e.message,
        true,
      );
    } finally {
      setApplyingReq(false);
    }
  }, [applyingReq, st?.pid, reload, toast, L]);

  if (!["downloading", "ready_to_apply", "applying", "restarting"].includes(status)) {
    return null;
  }

  const backdropStyle = {
    position: "fixed",
    inset: 0,
    zIndex: 9999,
    background: "rgba(5, 6, 10, 0.72)",
    backdropFilter: "blur(8px)",
    WebkitBackdropFilter: "blur(8px)",
    display: "grid",
    placeItems: "center",
    padding: 20,
  };

  // 1. Descargando actualización
  if (status === "downloading") {
    const pct = Math.max(5, Math.min(100, st?.progress ?? liveProgress ?? 10));
    return (
      <div style={backdropStyle} role="alertdialog" aria-modal="true" aria-label={L("Descargando actualización", "Downloading update")}>
        <div
          className="glass-strong"
          style={{
            width: "min(440px, 100%)",
            borderRadius: 16,
            padding: 24,
            display: "flex",
            flexDirection: "column",
            gap: 14,
            border: "1px solid var(--line)",
          }}
        >
          <div style={{ display: "flex", alignItems: "center", gap: 10 }}>
            <Spinner size={18} />
            <div style={{ display: "flex", flexDirection: "column", gap: 2 }}>
              <span style={{ fontSize: 15, fontWeight: 600 }}>
                {L("Descargando actualización", "Downloading update")}
              </span>
              <span className="mono" style={{ fontSize: 11.5, color: "var(--muted)" }}>
                v{st?.latest_version}
              </span>
            </div>
          </div>

          <div style={{ display: "flex", flexDirection: "column", gap: 6 }}>
            <div style={{ display: "flex", justifyContent: "space-between", fontSize: 12, color: "var(--muted)" }}>
              <span>{st?.step || L("Descargando desde GitHub…", "Downloading from GitHub…")}</span>
              <span className="mono">{pct}%</span>
            </div>
            <div
              style={{
                width: "100%",
                height: 8,
                borderRadius: 99,
                background: "var(--elev)",
                overflow: "hidden",
              }}
            >
              <div
                style={{
                  width: `${pct}%`,
                  height: "100%",
                  borderRadius: 99,
                  background: "var(--acc)",
                  transition: "width 240ms ease",
                }}
              />
            </div>
          </div>
        </div>
      </div>
    );
  }

  // 2. Ventana emergente bloqueante (no cerrable, persiste incluso tras refrescar)
  if (status === "ready_to_apply") {
    return (
      <div style={backdropStyle} role="alertdialog" aria-modal="true" aria-label={L("Actualización lista para aplicar", "Update ready to apply")}>
        <div
          className="glass-strong"
          style={{
            width: "min(500px, 100%)",
            borderRadius: 16,
            padding: 24,
            display: "flex",
            flexDirection: "column",
            gap: 14,
            border: "1px solid var(--line)",
          }}
        >
          <div style={{ display: "flex", alignItems: "center", gap: 10 }}>
            <span
              style={{
                width: 36,
                height: 36,
                borderRadius: 10,
                background: tint("#7C7CF0", 0.18),
                color: "var(--acc)",
                display: "grid",
                placeItems: "center",
                flex: "none",
              }}
            >
              <Icon name="spark" size={18} stroke={2} />
            </span>
            <div style={{ display: "flex", flexDirection: "column", gap: 2 }}>
              <span style={{ fontSize: 15.5, fontWeight: 600 }}>
                {L("Actualización lista para aplicar", "Update ready to apply")}
              </span>
              <span className="mono" style={{ fontSize: 11.5, color: "var(--muted)" }}>
                v{st?.current_version} → v{st?.latest_version}
              </span>
            </div>
          </div>

          <div
            style={{
              padding: "12px 14px",
              borderRadius: 10,
              border: "1px solid rgba(210,153,34,.45)",
              background: "rgba(210,153,34,.12)",
              display: "flex",
              gap: 10,
              alignItems: "flex-start",
              fontSize: 12.5,
              lineHeight: 1.5,
            }}
          >
            <Icon name="alert" size={16} stroke={2.1} style={{ color: "#D29922", marginTop: 2, flex: "none" }} />
            <span>
              {L(
                "Antes de aplicar la actualización, asegúrate de que ningún agente esté en funcionamiento para evitar una desincronización de las tareas. El servidor se reiniciará y esta pestaña se recargará automáticamente al finalizar.",
                "Before applying the update, make sure no agent is currently running to avoid task desynchronization. The server will restart and this tab will reload automatically when finished.",
              )}
            </span>
          </div>

          {st?.git_outdated && (
            <div
              data-testid="update-git-outdated"
              style={{
                padding: "9px 12px",
                borderRadius: 8,
                border: "1px solid rgba(240,82,82,.4)",
                background: "rgba(240,82,82,.1)",
                color: "#F05252",
                fontSize: 12,
              }}
            >
              {L(
                `Git ${st.git_version} es anterior a ${st.git_min} y no puede descargar esta actualización (el repositorio usa SHA-256). Actualiza Git y vuelve a intentarlo.`,
                `Git ${st.git_version} is older than ${st.git_min} and cannot download this update (the repository uses SHA-256). Update Git and try again.`,
              )}
            </div>
          )}

          {st?.dirty && (
            <div
              style={{
                padding: "9px 12px",
                borderRadius: 8,
                border: "1px solid rgba(240,82,82,.4)",
                background: "rgba(240,82,82,.1)",
                color: "#F05252",
                fontSize: 12,
              }}
            >
              {L(
                "Hay cambios locales sin guardar en el repositorio de Spec2Ship. Guárdalos o descártalos antes de aplicar.",
                "There are unsaved local changes in the Spec2Ship repository. Commit or discard them before applying.",
              )}
              {Array.isArray(st?.dirty_files) && st.dirty_files.length > 0 && (
                <ul
                  style={{
                    margin: "6px 0 0",
                    paddingLeft: 18,
                    fontFamily: "var(--mono, ui-monospace, monospace)",
                    fontSize: 11.5,
                  }}
                >
                  {st.dirty_files.map((f) => (
                    <li key={f}>{f}</li>
                  ))}
                </ul>
              )}
            </div>
          )}

          <div style={{ display: "flex", justifyContent: "flex-end", paddingTop: 4 }}>
            <Btn
              primary
              type="button"
              onClick={applyNow}
              loading={applyingReq}
              disabled={applyingReq || Boolean(st?.dirty) || Boolean(st?.git_outdated)}
              style={{ padding: "8px 16px", fontSize: 13 }}
            >
              {L("Aplicar actualización", "Apply update")}
            </Btn>
          </div>
        </div>
      </div>
    );
  }

  // 3. Aplicando actualización y reiniciando servidor (mantiene el front vivo hasta que el backend vuelva)
  const pct = Math.max(10, Math.min(100, liveProgress || st?.progress || 15));
  const currentStep = restartMsg || st?.step || L("Aplicando actualización…", "Applying update…");
  return (
    <div style={backdropStyle} role="alertdialog" aria-modal="true" aria-label={L("Aplicando actualización", "Applying update")}>
      <div
        className="glass-strong"
        style={{
          width: "min(480px, 100%)",
          borderRadius: 16,
          padding: 24,
          display: "flex",
          flexDirection: "column",
          gap: 14,
          border: "1px solid var(--line)",
        }}
      >
        <div style={{ display: "flex", alignItems: "center", gap: 10 }}>
          <Spinner size={18} />
          <div style={{ display: "flex", flexDirection: "column", gap: 2 }}>
            <span style={{ fontSize: 15, fontWeight: 600 }}>
              {L("Aplicando actualización", "Applying update")}
            </span>
            <span className="mono" style={{ fontSize: 11.5, color: "var(--muted)" }}>
              v{st?.latest_version || targetVersionRef.current}
            </span>
          </div>
        </div>

        <div style={{ display: "flex", flexDirection: "column", gap: 6 }}>
          <div style={{ display: "flex", justifyContent: "space-between", fontSize: 12.5 }}>
            <span>{currentStep}</span>
            <span className="mono" style={{ color: "var(--muted)" }}>{pct}%</span>
          </div>
          <div
            style={{
              width: "100%",
              height: 8,
              borderRadius: 99,
              background: "var(--elev)",
              overflow: "hidden",
            }}
          >
            <div
              style={{
                width: `${pct}%`,
                height: "100%",
                borderRadius: 99,
                background: "var(--acc)",
                transition: "width 300ms ease",
              }}
            />
          </div>
        </div>

        {liveSteps.length > 0 && (
          <div
            style={{
              padding: "10px 12px",
              borderRadius: 9,
              background: "var(--bg)",
              border: "1px solid var(--line)",
              display: "flex",
              flexDirection: "column",
              gap: 5,
              maxHeight: 150,
              overflowY: "auto",
              fontSize: 11.5,
            }}
          >
            {liveSteps.map((line, i) => {
              const isLast = i === liveSteps.length - 1 && pct < 100;
              return (
                <div key={`${line}-${i}`} style={{ display: "flex", alignItems: "center", gap: 7, color: isLast ? "var(--fg)" : "var(--muted)" }}>
                  <span style={{ width: 6, height: 6, borderRadius: "50%", background: isLast ? "var(--acc)" : "#2FB67C", flex: "none" }} />
                  <span>{line}</span>
                </div>
              );
            })}
          </div>
        )}
      </div>
    </div>
  );
}
