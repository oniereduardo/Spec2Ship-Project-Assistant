import { useEffect, useMemo, useState } from "react";
import { api, qs } from "@/core/api";
import { useData, useToast } from "@/core/live";
import { useT } from "@/core/i18n";
import Icon from "@/shared/components/Icons";
import { Btn, Field, GlassTabs, Modal, inputStyle } from "@/shared/components/Form";
import Markdown from "@/shared/components/Markdown";
import { ErrorLine } from "@/shared/components/Shared";

export default function Docs({ project, projects, arg, go, setCrumb }) {
  const { L } = useT();
  const toast = useToast();
  const { data: docs, error, reload: reloadDocs } = useData("/api/docs", ["doc"]);
  const [mode, setMode] = useState("read");
  const [drafts, setDrafts] = useState({});
  const [createOpen, setCreateOpen] = useState(false);
  const [creating, setCreating] = useState(false);
  const [newDoc, setNewDoc] = useState({
    title: "",
    scope: project && project !== "all" ? "project" : "global",
    project_id: project && project !== "all" ? project : (projects[0]?.id || ""),
    filename: "",
    content: "",
  });

  const handleCreateDoc = async (e) => {
    e.preventDefault();
    if (!newDoc.title.trim()) return;
    setCreating(true);
    try {
      const created = await api.post("/api/docs/file", {
        title: newDoc.title.trim(),
        scope: newDoc.scope,
        project_id: newDoc.scope === "project" ? newDoc.project_id : "",
        filename: newDoc.filename.trim(),
        content: newDoc.content,
      });
      await reloadDocs?.();
      setCreateOpen(false);
      setNewDoc({
        title: "",
        scope: project && project !== "all" ? "project" : "global",
        project_id: project && project !== "all" ? project : (projects[0]?.id || ""),
        filename: "",
        content: "",
      });
      toast(L("Guía o regla creada", "Guide or rule created"), created.name);
      go("docs", created.path);
      setMode("edit");
    } catch (err) {
      toast(L("No se pudo crear el documento", "Could not create document"), err.message, true);
    } finally {
      setCreating(false);
    }
  };

  const groups = useMemo(() => {
    if (!docs) return [];
    const g = [
      {
        id: "global",
        label: "Global",
        color: "#8B93A1",
        files: docs.filter((d) => d.scope === "global"),
      },
    ];
    projects
      .filter((p) => project === "all" || p.id === project)
      .forEach((p) => {
        g.push({
          id: p.id,
          label: p.short,
          color: p.color,
          files: docs.filter((d) => d.project_id === p.id),
        });
      });
    return g.filter((x) => x.files.length);
  }, [docs, projects, project]);

  const stripMd = (s = "") => String(s).replace(/\.md$/i, "");
  const path =
    arg ||
    groups[0]?.files.find((f) => f.name === "ORCHESTRATOR.md")?.path ||
    groups[0]?.files[0]?.path;
  const {
    data: doc,
    error: docError,
    reload,
  } = useData(path ? `/api/docs/file${qs({ path })}` : null, []);
  useEffect(() => {
    setCrumb(`docs / ${stripMd(path ?? "")}`);
  }, [path, setCrumb]);

  const draft = drafts[path] ?? doc?.content ?? "";
  const dirty = doc && drafts[path] != null && drafts[path] !== doc.content;
  const save = async () => {
    if (!dirty) return;
    try {
      await api.put("/api/docs/file", { path, content: drafts[path] });
      await reload();
      setDrafts((d) => {
        const n = { ...d };
        delete n[path];
        return n;
      });
      toast(
        L("Documento guardado", "Document saved"),
        stripMd(path.split("/").pop()),
      );
    } catch (e) {
      toast(L("No se pudo guardar", "Could not save"), e.message, true);
    }
  };
  const label = (f) => stripMd(f.name || f.path.split("/").pop());

  return (
    <section
      className="fill-view"
      style={{ display: "flex", flexWrap: "wrap", minHeight: 0 }}
    >
      <div
        style={{
          flex: "1 1 250px",
          maxWidth: 270,
          borderRight: "1px solid var(--line)",
          overflowY: "auto",
          height: "100%",
          padding: "12px 8px",
          background: "var(--card)",
        }}
      >
        <div style={{ padding: "0 6px 10px" }}>
          <Btn
            primary
            type="button"
            onClick={() => {
              setNewDoc((cur) => ({
                ...cur,
                scope: project && project !== "all" ? "project" : "global",
                project_id: project && project !== "all" ? project : (projects[0]?.id || ""),
              }));
              setCreateOpen(true);
            }}
            style={{ width: "100%", justifyContent: "center", padding: "7px 10px", fontSize: 12 }}
          >
            <Icon name="plus" size={12} stroke={2.2} />
            {L("Nueva guía o regla", "New guide or rule")}
          </Btn>
        </div>
        {error && <ErrorLine text={error} />}
        {!docs &&
          Array.from({ length: 8 }).map((_, i) => (
            <div
              key={i}
              className="skel"
              style={{ height: 22, margin: "6px 10px" }}
            />
          ))}
        {groups.map((g) => (
          <div key={g.id} style={{ marginBottom: 8 }}>
            <div
              style={{
                display: "flex",
                alignItems: "center",
                gap: 8,
                padding: "5px 10px",
                color: "var(--muted)",
              }}
            >
              <Icon name="folder" size={14} />
              <span style={{ fontWeight: 500, color: "var(--fg)" }}>
                {g.label}
              </span>
              <span
                style={{
                  width: 6,
                  height: 6,
                  borderRadius: "50%",
                  background: g.color,
                  marginLeft: "auto",
                }}
              />
            </div>
            {g.files.map((f) => (
              <button
                key={f.path}
                className={`nav hv ${path === f.path ? "on" : ""}`}
                onClick={() => go("docs", f.path)}
                title={f.path}
                style={{
                  width: "100%",
                  display: "flex",
                  alignItems: "center",
                  gap: 8,
                  padding: "5px 10px 5px 30px",
                  borderRadius: 6,
                  color: "var(--muted)",
                  textAlign: "left",
                }}
              >
                <span className="mono trunc" style={{ fontSize: 12, flex: 1 }}>
                  {label(f)}
                </span>
                {drafts[f.path] != null && (
                  <span
                    style={{
                      width: 6,
                      height: 6,
                      borderRadius: "50%",
                      background: "#D29922",
                    }}
                  />
                )}
              </button>
            ))}
          </div>
        ))}
      </div>

      <div
        style={{
          flex: "999 1 480px",
          minWidth: 0,
          height: "100%",
          overflowY: "auto",
          display: "flex",
          flexDirection: "column",
        }}
      >
        <div
          style={{
            display: "flex",
            alignItems: "center",
            gap: 10,
            padding: "10px 20px",
            borderBottom: "1px solid var(--line)",
            flexWrap: "wrap",
          }}
        >
          <span
            className="mono trunc"
            style={{
              fontSize: 12,
              color: "var(--muted)",
              flex: 1,
              minWidth: 200,
            }}
          >
            {stripMd((path ?? "").split("/").pop())}
          </span>
          <GlassTabs
            value={mode}
            onChange={setMode}
            label={L("Modo del documento", "Document mode")}
            btnStyle={{ padding: "4px 10px" }}
            options={[
              { id: "read", label: L("Lectura", "Read") },
              { id: "edit", label: L("Edición", "Edit") },
            ]}
          />
          <button
            className="btnp"
            onClick={save}
            disabled={!dirty}
            style={{
              display: "flex",
              alignItems: "center",
              gap: 8,
              padding: "6px 12px",
              borderRadius: 7,
              background: dirty ? "var(--acc)" : "var(--elev)",
              color: dirty ? "var(--accfg)" : "var(--muted)",
              fontWeight: 500,
              opacity: 1,
            }}
          >
            {L("Guardar", "Save")}{" "}
            <span className="mono" style={{ fontSize: 10.5, opacity: 0.75 }}>
              ⌘S
            </span>
          </button>
        </div>
        {docError && (
          <div style={{ padding: 20 }}>
            <ErrorLine text={docError} />
          </div>
        )}
        {mode === "read" ? (
          <div style={{ flex: 1, padding: "32px 24px 64px" }}>
            <div style={{ maxWidth: 760, margin: "0 auto" }}>
              {doc ? (
                <Markdown
                  source={draft}
                  onCopy={() =>
                    toast(
                      L("Bloque copiado", "Snippet copied"),
                      L("portapapeles", "clipboard"),
                    )
                  }
                />
              ) : (
                Array.from({ length: 10 }).map((_, i) => (
                  <div
                    key={i}
                    className="skel"
                    style={{
                      height: 16,
                      marginBottom: 12,
                      width: `${95 - (i % 4) * 12}%`,
                    }}
                  />
                ))
              )}
            </div>
          </div>
        ) : (
          <div
            style={{
              flex: 1,
              display: "flex",
              flexDirection: "column",
              padding: "16px 20px",
            }}
          >
            <label htmlFor="md-editor" className="sr-only">
              {L("Editor Markdown", "Markdown editor")}
            </label>
            <textarea
              id="md-editor"
              value={draft}
              spellCheck={false}
              className="mono"
              onChange={(e) =>
                setDrafts((d) => ({ ...d, [path]: e.target.value }))
              }
              onKeyDown={(e) => {
                if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === "s") {
                  e.preventDefault();
                  save();
                }
              }}
              style={{
                flex: 1,
                minHeight: 420,
                resize: "none",
                background: "var(--card)",
                border: "1px solid var(--line)",
                borderRadius: "10px 10px 0 0",
                padding: "18px 20px",
                fontSize: 12.5,
                lineHeight: 1.75,
                outline: "none",
              }}
            />
            <div
              className="mono"
              style={{
                display: "flex",
                alignItems: "center",
                gap: 14,
                padding: "7px 14px",
                border: "1px solid var(--line)",
                borderTop: 0,
                borderRadius: "0 0 10px 10px",
                background: "var(--elev)",
                fontSize: 11,
                color: "var(--muted)",
              }}
            >
              <span
                style={{
                  display: "inline-flex",
                  alignItems: "center",
                  gap: 6,
                  color: dirty ? "#D29922" : "#2FB67C",
                }}
              >
                <span
                  style={{
                    width: 6,
                    height: 6,
                    borderRadius: "50%",
                    background: dirty ? "#D29922" : "#2FB67C",
                  }}
                />
                {dirty
                  ? L("Cambios sin guardar", "Unsaved changes")
                  : L("Guardado", "Saved")}
              </span>
              <span>
                {draft.split("\n").length} {L("líneas", "lines")}
              </span>
              <span>Markdown · UTF-8</span>
            </div>
          </div>
        )}
      </div>

      {createOpen && (
        <Modal
          title={L("Nueva guía o regla", "New guide or rule")}
          onClose={() => setCreateOpen(false)}
          width={560}
        >
          <form onSubmit={handleCreateDoc} style={{ display: "flex", flexDirection: "column", gap: 12 }}>
            <Field label={L("Título", "Title")}>
              <input
                required
                value={newDoc.title}
                onChange={(e) => setNewDoc((c) => ({ ...c, title: e.target.value }))}
                placeholder={L("Ej. Guía de estilo de APIs REST", "E.g. REST API style guide")}
                style={inputStyle}
              />
            </Field>
            <div style={{ display: "grid", gridTemplateColumns: newDoc.scope === "project" ? "1fr 1fr" : "1fr", gap: 10 }}>
              <Field label={L("Ámbito", "Scope")}>
                <select
                  value={newDoc.scope}
                  onChange={(e) => setNewDoc((c) => ({ ...c, scope: e.target.value }))}
                  style={inputStyle}
                >
                  <option value="global">{L("Global (user-rules)", "Global (user-rules)")}</option>
                  {projects.length > 0 && (
                    <option value="project">{L("Proyecto específico", "Specific project")}</option>
                  )}
                </select>
              </Field>
              {newDoc.scope === "project" && (
                <Field label={L("Proyecto", "Project")}>
                  <select
                    required
                    value={newDoc.project_id}
                    onChange={(e) => setNewDoc((c) => ({ ...c, project_id: e.target.value }))}
                    style={inputStyle}
                  >
                    {projects.map((p) => (
                      <option key={p.id} value={p.id}>{p.name}</option>
                    ))}
                  </select>
                </Field>
              )}
            </div>
            <Field label={L("Nombre de archivo (opcional)", "File name (optional)")}>
              <input
                value={newDoc.filename}
                onChange={(e) => setNewDoc((c) => ({ ...c, filename: e.target.value }))}
                placeholder={L("Se genera automáticamente desde el título", "Generated automatically from title")}
                style={inputStyle}
              />
            </Field>
            <Field label={L("Contenido inicial (Markdown)", "Initial content (Markdown)")}>
              <textarea
                rows={7}
                value={newDoc.content}
                onChange={(e) => setNewDoc((c) => ({ ...c, content: e.target.value }))}
                placeholder={L("Describe convenciones, decisiones o reglas obligatorias…", "Describe conventions, decisions, or mandatory rules…")}
                style={{ ...inputStyle, fontFamily: "var(--mono)", fontSize: 12.5, resize: "vertical" }}
              />
            </Field>
            <div style={{ display: "flex", justifyContent: "flex-end", gap: 8, marginTop: 4 }}>
              <Btn type="button" variant="ghost" onClick={() => setCreateOpen(false)}>
                {L("Cancelar", "Cancel")}
              </Btn>
              <Btn primary type="submit" loading={creating}>
                {L("Crear documento", "Create document")}
              </Btn>
            </div>
          </form>
        </Modal>
      )}
    </section>
  );
}
