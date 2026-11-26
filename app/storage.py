"""Persistencia de historiales exportados.

- Si GCS_BUCKET está definido -> sube el JSON a Cloud Storage (Cloud Run / producción).
- Si no -> escribe en la carpeta local `historial/` (desarrollo).

La autenticación a GCS usa Application Default Credentials:
  * Cloud Run: cuenta de servicio asignada al servicio.
  * Local: `gcloud auth application-default login`.
"""
import json
import os
from functools import lru_cache
from pathlib import Path

GCS_BUCKET = os.getenv("GCS_BUCKET", "").strip()
GCS_PREFIX = os.getenv("GCS_PREFIX", "historial").strip().strip("/")
LOCAL_DIR = Path(os.getenv("HISTORY_DIR", Path(__file__).resolve().parent.parent / "historial"))


def backend() -> str:
    return f"gs://{GCS_BUCKET}/{GCS_PREFIX}" if GCS_BUCKET else str(LOCAL_DIR)


@lru_cache(maxsize=1)
def _bucket():
    # Import diferido: en desarrollo local sin GCS no se requiere la librería cargada.
    from google.cloud import storage

    return storage.Client().bucket(GCS_BUCKET)


def guardar_json(ruta_relativa: str, contenido: dict) -> str:
    """Persiste `contenido` como JSON y devuelve la ubicación final."""
    data = json.dumps(contenido, ensure_ascii=False, indent=2)

    if GCS_BUCKET:
        ruta = f"{GCS_PREFIX}/{ruta_relativa}" if GCS_PREFIX else ruta_relativa
        blob = _bucket().blob(ruta)
        # if_generation_match=0 -> nunca sobrescribe un objeto existente.
        blob.upload_from_string(
            data.encode("utf-8"),
            content_type="application/json; charset=utf-8",
            if_generation_match=0,
        )
        return f"gs://{GCS_BUCKET}/{ruta}"

    archivo = LOCAL_DIR / ruta_relativa
    archivo.parent.mkdir(parents=True, exist_ok=True)
    archivo.write_text(data, encoding="utf-8")
    return f"historial/{ruta_relativa}"
