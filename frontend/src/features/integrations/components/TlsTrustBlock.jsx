import { useRef, useState } from "react";
import { api } from "@/core/api";
import { useT } from "@/core/i18n";
import { Btn } from "@/shared/components/Form";
import { certRows, importPayload, shortFingerprint } from "../utils/tls";

const card = {
  padding: "9px 12px",
  borderRadius: 8,
  border: "1px solid var(--line)",
  background: "var(--card)",
  fontSize: 12,
  lineHeight: 1.5,
  color: "var(--fg)",
};

const warn = {
  padding: "8px 10px",
  borderRadius: 8,
  border: "1px solid rgba(210,153,34,.45)",
  background: "rgba(210,153,34,.08)",
  color: "#D29922",
  fontSize: 12,
  lineHeight: 1.5,
};

/** S2S-128: certificado de una conexión de GitLab/GitHub.
 *  - `tls` (resultado de «Probar ruta»): si el certificado no se acepta, lo muestra con «Confiar en este certificado».
 *  - `trusted` (certificado de confianza guardado): «Dejar de confiar».
 *  - «Importar certificado raíz» desde un archivo .pem/.crt/.cer.
 *  `onChanged(trusted)` tras cada cambio (el padre vuelve a probar la ruta). */
export default function TlsTrustBlock({ connId, apiBase = "", tls = null, trusted = null, onChanged }) {
  const { L } = useT();
  const [busy, setBusy] = useState("");
  const [error, setError] = useState("");
  const [note, setNote] = useState("");
  const file = useRef(null);
  const base = apiBase || (connId ? `/api/integrations/${connId}` : "");
  if (!base) return null;

  const run = async (kind, call) => {
    setBusy(kind);
    setError("");
    setNote("");
    try {
      const r = await call();
      onChanged?.(r.trusted ?? null);
      return r;
    } catch (e) {
      setError(e.message);
      return null;
    } finally {
      setBusy("");
    }
  };

  const trust = () =>
    run("trust", () =>
      apiBase
        ? api.post(`${apiBase}/tls/trust`, { sha256: tls.proposed.sha256 })
        : api.post(`/api/integrations/${connId}/tls/trust`, { sha256: tls.proposed.sha256 }),
    );
  const untrust = () =>
    run("untrust", () =>
      apiBase ? api.del(`${apiBase}/tls/trust`) : api.del(`/api/integrations/${connId}/tls/trust`),
    );
  const onFile = async (e) => {
    const f = e.target.files?.[0];
    e.target.value = "";
    if (!f) return;
    if (f.size > 300_000) {
      setError(L("El archivo es demasiado grande para ser un certificado", "The file is too large to be a certificate"));
      return;
    }
    const body = importPayload(await f.arrayBuffer());
    const r = await run("import", () =>
      apiBase ? api.post(`${apiBase}/tls/import`, body) : api.post(`/api/integrations/${connId}/tls/import`, body),
    );
    if (r && !r.tls?.ok)
      setNote(
        r.tls?.status === "untrusted"
          ? L(
              "Certificado guardado, pero el servidor sigue sin aceptarse con él: ¿es el raíz correcto?",
              "Certificate saved, but the server is still not accepted with it: is it the right root?",
            )
          : L(
              "Certificado guardado. No se pudo comprobar ahora con el servidor; prueba la ruta cuando responda.",
              "Certificate saved. It could not be checked with the server now; test the route when it answers.",
            ),
      );
  };

  const untrusted = tls?.status === "untrusted" && tls.proposed;
  const current = tls?.trusted ?? trusted;

  return (
    <div data-testid="tls-trust" style={{ display: "flex", flexDirection: "column", gap: 8 }}>
      {untrusted && (
        <div style={card} data-testid="tls-proposed">
          <div style={{ fontWeight: 500, marginBottom: 6 }}>
            {L("Certificado que presenta el servidor", "Certificate presented by the server")}
          </div>
          <dl style={{ display: "grid", gridTemplateColumns: "auto 1fr", gap: "2px 10px", margin: 0 }}>
            {certRows(tls.proposed, L).map(([k, v]) => (
              <div key={k} style={{ display: "contents" }}>
                <dt style={{ color: "var(--muted)" }}>{k}</dt>
                <dd className={k === "SHA-256" ? "mono" : undefined} style={{ margin: 0, wordBreak: "break-all" }}>
                  {v}
                </dd>
              </div>
            ))}
          </dl>
          {tls.chain?.length > 1 && (
            <div style={{ color: "var(--muted)", marginTop: 6 }}>
              {L("Cadena: ", "Chain: ")}
              {tls.chain.map((c) => c.subject || "?").join(" ← ")}
            </div>
          )}
          <div style={{ ...warn, marginTop: 8 }} role="note">
            {L(
              "Confía en él solo si es el proxy o el servidor de tu empresa: quien controle este certificado podría leer tu token. Compara la huella con la que te dé tu equipo de sistemas.",
              "Trust it only if it is your company's proxy or server: whoever controls this certificate could read your token. Compare the fingerprint with the one your IT team gives you.",
            )}
          </div>
          <div style={{ marginTop: 8 }}>
            <Btn type="button" onClick={trust} loading={busy === "trust"} disabled={!!busy}>
              {L("Confiar en este certificado", "Trust this certificate")}
            </Btn>
          </div>
        </div>
      )}

      {current && (
        <div style={{ ...card, display: "flex", alignItems: "center", gap: 8, flexWrap: "wrap" }} data-testid="tls-trusted">
          <span style={{ flex: 1, minWidth: 200 }}>
            {L("Certificado de confianza: ", "Trusted certificate: ")}
            <b>{current.subject || current.issuer}</b>
            <span className="mono" style={{ color: "var(--muted)", marginLeft: 6 }}>
              SHA-256 {shortFingerprint(current.sha256)}
            </span>
          </span>
          <Btn type="button" onClick={untrust} loading={busy === "untrust"} disabled={!!busy}>
            {L("Dejar de confiar", "Stop trusting")}
          </Btn>
        </div>
      )}

      <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
        <input
          ref={file}
          type="file"
          accept=".pem,.crt,.cer,.der"
          onChange={onFile}
          style={{ display: "none" }}
          data-testid="tls-import-input"
        />
        <Btn type="button" onClick={() => file.current?.click()} loading={busy === "import"} disabled={!!busy}>
          {L("Importar certificado raíz (.pem/.cer)", "Import root certificate (.pem/.cer)")}
        </Btn>
      </div>

      {note && <div style={warn}>{note}</div>}
      {error && (
        <span role="alert" style={{ fontSize: 12, color: "var(--bad)" }}>
          {error}
        </span>
      )}
    </div>
  );
}
