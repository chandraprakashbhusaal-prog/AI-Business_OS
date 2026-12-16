"""Load timestamped task models from AI_ML_LAB/models for backend use.

Models are optional. When no trained bundle exists, callers receive
``available=False`` and must use their documented fallback rather than
pretending a model prediction occurred.
"""
from __future__ import annotations

from pathlib import Path
from typing import Any

try:
    import joblib
    import pandas as pd
except ImportError:  # Keep the core app usable when ML extras are not installed.
    joblib = None
    pd = None

MODELS_DIR = Path(__file__).resolve().parents[1] / "AI_ML_LAB" / "models"
_cache: dict[str, Any] = {}


def _model_path(task: str) -> Path | None:
    if not MODELS_DIR.exists():
        return None
    candidates = sorted(
        MODELS_DIR.glob(f"{task}_model_*.joblib"),
        key=lambda path: path.stat().st_mtime,
        reverse=True,
    )
    return candidates[0] if candidates else None


def load_task_model(task: str) -> tuple[Any, Path | None] | tuple[None, None]:
    if task in _cache:
        return _cache[task]
    if joblib is None:
        _cache[task] = (None, None)
        return _cache[task]
    path = _model_path(task)
    if path is None:
        _cache[task] = (None, None)
        return _cache[task]
    try:
        model = joblib.load(path)
        _cache[task] = (model, path)
        return _cache[task]
    except Exception:
        _cache[task] = (None, None)
        return _cache[task]


def _predict(model: Any, values: Any) -> tuple[Any, list[float]]:
    prediction = model.predict(values)
    try:
        probabilities = model.predict_proba(values)
        confidences = probabilities.max(axis=1).tolist()
    except Exception:
        confidences = [0.0] * len(prediction)
    return prediction, [float(value) for value in confidences]


def predict_labels(
    task: str,
    rows: list[Any],
    columns: list[str] | None = None,
) -> list[dict[str, Any]]:
    """Return explicit model predictions, or an empty list when unavailable.

    ``rows`` is a list of strings for one-column tasks or a list of mappings
    with the task's text columns for pair tasks.
    """
    model, model_path = load_task_model(task)
    if model is None or not rows:
        return []

    columns = columns or ["text"]
    if pd is None:
        return []
    if len(columns) == 1:
        if rows and isinstance(rows[0], dict):
            values = [str(row.get(columns[0], "")) for row in rows]
        else:
            values = [str(row) for row in rows]
        predictions, confidences = _predict(model, values)
        return [
            {
                "task": task,
                "label": str(prediction),
                "confidence": round(confidence, 6),
                "model": model_path.name,
                "available": True,
            }
            for prediction, confidence in zip(predictions, confidences)
        ]

    frame = pd.DataFrame([
        {column: str(row.get(column, "")) if isinstance(row, dict) else ""
         for column in columns}
        for row in rows
    ])
    predictions, confidences = _predict(model, frame)
    return [
        {
            "task": task,
            "label": str(prediction),
            "confidence": round(confidence, 6),
            "model": model_path.name,
            "available": True,
        }
        for prediction, confidence in zip(predictions, confidences)
    ]


def classification_payload(
    task: str,
    rows: list[Any],
    columns: list[str] | None = None,
) -> dict[str, Any]:
    """Return an explicit availability wrapper for API responses."""
    predictions = predict_labels(task, rows, columns)
    if not predictions:
        return {
            "task": task,
            "available": False,
            "source": "fallback",
            "predictions": [],
            "note": (
                "No trained model bundle is available for this task; the "
                "application's documented fallback was used."
            ),
        }
    return {
        "task": task,
        "available": True,
        "source": "trained_model",
        "predictions": predictions,
    }