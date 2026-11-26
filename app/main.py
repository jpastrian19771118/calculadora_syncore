import json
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

from .calculator import evaluar

BASE_DIR = Path(__file__).resolve().parent
HIST_DIR = Path(os.getenv("HISTORY_DIR", BASE_DIR.parent / "historial"))
APP_USER = os.getenv("APP_USER", "syncore")
APP_PASSWORD = os.getenv("APP_PASSWORD", "Calc-Syncore-2026")
SECRET_KEY = os.getenv("SECRET_KEY", secrets.token_urlsafe(32))
TZ = ZoneInfo(os.getenv("APP_TZ", "America/Santiago"))

app = FastAPI(title="Calculadora Syncore")
app.add_middleware(SessionMiddleware, secret_key=SECRET_KEY, same_site="lax", max_age=8 * 3600)
templates = Jinja2Templates(directory=BASE_DIR / "templates")

# Historial en memoria por usuario (válido con 1 worker de Uvicorn)
HISTORIAL: dict[str, list[dict]] = {}


class CalculoIn(BaseModel):
    expresion: str = Field(min_length=1, max_length=200)


def usuario_actual(request: Request) -> str:
    usuario = request.session.get("usuario")
    if not usuario:
        raise HTTPException(status_code=401, detail="Sesión no iniciada")
    return usuario


def ahora() -> str:
    return datetime.now(TZ).isoformat(timespec="seconds")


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
    registro = {"fecha": ahora(), "expresion": payload.expresion, "resultado": resultado}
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
    HIST_DIR.mkdir(parents=True, exist_ok=True)
    marca = datetime.now(TZ).strftime("%Y%m%d_%H%M%S")
    archivo = HIST_DIR / f"historial_{usuario}_{marca}.json"
    contenido = {
        "usuario": usuario,
        "exportado_en": ahora(),
        "total_operaciones": len(operaciones),
        "operaciones": operaciones,
    }
    archivo.write_text(json.dumps(contenido, ensure_ascii=False, indent=2), encoding="utf-8")
    return {"archivo": f"historial/{archivo.name}", "registros": len(operaciones)}
