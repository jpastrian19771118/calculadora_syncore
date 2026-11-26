# Calculadora Syncore

Calculadora web con autenticación, historial de operaciones por usuario y exportación del historial a JSON.

| Ítem | Detalle |
|---|---|
| Stack | Python · FastAPI · Uvicorn · Jinja2 |
| Runtime productivo | Google Cloud Run |
| Persistencia de historiales | Google Cloud Storage (JSON particionado por fecha) |
| Secretos | Google Secret Manager |

---

## 1. Arquitectura

```
Usuario ──HTTPS──► Cloud Run (calculadora-syncore, 1 instancia)
                      │  SA: calculadora-run
                      ├── Secret Manager: APP_PASSWORD, SECRET_KEY
                      └── Cloud Storage: gs://<bucket>/historial/fecha=YYYY-MM-DD/historial_<usuario>_<ts>_<id>.json
```

| Componente | Propósito |
|---|---|
| `app/main.py` | Rutas UI (login, calculadora) y API (`/api/calcular`, `/api/historial`, `/api/guardar`). |
| `app/calculator.py` | Evaluador aritmético seguro basado en AST (sin `eval`). |
| `app/storage.py` | Persistencia del historial exportado: GCS si `GCS_BUCKET` está definido, disco local si no. |
| `Dockerfile` | Imagen `python:3.14-slim`, usuario no root, escucha en `$PORT` (Cloud Run). |
| `.gcloudignore` | Excluye archivos locales del build en Cloud Build. |

**Decisiones de diseño**
- **Escritura inmutable en GCS**: `if_generation_match=0` impide sobrescribir objetos; nombre único con timestamp + sufijo aleatorio.
- **Particionado `fecha=YYYY-MM-DD/`** (estilo Hive) para consumo posterior desde BigQuery u otros motores.
- **Mínimo privilegio**: la cuenta de servicio solo tiene `roles/storage.objectCreator` sobre el bucket y `secretAccessor` sobre los 2 secretos.
- **Fail-fast**: en Cloud Run la app no arranca si faltan `APP_PASSWORD`, `SECRET_KEY` o `GCS_BUCKET`.
- **`--max-instances 1`**: el historial de sesión vive en memoria; con más instancias cada una tendría su propio historial.

---

## 2. Variables de entorno

| Variable | Obligatoria en Cloud Run | Default local | Descripción |
|---|---|---|---|
| `APP_USER` | No | `syncore` | Usuario de login. |
| `APP_PASSWORD` | **Sí** (Secret Manager) | `Calc-Syncore-2026` | Clave de login. |
| `SECRET_KEY` | **Sí** (Secret Manager) | aleatoria por arranque | Firma de la cookie de sesión. |
| `GCS_BUCKET` | **Sí** | vacío → disco local | Bucket destino de los historiales. |
| `GCS_PREFIX` | No | `historial` | Prefijo dentro del bucket. |
| `SESSION_HTTPS_ONLY` | No | `true` en Cloud Run | Cookie con flag `Secure`. |
| `APP_TZ` | No | `America/Santiago` | Zona horaria de fechas. |
| `PORT` | Inyectada por Cloud Run | `8080` | Puerto de escucha. |

---

## 3. Desarrollo local

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
uvicorn app.main:app --reload            # http://localhost:8000 · guarda en .\historial\
```

Probar contra GCS desde local (requiere `roles/storage.objectCreator` en el bucket para tu usuario):

```powershell
gcloud auth application-default login
$env:GCS_BUCKET = "<bucket>"
uvicorn app.main:app --reload
```

---

## 4. Despliegue en Cloud Run (PowerShell)

### 4.1 Variables
```powershell
$PROJECT_ID = "<project-id>"
$REGION     = "southamerica-west1"           # Santiago
$SERVICE    = "calculadora-syncore"
$BUCKET     = "$PROJECT_ID-calculadora-historial"
$SA_NAME    = "calculadora-run"
$SA_EMAIL   = "$SA_NAME@$PROJECT_ID.iam.gserviceaccount.com"

gcloud config set project $PROJECT_ID
```

### 4.2 APIs
```powershell
gcloud services enable run.googleapis.com cloudbuild.googleapis.com artifactregistry.googleapis.com secretmanager.googleapis.com storage.googleapis.com
```

### 4.3 Bucket de historiales
```powershell
gcloud storage buckets create "gs://$BUCKET" --location=$REGION --uniform-bucket-level-access --public-access-prevention
```

### 4.4 Cuenta de servicio del servicio + permiso al bucket
```powershell
gcloud iam service-accounts create $SA_NAME --display-name="Calculadora Syncore - Cloud Run"
gcloud storage buckets add-iam-policy-binding "gs://$BUCKET" --member="serviceAccount:$SA_EMAIL" --role="roles/storage.objectCreator"
```

### 4.5 Secretos
Se escriben vía archivo temporal sin salto de línea (el pipe de PowerShell agrega `CRLF` y corrompería la clave).
```powershell
# Clave de login: reemplazar por una clave robusta
$f = New-TemporaryFile; [IO.File]::WriteAllText($f, "<CLAVE-ROBUSTA>")
gcloud secrets create calculadora-app-password --replication-policy=automatic --data-file="$f"; Remove-Item $f

# SECRET_KEY aleatoria criptográficamente segura
$b = New-Object byte[] 48; [Security.Cryptography.RandomNumberGenerator]::Create().GetBytes($b)
$f = New-TemporaryFile; [IO.File]::WriteAllText($f, [Convert]::ToBase64String($b))
gcloud secrets create calculadora-secret-key --replication-policy=automatic --data-file="$f"; Remove-Item $f

foreach ($s in "calculadora-app-password", "calculadora-secret-key") {
  gcloud secrets add-iam-policy-binding $s --member="serviceAccount:$SA_EMAIL" --role="roles/secretmanager.secretAccessor"
}
```

### 4.6 Permiso de build (deploy desde código fuente)
`--source .` construye la imagen en Cloud Build con la cuenta de servicio de Compute por defecto.
```powershell
$PROJECT_NUMBER = gcloud projects describe $PROJECT_ID --format="value(projectNumber)"
gcloud projects add-iam-policy-binding $PROJECT_ID --member="serviceAccount:$PROJECT_NUMBER-compute@developer.gserviceaccount.com" --role="roles/run.builder"
```

### 4.7 Deploy
```powershell
gcloud run deploy $SERVICE `
  --source . `
  --region $REGION `
  --service-account $SA_EMAIL `
  --allow-unauthenticated `
  --min-instances 0 --max-instances 1 `
  --memory 512Mi --cpu 1 `
  --set-env-vars "GCS_BUCKET=$BUCKET,GCS_PREFIX=historial,APP_USER=syncore" `
  --set-secrets "APP_PASSWORD=calculadora-app-password:latest,SECRET_KEY=calculadora-secret-key:latest"
```
> Si la organización bloquea `allUsers` (política `iam.allowedPolicyMemberDomains`), reemplazar `--allow-unauthenticated` por `--no-invoker-iam-check`. La app tiene su propio login.

### 4.8 Validación
```powershell
gcloud run services describe $SERVICE --region $REGION --format="value(status.url)"   # abrir URL, login, calcular, Guardar
gcloud storage ls -r "gs://$BUCKET/historial/"                                         # debe listar el JSON exportado
gcloud run services logs read $SERVICE --region $REGION --limit 50                     # "Historial guardado: gs://..."
```

---

## 5. Actualizaciones
Tras cambios en el código: `git push` y repetir **4.7** (genera una nueva revisión; el tráfico pasa a ella al quedar saludable).

## 6. Limitaciones conocidas
- Historial de sesión en memoria: se pierde al reiniciar/escalar a cero la instancia; lo persistido es lo exportado con **Guardar**.
- Usuario único definido por variables de entorno; para multiusuario, migrar a Identity Platform / IAP.
