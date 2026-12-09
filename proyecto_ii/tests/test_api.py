"""Tests de la API: usan un modelo entrenado con datos sintéticos y el cliente mock."""

import pytest
from fastapi.testclient import TestClient

from tenis_ml.api import create_app, to_features, MatchRequest
from tenis_ml.features import build_features
from tenis_ml.hf_client import HFRequestError, MockExplanationClient
from tenis_ml.loader import CsvMatchRepository
from tenis_ml.pipeline import prepare_features, run_train

from .conftest import make_raw_matches

VALID = {
    "player_1": "Jugador A",
    "player_2": "Jugador B",
    "rank_1": 5,
    "rank_2": 40,
    "points_1": 5000,
    "points_2": 1200,
    "surface": "Clay",
    "round": "QF",
    "best_of": 3,
}


@pytest.fixture
def trained_paths(tmp_path, raw_matches_csv):
    model_path = tmp_path / "model.joblib"
    report_path = tmp_path / "metrics.json"
    run_train(raw_matches_csv, model_path, report_path)
    return model_path, report_path


@pytest.fixture
def client(trained_paths):
    model_path, report_path = trained_paths
    app = create_app(model_path, report_path, MockExplanationClient())
    return TestClient(app)


class FailingClient:
    def explain(self, context: dict) -> str:
        raise HFRequestError("402 Payment Required")


def test_health_ok(client):
    body = client.get("/health").json()
    assert body["status"] == "ok"
    assert body["model_loaded"] is True


def test_health_degraded_without_model(tmp_path):
    app = create_app(tmp_path / "no_existe.joblib", tmp_path / "m.json", MockExplanationClient())
    c = TestClient(app)
    body = c.get("/health").json()
    assert body["status"] == "degraded"
    assert body["model_loaded"] is False
    assert c.post("/predict", json=VALID).status_code == 503


def test_predict_returns_probabilities_that_sum_to_one(client):
    body = client.post("/predict", json=VALID).json()
    assert 0 <= body["prob_player_1_wins"] <= 1
    assert body["prob_player_1_wins"] + body["prob_player_2_wins"] == pytest.approx(1, abs=1e-3)


def test_better_ranked_player_is_favourite(client):
    favourite = client.post("/predict", json=VALID).json()["prob_player_1_wins"]
    swapped = {**VALID, "rank_1": 40, "rank_2": 5, "points_1": 1200, "points_2": 5000}
    underdog = client.post("/predict", json=swapped).json()["prob_player_1_wins"]
    assert favourite > 0.5 > underdog


def test_optional_fields_are_imputed(client):
    body = {**VALID, "age_1": 25.0, "height_1": 188}  # falta age_2/height_2
    assert client.post("/predict", json=body).status_code == 200


def test_analyze_includes_explanation(client):
    body = client.post("/analyze", json=VALID).json()
    assert body["explanation"].startswith("[mock]")
    assert body["warning"] is None


def test_analyze_degrades_when_explanation_fails(trained_paths):
    model_path, report_path = trained_paths
    c = TestClient(create_app(model_path, report_path, FailingClient()))
    response = c.post("/analyze", json=VALID)
    assert response.status_code == 200
    body = response.json()
    assert body["explanation"] is None
    assert "explicación" in body["warning"]
    assert c.get("/metrics").json()["usage"]["explanation_failed"] == 1


@pytest.mark.parametrize(
    "change",
    [
        {"rank_1": 0},
        {"surface": "Moqueta"},
        {"best_of": 4},
        {"points_1": -1},
        {"player_1": ""},
    ],
)
def test_invalid_input_is_rejected(client, change):
    assert client.post("/predict", json={**VALID, **change}).status_code == 422


def test_metrics_and_events_reflect_usage(client):
    client.post("/predict", json=VALID)
    client.post("/analyze", json=VALID)
    metrics = client.get("/metrics").json()
    assert metrics["usage"]["predict_ok"] == 1
    assert metrics["usage"]["analyze_ok"] == 1
    assert metrics["training"]["test_season"] == 2023
    assert any("analyze" in e["message"] for e in client.get("/events").json())


def test_dashboard_is_served(client):
    response = client.get("/")
    assert response.status_code == 200
    assert "Predicción de partidos ATP" in response.text


def test_api_features_match_training_features(raw_matches_csv):
    """El contrato de features de la API es el mismo que el del entrenamiento."""
    features = prepare_features(raw_matches_csv).iloc[0]
    match = MatchRequest(
        player_1="a", player_2="b", rank_1=10, rank_2=20, points_1=900, points_2=500,
        age_1=25, age_2=30, height_1=185, height_2=180, surface="Hard", round="R32", best_of=3,
    )
    api_features = to_features(match).iloc[0]
    assert set(api_features.index) <= set(features.index)
    assert api_features["rank_diff"] == -10
    assert api_features["age_diff"] == -5
