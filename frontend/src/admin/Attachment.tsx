import { useMutation } from "@tanstack/react-query";
import { useEffect } from "react";
import { adminFile } from "../api";
import { ErrorText } from "../components/ui";

/** Adjunto de un cliente. Se descarga al pedirlo; el servidor solo da un tipo que el navegador pueda mostrar sin riesgo. */
export function Attachment({ path }: { path: string }) {
  const file = useMutation({
    mutationFn: async () => {
      const blob = await adminFile(path);
      return { type: blob.type, url: URL.createObjectURL(blob) };
    },
  });
  const url = file.data?.url;
  useEffect(() => () => { if (url) URL.revokeObjectURL(url); }, [url]);
  if (!file.data) {
    return (
      <>
        <button type="button" className="button small" disabled={file.isPending} onClick={() => file.mutate()}>{file.isPending ? "Abriendo…" : "Ver archivo"}</button>
        <ErrorText error={file.error} />
      </>
    );
  }
  if (file.data.type.startsWith("image/")) return <img className="attachment" src={url} alt="Foto enviada por el cliente" />;
  if (file.data.type.startsWith("audio/")) return <audio controls src={url} aria-label="Nota de voz del cliente" />;
  return <a className="button small" href={url} download={file.data.type === "application/pdf" ? "archivo.pdf" : "archivo"}>Descargar archivo</a>;
}
