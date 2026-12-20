import { useState } from "react";
import { api } from "@/core/api";
import { useT } from "@/core/i18n";
import { useToast } from "@/core/live";
import { Btn } from "@/shared/components/Form";
import Icon from "@/shared/components/Icons";

/** Botón «Examinar» que abre el explorador nativo del sistema operativo y devuelve la ruta elegida. */
export default function PathBrowseButton({
  mode = "file",
  value = "",
  projectId = "",
  relativeToProject = false,
  extensions = [],
  title = "",
  onSelect,
  disabled = false,
  style = {},
  label,
}) {
  const { L } = useT();
  const toast = useToast();
  const [picking, setPicking] = useState(false);

  async function handleBrowse() {
    if (picking || disabled) return;
    setPicking(true);
    try {
      const res = await api.post("/api/system/pick-path", {
        mode,
        initial_path: value || "",
        project_id: projectId || "",
        relative_to_project: Boolean(relativeToProject),
        extensions,
        title:
          title ||
          (mode === "dir"
            ? L("Selecciona una carpeta", "Select a folder")
            : L("Selecciona un archivo", "Select a file")),
      });
      if (res && !res.cancelled && res.path != null) {
        onSelect?.(res.path, res.absolute_path ?? res.path);
      }
    } catch (e) {
      toast(
        e?.message ||
          L(
            "No se pudo abrir el explorador de archivos",
            "Could not open the file explorer",
          ),
        "err",
      );
    } finally {
      setPicking(false);
    }
  }

  return (
    <Btn
      type="button"
      variant="ghost"
      disabled={disabled}
      loading={picking}
      onClick={handleBrowse}
      title={
        mode === "dir"
          ? L("Elegir carpeta desde el explorador", "Choose folder from explorer")
          : L("Elegir archivo desde el explorador", "Choose file from explorer")
      }
      style={{ padding: "7px 11px", flex: "none", whiteSpace: "nowrap", ...style }}
    >
      <Icon name="folder" size={13} />
      {label ?? L("Examinar", "Browse")}
    </Btn>
  );
}
