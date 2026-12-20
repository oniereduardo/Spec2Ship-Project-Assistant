import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useRef,
  useState,
} from "react";
import { useSettings } from "@/core/settings";
import { useT } from "@/core/i18n";
import { PlayIcon } from "@/shared/components/Icons";
import { useScrollLock } from "@/shared/utils/scroll";
import { usePresence } from "@/shared/utils/motion";

// Confirmación previa a ejecutar conectores y acciones (ajuste «confirm_run»).
const ConfirmContext = createContext(async () => true);

export function ConfirmProvider({ children }) {
  const { settings } = useSettings();
  const { L } = useT();
  const [req, setReq] = useState(null);
  const lastReq = useRef(null);
  const prevFocus = useRef(null);
  const resolver = useRef(null);
  const okBtn = useRef(null);
  const { mounted, state } = usePresence(!!req, 200);
  if (req) lastReq.current = req;
  const shown = req ?? lastReq.current;
  useScrollLock(mounted);

  const confirm = useCallback(
    (opts) => {
      if (settings.confirm_run === false && !opts.always)
        return Promise.resolve(true);
      prevFocus.current = typeof document !== "undefined" ? document.activeElement : null;
      return new Promise((resolve) => {
        resolver.current = resolve;
        setReq(opts);
      });
    },
    [settings.confirm_run],
  );
  const close = useCallback((v) => {
    resolver.current?.(v);
    resolver.current = null;
    setReq(null);
    const prev = prevFocus.current;
    if (prev && typeof prev.focus === "function" && document.contains(prev)) {
      setTimeout(() => { try { prev.focus(); } catch { /* ignore */ } }, 10);
    }
  }, []);

  useEffect(() => {
    if (!req) return undefined;
    const t = setTimeout(() => okBtn.current?.focus(), 20);
    const onKey = (e) => {
      if (e.key === "Escape") {
        e.stopPropagation();
        close(false);
      }
    };
    window.addEventListener("keydown", onKey, true);
    return () => {
      clearTimeout(t);
      window.removeEventListener("keydown", onKey, true);
    };
  }, [req, close]);

  return (
    <ConfirmContext.Provider value={confirm}>
      {children}
      {mounted && shown && (
        <div
          className="modal-backdrop"
          data-state={state}
          onClick={() => close(false)}
          style={{
            position: "fixed",
            inset: 0,
            background: "rgba(5,6,9,.52)",
            zIndex: 80,
            display: "grid",
            placeItems: "center",
            padding: 24,
          }}
        >
          <div
            className="modal-panel glass-strong"
            data-state={state}
            role="alertdialog"
            aria-modal="true"
            aria-label={shown?.eyebrow ?? L("Confirmar ejecución", "Confirm execution")}
            onClick={(e) => e.stopPropagation()}
            style={{
              width: "min(560px, 100%)",
              borderRadius: 14,
              overflow: "hidden",
            }}
          >
            <div
              style={{
                padding: "16px 18px",
                display: "flex",
                flexDirection: "column",
                gap: 6,
              }}
            >
              <span
                className="mono"
                style={{
                  fontSize: 10.5,
                  color: "var(--muted)",
                  letterSpacing: ".06em",
                  textTransform: "uppercase",
                }}
              >
                {shown.eyebrow ?? L("Confirmar ejecución", "Confirm execution")}
              </span>
              <span style={{ fontSize: 15, fontWeight: 600 }}>{shown.title}</span>
              {shown.detail && (
                <span
                  style={{
                    fontSize: 12.5,
                    color: "var(--muted)",
                    lineHeight: 1.55,
                  }}
                >
                  {shown.detail}
                </span>
              )}
            </div>
            {shown.command != null && (
            <div
              className="mono"
              style={{
                margin: "0 18px",
                padding: "10px 12px",
                borderRadius: 8,
                border: "1px solid var(--line)",
                background: "var(--bg)",
                fontSize: 12,
                overflowX: "auto",
                whiteSpace: "pre",
              }}
            >
              <span style={{ color: "var(--muted)" }}>
                {shown.prefix ?? "$"}{" "}
              </span>
              {shown.command}
            </div>
            )}
            {shown.warning && (
              <div
                style={{
                  margin: "10px 18px 0",
                  fontSize: 12,
                  color: "#D29922",
                }}
              >
                {shown.warning}
              </div>
            )}
            <div
              style={{
                display: "flex",
                justifyContent: "flex-end",
                gap: 8,
                padding: "16px 18px",
              }}
            >
              <button
                className="hv"
                onClick={() => close(false)}
                style={{
                  padding: "7px 14px",
                  borderRadius: 7,
                  border: "1px solid var(--line)",
                }}
              >
                {L("Cancelar", "Cancel")}
              </button>
              <button
                ref={okBtn}
                className="btnp"
                onClick={() => close(true)}
                style={{
                  display: "inline-flex",
                  alignItems: "center",
                  gap: 6,
                  padding: "7px 14px",
                  borderRadius: 7,
                  background: shown.danger ? "#F05252" : "var(--acc)",
                  color: shown.danger ? "#0B0D11" : "var(--accfg)",
                  fontWeight: 500,
                }}
              >
                <PlayIcon />
                {shown.ok ?? L("Ejecutar", "Run")}
              </button>
            </div>
            {!shown.always && (
            <div
              className="mono"
              style={{
                padding: "8px 18px",
                borderTop: "1px solid var(--line)",
                background: "color-mix(in srgb, var(--elev) 65%, transparent)",
                fontSize: 10.5,
                color: "var(--muted)",
              }}
            >
              {L(
                "Puedes desactivar esta confirmación en Ajustes · Seguridad de ejecución",
                "You can disable this confirmation in Settings · Run safety",
              )}
            </div>
            )}
          </div>
        </div>
      )}
    </ConfirmContext.Provider>
  );
}

export const useConfirm = () => useContext(ConfirmContext);
