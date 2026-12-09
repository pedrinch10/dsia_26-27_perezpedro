# Proyecto II — Predicción de partidos ATP (sklearn + Hugging Face)

Base del Trabajo Final (Proyecto III). Pipeline reproducible que:

```text
CSV ATP → validación → features → modelo sklearn → probabilidad → explicación (Hugging Face)
```

## Dominio y datos

- **Dominio:** tenis profesional masculino (ATP).
- **Motivación:** el dataset es real, público y tiene señal predictiva clara (ranking, puntos,
  superficie). Permite un problema de clasificación con una línea base fácil de entender.
- **Datos:** 11.442 partidos de las temporadas 2019, 2021, 2022 y 2023, en formato de
  Jeff Sackmann (`data/tenis_matches_2019_2023.csv`).
- **Origen:** mirror `github.com/farhadGithub/tennis-atp-data` de los datos de Jeff Sackmann
  (el repositorio original dejó de estar disponible). Descarga: 5 de octubre de 2026.
- **Licencia:** CC BY-NC-SA 4.0 (atribución, uso no comercial, compartir igual). Uso académico.

## Problema y modelo

- **Objetivo:** estimar la probabilidad de que gane el `jugador_1` en un partido.
- **Sin fuga de información:** el CSV trae ganador y perdedor en columnas fijas. `features.py`
  asigna cada jugador a `jugador_1` o `jugador_2` al azar (semilla fija) para que el modelo no
  vea siempre al ganador en el mismo lado.
- **Features:** diferencia de ranking, log del cociente de rankings, diferencia de puntos ATP,
  de edad y de altura, formato (`best_of`), superficie y ronda.
- **Modelo:** regresión logística de scikit-learn con preprocesado (imputación de la mediana,
  escalado y one-hot) dentro de un único `Pipeline`, guardado con `joblib`.
- **Evaluación:** split temporal. Entrena con las temporadas anteriores a 2023 y evalúa en 2023.
- **Línea base:** "gana el mejor clasificado" acierta el 63,2 % de los partidos de 2023
  (tras validar). Es la referencia con la que se compara el modelo.

## Resultados

Generados por `python -m tenis_ml.cli train` y guardados en `reports/metrics.json`
(ejecución del 11 de noviembre de 2026 con scikit-learn 1.9.1, entorno `uv`; pueden variar
ligeramente con otras versiones):

| Métrica (test: temporada 2023, 2.904 partidos) | Valor |
| --- | --- |
| Accuracy del modelo | 0,637 |
| F1 del modelo | 0,641 |
| Accuracy de la línea base (gana el mejor ranking) | 0,632 |

Entrenamiento con 8.358 partidos (2019, 2021 y 2022).

**Lectura honesta:** el modelo mejora la línea base en solo 0,5 puntos, con un único split.
No es una mejora demostrable: casi toda la señal está ya en el ranking. El valor de esta
entrega es el pipeline reproducible (validación, features sin fuga, split temporal, modelo
persistido e inferencia integrada); mejorar el modelo queda para el Proyecto III.

**Artefactos:** se versiona el informe `reports/metrics.json`. El modelo
`models/tenis_model.joblib` se regenera con `train` (un `.joblib` depende de la versión de
scikit-learn con la que se guardó, así que conviene reentrenar en cada entorno).

## Reglas de validación

Partido válido si tiene superficie reconocida (`Hard`, `Clay`, `Grass`, `Carpet`), marcador,
`best_of` de 3 o 5, nombres de ambos jugadores, y ranking y puntos ATP de los dos.
Edad y altura pueden faltar (se imputan). Con el CSV real: 11.262 válidos y 180 descartados.

## Hugging Face

- **Tarea:** `chat_completion` (Inference API).
- **Modelo:** `meta-llama/Llama-3.1-8B-Instruct` por defecto, configurable con `HF_MODEL`. Se eligió porque
  `Qwen/Qwen2.5-7B-Instruct` y `mistralai/Mistral-7B-Instruct-v0.3` ya no figuraban entre los
  modelos servidos por Inference Providers el 11 de noviembre de 2026.
- **Estado:** el modo `mock` está probado (tests y CI). En la prueba real del 11 de noviembre
  de 2026 la petición llegó al servicio, el token se autenticó y el modelo fue aceptado, pero
  la cuenta gratuita no tiene créditos de Inference Providers y respondió `402 Payment Required`.
  Por tanto **no se ha obtenido una explicación real**. El cliente lo trata como `HFRequestError`
  y el pipeline exporta igualmente las predicciones de sklearn (degradación controlada).
- **Uso en el flujo:** explica en dos frases la probabilidad que da sklearn. No sustituye
  al modelo ni aporta datos nuevos.
- **Cliente:** `ExplanationClient` (Protocol) con `MockExplanationClient` y
  `HFExplanationClient`. **En tests y CI corre siempre el mock.**
- Detalle en [`AI_USAGE.md`](AI_USAGE.md).

## Estructura

```text
proyecto_ii/
  tenis_ml/   config, loader, validator, features, train, predict, hf_client, pipeline, cli
  tests/      un fichero por módulo + tests de pipeline/CLI
  data/       CSV de partidos
  models/     modelo entrenado (tenis_model.joblib)
  reports/    métricas (metrics.json)
  .env.example  requirements.txt  AI_USAGE.md
```

## Cómo usarlo

Desde `proyecto_ii/`, con las dependencias instaladas (`uv sync` en la raíz del repositorio;
anteponer `uv run` a cada comando):

```bash
# 1. Entrenar y guardar modelo + métricas
python -m tenis_ml.cli train

# 2. Predecir sobre la temporada 2023 y explicar 5 partidos (mock)
python -m tenis_ml.cli predict --season 2023 --explain 5 --client mock --output reports/predicciones.csv

# 3. Igual con Hugging Face real (requiere HF_TOKEN en .env)
python -m tenis_ml.cli predict --season 2023 --explain 5 --client hf --output reports/predicciones.csv
```

Configuración: copia `.env.example` a `.env` y rellena `HF_TOKEN`. `.env` está en `.gitignore`.

## Robustez: errores, logs y configuración

- **Errores propios por capa:** `DataLoadError` (datos), `TrainingError` (split vacío),
  `ModelNotFoundError` (falta entrenar), `HFConfigError` (falta `HF_TOKEN`) y
  `HFRequestError` (fallo de la Inference API).
- **CLI:** ante un error esperable escribe una línea `ERROR` en el log y termina con
  código de salida 1, sin traceback.
- **Degradación controlada:** si Hugging Face falla al explicar un partido, se registra un
  `WARNING`, la explicación queda vacía y las predicciones de sklearn se exportan igualmente.
- **Logs:** cada paso informa de filas cargadas, válidas y descartadas, métricas y ficheros
  generados. El nivel se cambia con la variable `LOG_LEVEL` (por defecto `INFO`).
- **Configuración:** rutas, semilla y temporada de test en `tenis_ml/config.py`; secretos
  solo por variables de entorno.

## Tests

Desde `proyecto_ii/` (no desde la raíz del repositorio):

```bash
uv run --project .. pytest -q --cov=tenis_ml --cov-report=term-missing --cov-fail-under=60
uv run --project .. pytest -q -m "not integration"   # solo unitarios
```

Resultado de la última ejecución local (1 dic 2026, Windows, Python 3.12.14): 61 tests en verde
(46 del Proyecto II + 15 de la API) y 97,4 % de cobertura.
Los tests de integración usan el CSV real. El CI (`.github/workflows/ci_proyecto_ii.yml`,
en la raíz del repositorio) ejecuta todo con cobertura mínima del 60 %.

Evidencia de CI: ejecución en verde de «CI - Proyecto II» y «CI - Proyecto I» en el pull request #9 de `proyecto-3`: https://github.com/pedrinch10/dsia_26-27_perezpedro/pull/9/checks

## Plan del Proyecto II para el III (estado)

- Hecho en el Proyecto III: API FastAPI con predicción y explicación (`/predict`, `/analyze`) reutilizando
  `predict.py` y `hf_client.py` sin tocarlos; dashboard web que consume la API; contenedor (`Dockerfile`);
  monitorización básica (logs, contadores de uso y eventos en memoria).
- No hecho: mejores modelos, más temporadas de datos y métricas de deriva de datos.

## Proyecto III: API y dashboard web

Se amplía este mismo repositorio con una API y un dashboard que consume esa API. `predict.py`
y `hf_client.py` se reutilizan sin cambios.

```text
Ingesta → validación → features → modelo sklearn → API (FastAPI) → dashboard web → contenedor
```

### Cómo arrancarlo

Desde `proyecto_ii/`, primero se entrena el modelo y después se arranca la API:

```bash
uv run --project .. python -m tenis_ml.cli train          # genera models/tenis_model.joblib
uv run --project .. uvicorn tenis_ml.api:app --port 8000  # API + dashboard
# Dashboard: http://localhost:8000/      Documentación de la API: http://localhost:8000/docs
```

Variables: `EXPLAIN_CLIENT=mock|hf` (por defecto `mock`; `hf` necesita `HF_TOKEN`),
`MODEL_PATH` y `REPORT_PATH` (opcionales). Si falta `HF_TOKEN` con `hf`, la API arranca con el mock
y lo deja en el log.

### Endpoints

| Método | Ruta | Qué hace |
| --- | --- | --- |
| GET | `/` | Dashboard web (llama a los endpoints de abajo desde el navegador) |
| GET | `/health` | Estado del servicio y si el modelo está cargado (`ok` o `degraded`) |
| GET | `/metrics` | Métricas de entrenamiento y contadores de uso (peticiones, errores, latencia media) |
| GET | `/events` | Últimos eventos del servicio (log reciente en memoria) |
| POST | `/predict` | Probabilidad de que gane el jugador 1 |
| POST | `/analyze` | Probabilidad + explicación; si la explicación falla devuelve la predicción con un aviso |

Ejemplo:

```bash
curl -X POST localhost:8000/analyze -H 'content-type: application/json' -d '{
  "player_1":"A","player_2":"B","rank_1":5,"rank_2":40,"points_1":5000,"points_2":1200,
  "surface":"Clay","round":"QF","best_of":3}'
```

Edad y altura son opcionales (el modelo las imputa con la mediana, igual que en el entrenamiento).
Los datos inválidos (ranking 0, superficie desconocida, `best_of` distinto de 3 o 5) devuelven 422.
Sin modelo entrenado, `/health` marca `degraded` y `/predict` y `/analyze` responden 503.

### Dashboard

Formulario de partido, resultado con probabilidad y explicación, estado del servicio, uso, métricas
del modelo y eventos recientes. Se actualiza cada 10 s contra la API real, no son capturas.

### Contenedor y despliegue

```bash
docker build -t tenis-ml .
docker run -p 8000:8000 tenis-ml
```

La imagen entrena el modelo al construirse (así el `.joblib` coincide con la versión de scikit-learn)
y arranca uvicorn en el puerto de la variable `PORT` (8000 si no existe), como piden plataformas como Render.

Despliegue: https://dsia-proyecto3.onrender.com/ (Render, plan gratuito, Docker, `EXPLAIN_CLIENT=mock`). Se duerme por inactividad y la primera carga puede tardar unos 50 s. Comprobado el 1 dic 2026: `/health` responde ok con el modelo cargado y el dashboard carga.

### Limitaciones (honestas)

- El modelo sigue siendo el del Proyecto II: 63,7 % frente a 63,2 % del ranking. No mejora de forma
  demostrable la línea base.
- La explicación real de Hugging Face sigue sin obtenerse (402 sin créditos); la API usa el mock.
- La monitorización es básica: contadores y eventos en memoria, que se pierden al reiniciar.

### Uso de IA

`tenis_ml/api.py`, `tenis_ml/static/dashboard.html`, `tests/test_api.py`, `Dockerfile`, `.dockerignore` y esta
sección del README los generó un asistente de IA; Claude ayudó con el `Dockerfile` (`$PORT`), las dependencias
que faltaban en `pyproject.toml`, los retoques de este README y la revisión. Detalle en [`AI_USAGE.md`](AI_USAGE.md).
