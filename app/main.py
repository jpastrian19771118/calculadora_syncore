import logging
import os
import secrets
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from fastapi import Depends, FastAPI, Form, HTTPException, Request
from fastapi.responses import RedirectResponse
from fastapi.templating import Jinja2Templates
from pydantic import BaseModel, Field
from starlette.middleware.sessions import SessionMiddleware

from . import storage
from .calculator import evaluar

log = logging.getLogger("uvicorn.error")

BASE_DIR = Path(__file__).resolve().parent
EN_CLOUD_RUN = bool(os.getenv("K_SERVICE"))  # Cloud Run inyecta K_SERVICE automáticamente

APP_USER = os.getenv("APP_USER", "syncore")
APP_PASSWORD = os.getenv("APP_PASSWORD", "Calc-Syncore-2026")
SECRET_KEY = os.getenv("SECRET_KEY", secrets.token_urlsafe(32))
SESSION_HTTPS_ONLY = os.getenv("SESSION_HTTPS_ONLY", str(EN_CLOUD_RUN)).lower() == "true"
TZ = ZoneInfo(os.getenv("APP_TZ", "America/Santiago"))

# Fail-fast: en Cloud Run no se permiten credenciales por defecto ni guardar en disco efímero.
if EN_CLOUD_RUN:
    faltantes = [v for v in ("APP_PASSWORD", "SECRET_KEY", "GCS_BUCKET") if not os.getenv(v)]
    if faltantes:
        raise RuntimeError(f"Variables requeridas en Cloud Run no definidas: {', '.join(faltantes)}")

app = FastAPI(title="Calculadora Syncore")
app.add_middleware(
    SessionMiddleware,
    secret_key=SECRET_KEY,
    same_site="lax",
    https_only=SESSION_HTTPS_ONLY,
    max_age=8 * 3600,
)
templates = Jinja2Templates(directory=BASE_DIR / "templates")

# Historial de la sesión en memoria por usuario (requiere 1 instancia / 1 worker).
HISTORIAL: dict[str, list[dict]] = {}

log.info("Destino de exportación de historiales: %s", storage.backend())


class CalculoIn(BaseModel):
    expresion: str = Field(min_length=1, max_length=200)


def usuario_actual(request: Request) -> str:
    usuario = request.session.get("usuario")
    if not usuario:
        raise HTTPException(status_code=401, detail="Sesión no iniciada")
    return usuario


def ahora() -> datetime:
    return datetime.now(TZ)


# ---------- UI ----------
@app.get("/")
def raiz(request: Request):
    destino = "/calculadora" if request.session.get("usuario") else "/login"
    return RedirectResponse(destino, status_code=303)


@app.get("/login")
def login_form(request: Request):
    return templates.TemplateResponse(request, "login.html", {"error": None})


@app.post("/login")
def login(request: Request, usuario: str = Form(...), clave: str = Form(...)):
    ok_user = secrets.compare_digest(usuario.encode(), APP_USER.encode())
    ok_pass = secrets.compare_digest(clave.encode(), APP_PASSWORD.encode())
    if not (ok_user and ok_pass):
        return templates.TemplateResponse(
            request, "login.html", {"error": "Usuario o clave incorrectos"}, status_code=401
        )
    request.session["usuario"] = usuario
    return RedirectResponse("/calculadora", status_code=303)


@app.get("/logout")
def logout(request: Request):
    request.session.clear()
    return RedirectResponse("/login", status_code=303)


@app.get("/calculadora")
def calculadora(request: Request):
    usuario = request.session.get("usuario")
    if not usuario:
        return RedirectResponse("/login", status_code=303)
    return templates.TemplateResponse(request, "calculadora.html", {"usuario": usuario})


# ---------- API ----------
@app.post("/api/calcular")
def calcular(payload: CalculoIn, usuario: str = Depends(usuario_actual)):
    try:
        resultado = evaluar(payload.expresion)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    registro = {
        "fecha": ahora().isoformat(timespec="seconds"),
        "expresion": payload.expresion,
        "resultado": resultado,
    }
    HISTORIAL.setdefault(usuario, []).append(registro)
    return registro


@app.get("/api/historial")
def ver_historial(usuario: str = Depends(usuario_actual)):
    return HISTORIAL.get(usuario, [])


@app.delete("/api/historial")
def limpiar_historial(usuario: str = Depends(usuario_actual)):
    HISTORIAL[usuario] = []
    return {"ok": True}


@app.post("/api/guardar")
def guardar(usuario: str = Depends(usuario_actual)):
    operaciones = HISTORIAL.get(usuario, [])
    if not operaciones:
        raise HTTPException(status_code=400, detail="No hay operaciones para guardar")

    momento = ahora()
    # Particionado estilo Hive (fecha=YYYY-MM-DD) para facilitar consumo posterior (BigQuery, etc.)
    ruta = (
        f"fecha={momento:%Y-%m-%d}/"
        f"historial_{usuario}_{momento:%Y%m%d_%H%M%S}_{secrets.token_hex(3)}.json"
    )
    contenido = {
        "usuario": usuario,
        "exportado_en": momento.isoformat(timespec="seconds"),
        "total_operaciones": len(operaciones),
        "operaciones": operaciones,
    }
    try:
        ubicacion = storage.guardar_json(ruta, contenido)
    except Exception:
        log.exception("Error al guardar historial de %s", usuario)
        raise HTTPException(status_code=502, detail="No se pudo guardar el historial")

    log.info("Historial guardado: %s (%d registros)", ubicacion, len(operaciones))
    return {"archivo": ubicacion, "registros": len(operaciones)}
