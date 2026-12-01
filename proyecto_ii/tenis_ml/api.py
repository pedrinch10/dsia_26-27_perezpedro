"""API (FastAPI) del Proyecto III: sirve el modelo sklearn y el dashboard web.

Reutiliza `predict.py` y `hf_client.py` sin modificarlos:
    request -> features -> modelo persistido -> probabilidad -> explicación (HF o mock)

Endpoints:
    GET  /            dashboard web (consume los endpoints de abajo)
    GET  /health      estado del servicio y del modelo
    GET  /metrics     métricas de entrenamiento + contadores de uso
    GET  /events      últimos eventos del servicio (log reciente en memoria)
    POST /predict     probabilidad de que gane el jugador_1
    POST /analyze     probabilidad + explicación (degradación controlada si falla HF)
"""

import logging
import math
import os
import time
from collections import deque
from enum import Enum
from pathlib import Path

import numpy as np
import pandas as pd
from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field, field_validator

from .config import DEFAULT_MODEL_PATH, DEFAULT_REPORT_PATH
from .hf_client import ExplanationClient, HFConfigError, HFRequestError, get_client
from .predict import ModelNotFoundError, load_model, predict_proba

logger = logging.getLogger(__name__)

STATIC_DIR = Path(__file__).resolve().parent / "static"


class Surface(str, Enum):
    hard = "Hard"
    clay = "Clay"
    grass = "Grass"
    carpet = "Carpet"


class MatchRequest(BaseModel):
    """Partido a evaluar. Mismos campos que usa el modelo entrenado."""

    player_1: str = Field(min_length=1, max_length=80)
    player_2: str = Field(min_length=1, max_length=80)
    rank_1: int = Field(ge=1, le=3000)
    rank_2: int = Field(ge=1, le=3000)
    points_1: int = Field(ge=0, le=20000)
    points_2: int = Field(ge=0, le=20000)
    age_1: float | None = Field(default=None, ge=14, le=60)
    age_2: float | None = Field(default=None, ge=14, le=60)
    height_1: float | None = Field(default=None, ge=140, le=240)
    height_2: float | None = Field(default=None, ge=140, le=240)
    surface: Surface
    round: str = Field(default="R32", min_length=1, max_length=10)
    best_of: int = Field(default=3)

    @field_validator("best_of")
    @classmethod
    def best_of_valid(cls, value: int) -> int:
        if value not in (3, 5):
            raise ValueError("best_of debe ser 3 o 5")
        return value


def _diff(a: float | None, b: float | None) -> float:
    """Diferencia; si falta un dato queda NaN y el modelo lo imputa (mediana)."""
    return float("nan") if a is None or b is None else float(a) - float(b)


def to_features(match: MatchRequest) -> pd.DataFrame:
    """Misma definición de features que `features.py` (jugador_1 - jugador_2)."""
    return pd.DataFrame(
        [
            {
                "rank_diff": match.rank_1 - match.rank_2,
                "log_rank_ratio": math.log(match.rank_1 / match.rank_2),
                "points_diff": match.points_1 - match.points_2,
                "age_diff": _diff(match.age_1, match.age_2),
                "height_diff": _diff(match.height_1, match.height_2),
                "best_of": match.best_of,
                "surface": match.surface.value,
                "round": match.round,
            }
        ]
    )


class Telemetry:
    """Contadores y log reciente en memoria (monitorización básica)."""

    def __init__(self) -> None:
        self.started_at = time.time()
        self.counters = {
            "predict_ok": 0,
            "analyze_ok": 0,
            "explanation_failed": 0,
            "errors": 0,
        }
        self.latency_ms_total = 0.0
        self.latency_count = 0
        self.events: deque = deque(maxlen=30)

    def record(self, level: str, message: str) -> None:
        self.events.appendleft(
            {"time": time.strftime("%H:%M:%S"), "level": level, "message": message}
        )

    def observe_latency(self, started: float) -> None:
        self.latency_ms_total += (time.perf_counter() - started) * 1000
        self.latency_count += 1

    def snapshot(self) -> dict:
        avg = self.latency_ms_total / self.latency_count if self.latency_count else None
        return {
            **self.counters,
            "avg_latency_ms": None if avg is None else round(avg, 2),
            "uptime_seconds": round(time.time() - self.started_at, 1),
        }


def create_app(
    model_path: Path | None = None,
    report_path: Path | None = None,
    client: ExplanationClient | None = None,
) -> FastAPI:
    """Fábrica de la app (permite inyectar modelo y cliente en los tests)."""
    model_path = Path(model_path or os.getenv("MODEL_PATH") or DEFAULT_MODEL_PATH)
    report_path = Path(report_path or os.getenv("REPORT_PATH") or DEFAULT_REPORT_PATH)
    app = FastAPI(title="Predicción de partidos ATP", version="0.2.0")
    telemetry = Telemetry()
    app.state.telemetry = telemetry
    app.state.model = None
    app.state.client = client
    app.state.model_error = None

    try:
        app.state.model = load_model(model_path)
        telemetry.record("INFO", f"Modelo cargado: {model_path.name}")
    except ModelNotFoundError as error:
        app.state.model_error = str(error)
        telemetry.record("ERROR", str(error))
        logger.error("%s", error)

    if app.state.client is None:
        mode = os.getenv("EXPLAIN_CLIENT", "mock")
        try:
            app.state.client = get_client(mode)
        except (HFConfigError, ValueError) as error:
            logger.warning("Cliente '%s' no disponible (%s). Se usa mock.", mode, error)
            telemetry.record("WARNING", f"Cliente '{mode}' no disponible: usando mock")
            app.state.client = get_client("mock")

    def require_model():
        if app.state.model is None:
            raise HTTPException(status_code=503, detail=app.state.model_error or "Modelo no cargado")
        return app.state.model

    def run_model(match: MatchRequest) -> tuple[pd.DataFrame, float]:
        model = require_model()
        features = to_features(match)
        probability = float(predict_proba(model, features).iloc[0])
        return features, probability

    @app.get("/", include_in_schema=False)
    def dashboard() -> FileResponse:
        return FileResponse(STATIC_DIR / "dashboard.html")

    @app.get("/health")
    def health() -> dict:
        loaded = app.state.model is not None
        return {
            "status": "ok" if loaded else "degraded",
            "model_loaded": loaded,
            "detail": None if loaded else app.state.model_error,
            "explanation_client": type(app.state.client).__name__,
        }

    @app.get("/metrics")
    def metrics() -> dict:
        import json

        training = None
        if report_path.exists():
            training = json.loads(report_path.read_text(encoding="utf-8"))
        return {"training": training, "usage": telemetry.snapshot()}

    @app.get("/events")
    def events() -> list:
        return list(telemetry.events)

    @app.post("/predict")
    def predict(match: MatchRequest) -> dict:
        started = time.perf_counter()
        try:
            _, probability = run_model(match)
        except HTTPException:
            telemetry.counters["errors"] += 1
            raise
        telemetry.counters["predict_ok"] += 1
        telemetry.observe_latency(started)
        telemetry.record("INFO", f"predict {match.player_1} vs {match.player_2}")
        return {
            "player_1": match.player_1,
            "player_2": match.player_2,
            "prob_player_1_wins": round(probability, 4),
            "prob_player_2_wins": round(1 - probability, 4),
        }

    @app.post("/analyze")
    def analyze(match: MatchRequest) -> dict:
        started = time.perf_counter()
        try:
            features, probability = run_model(match)
        except HTTPException:
            telemetry.counters["errors"] += 1
            raise
        context = {**features.iloc[0].to_dict(), "player_1": match.player_1,
                   "player_2": match.player_2, "prob_player_1_wins": probability}
        explanation, warning = None, None
        try:
            explanation = app.state.client.explain(context)
        except HFRequestError as error:
            # Degradación controlada: se devuelve la predicción sklearn aunque falle el borde HF.
            warning = "No se pudo generar la explicación; la predicción es válida."
            telemetry.counters["explanation_failed"] += 1
            telemetry.record("WARNING", f"explicación fallida: {error}")
            logger.warning("Sin explicación: %s", error)
        telemetry.counters["analyze_ok"] += 1
        telemetry.observe_latency(started)
        telemetry.record("INFO", f"analyze {match.player_1} vs {match.player_2}")
        return {
            "player_1": match.player_1,
            "player_2": match.player_2,
            "prob_player_1_wins": round(probability, 4),
            "prob_player_2_wins": round(1 - probability, 4),
            "explanation": explanation,
            "warning": warning,
        }

    return app


app = create_app() if os.getenv("TENIS_ML_AUTOLOAD", "1") == "1" else None
