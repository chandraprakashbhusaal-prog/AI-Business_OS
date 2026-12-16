"""Reusable training and evaluation utilities for AI Business OS ML tasks.

The toolkit enforces the workflow required for a defensible classification
model: labeled data, duplicate removal, stratified train/validation/test
splits, a majority-class baseline, precision/recall/F1, and a confusion
matrix. It never trains on test data and never invents labels.

Usage examples:
    python -m classification.train_classifier --task content_category \
        --data datasets/raw/content_categories.csv --model-dir models

The data file must contain the task's text column and a label column. See
README.md for the exact columns for every task.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import platform
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import joblib
import pandas as pd
from sklearn.compose import ColumnTransformer
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import (
    accuracy_score,
    classification_report,
    confusion_matrix,
    f1_score,
)
from sklearn.model_selection import train_test_split
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import FunctionTransformer

TASKS: dict[str, dict[str, Any]] = {
    "content_category": {
        "description": "Classify a post or article into a content category.",
        "text_columns": ["text"],
        "label_column": "category",
    },
    "comment_classification": {
        "description": "Classify a customer comment or review.",
        "text_columns": ["text"],
        "label_column": "sentiment_or_topic",
    },
    "security_event_classification": {
        "description": "Classify a security event description into a category.",
        "text_columns": ["text"],
        "label_column": "event_category",
    },
    "candidate_matching": {
        "description": "Classify a candidate-job pair as a strong/weak match.",
        "text_columns": ["candidate_text", "job_text"],
        "label_column": "label",
    },
}

MIN_CLASS_COUNT = 3
IMBALANCE_WARN_RATIO = 3.0


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _clean_text(value: Any) -> str:
    if value is None:
        return ""
    text = str(value).replace("\r\n", "\n").replace("\r", "\n")
    return " ".join(text.split())


def load_labeled_data(path: Path, text_columns: list[str], label_column: str) -> pd.DataFrame:
    if not path.exists():
        raise FileNotFoundError(f"Dataset not found: {path}")
    frame = pd.read_csv(path)
    missing = [column for column in text_columns + [label_column] if column not in frame.columns]
    if missing:
        raise ValueError(
            f"Dataset is missing required column(s): {', '.join(missing)}. "
            f"Found: {', '.join(map(str, frame.columns))}"
        )
    frame = frame.copy()
    for column in text_columns:
        frame[column] = frame[column].map(_clean_text)
    frame[label_column] = frame[label_column].map(
        lambda value: str(value).strip().lower() if value is not None else ""
    )
    frame = frame[(frame[label_column] != "")]
    for column in text_columns:
        frame = frame[frame[column] != ""]
    frame = frame.drop_duplicates(subset=text_columns + [label_column])
    if frame.empty:
        raise ValueError("No usable labeled rows remain after cleaning and deduplication.")
    return frame


def split_data(frame: pd.DataFrame, text_columns: list[str], label_column: str,
               seed: int = 42) -> dict[str, pd.DataFrame]:
    labels = frame[label_column]
    counts = labels.value_counts()
    if len(counts) < 2:
        raise ValueError("At least two classes are required.")
    if counts.min() < MIN_CLASS_COUNT:
        raise ValueError(
            f"Every class needs at least {MIN_CLASS_COUNT} examples; "
            f"smallest class has {int(counts.min())}."
        )

    train_frame, remainder = train_test_split(
        frame, test_size=0.30, stratify=labels, random_state=seed
    )
    val_frame, test_frame = train_test_split(
        remainder, test_size=0.50, stratify=remainder[label_column], random_state=seed
    )
    return {"train": train_frame, "validation": val_frame, "test": test_frame}


def _build_pipeline(text_columns: list[str], *, min_df: int = 2, max_df: float = 0.95) -> Pipeline:
    if len(text_columns) == 1:
        vectorizer = TfidfVectorizer(
            lowercase=True,
            ngram_range=(1, 2),
            min_df=min_df,
            max_df=max_df,
            sublinear_tf=True,
        )
        features = vectorizer
    else:
        features = ColumnTransformer(
            [
                (
                    column,
                    TfidfVectorizer(
                        lowercase=True,
                        ngram_range=(1, 2),
                        min_df=min_df,
                        max_df=max_df,
                        sublinear_tf=True,
                    ),
                    column,
                )
                for column in text_columns
            ],
            remainder="drop",
        )
    return Pipeline([
        ("features", features),
        ("classifier", LogisticRegression(
            max_iter=2000,
            class_weight="balanced",
            solver="lbfgs",
            random_state=42,
        )),
    ])


def _baseline(y_train: pd.Series, y_test: pd.Series) -> dict[str, float]:
    majority = y_train.value_counts().idxmax()
    predictions = [majority] * len(y_test)
    return {
        "majority_class": str(majority),
        "accuracy": round(float(accuracy_score(y_test, predictions)), 6),
        "macro_f1": round(float(f1_score(y_test, predictions, average="macro", zero_division=0)), 6),
    }


def _pipeline_input(frame: pd.DataFrame, text_columns: list[str]):
    return frame[text_columns[0]] if len(text_columns) == 1 else frame[text_columns]


def train_and_evaluate(
    task: str,
    data_path: Path,
    model_dir: Path,
    *,
    seed: int = 42,
) -> dict[str, Any]:
    if task not in TASKS:
        raise ValueError(f"Unknown task '{task}'. Choose from: {', '.join(TASKS)}")
    spec = TASKS[task]
    frame = load_labeled_data(data_path, spec["text_columns"], spec["label_column"])
    splits = split_data(frame, spec["text_columns"], spec["label_column"], seed=seed)
    min_df = 2 if len(splits["train"]) >= 100 else 1
    max_df = 0.95 if len(splits["train"]) >= 100 else 1.0
    pipeline = _build_pipeline(spec["text_columns"], min_df=min_df, max_df=max_df)
    try:
        pipeline.fit(_pipeline_input(splits["train"], spec["text_columns"]), splits["train"][spec["label_column"]])
    except ValueError as exc:
        message = str(exc)
        if "min_df" not in message and "max_df" not in message:
            raise
        # Small or highly sparse datasets can make min_df/max_df incompatible.
        pipeline = _build_pipeline(
            spec["text_columns"], min_df=1, max_df=1.0
        )
        pipeline.fit(_pipeline_input(splits["train"], spec["text_columns"]), splits["train"][spec["label_column"]])
    metrics: dict[str, Any] = {"task": task, "model_version": None}
    for split_name in ("validation", "test"):
        split = splits[split_name]
        predictions = pipeline.predict(_pipeline_input(split, spec["text_columns"]))
        metrics[split_name] = {
            "examples": int(len(split)),
            "accuracy": round(float(accuracy_score(split[spec["label_column"]], predictions)), 6),
            "classification_report": classification_report(
                split[spec["label_column"]], predictions,
                output_dict=True, zero_division=0,
            ),
            "confusion_matrix": confusion_matrix(
                split[spec["label_column"]], predictions,
                labels=sorted(frame[spec["label_column"]].unique()),
            ).tolist(),
        }
    metrics["baseline"] = _baseline(
        splits["train"][spec["label_column"]],
        splits["test"][spec["label_column"]],
    )
    metrics["dataset"] = {
        "path": str(data_path),
        "sha256": _sha256(data_path),
        "rows_before_split": int(len(frame)),
        "train": int(len(splits["train"])),
        "validation": int(len(splits["validation"])),
        "test": int(len(splits["test"])),
        "classes": sorted(frame[spec["label_column"]].unique().tolist()),
        "class_counts": {str(key): int(value) for key, value in frame[spec["label_column"]].value_counts().items()},
    }
    metrics["environment"] = {
        "python": platform.python_version(),
        "sklearn": __import__("sklearn").__version__,
        "pandas": pd.__version__,
    }
    metrics["trained_at"] = datetime.now(timezone.utc).isoformat()

    model_dir.mkdir(parents=True, exist_ok=True)
    version = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    model_path = model_dir / f"{task}_model_{version}.joblib"
    metadata_path = model_dir / f"{task}_model_{version}.json"
    joblib.dump(pipeline, model_path)
    metrics["model_path"] = str(model_path)
    metrics["metadata_path"] = str(metadata_path)
    metadata_path.write_text(json.dumps(metrics, indent=2, default=str), encoding="utf-8")

    print(f"Task: {task}")
    print(f"Saved model: {model_path}")
    print(f"Train/validation/test: {metrics['dataset']['train']}/"
          f"{metrics['dataset']['validation']}/{metrics['dataset']['test']}")
    print(f"Test accuracy: {metrics['test']['accuracy']:.4f}")
    print(f"Majority baseline test accuracy: {metrics['baseline']['accuracy']:.4f}")
    print("\nValidation report:")
    print(json.dumps(metrics["validation"]["classification_report"], indent=2, default=str))
    print("\nTest confusion matrix (rows=true, cols=predicted):")
    print(metrics["test"]["confusion_matrix"])
    return metrics


def main() -> int:
    parser = argparse.ArgumentParser(description="Train and evaluate an AI Business OS classification model.")
    parser.add_argument("--task", required=True, choices=sorted(TASKS))
    parser.add_argument("--data", required=True, type=Path, help="Labeled CSV path")
    parser.add_argument("--model-dir", type=Path, default=Path(__file__).resolve().parent.parent / "models")
    parser.add_argument("--seed", type=int, default=42)
    args = parser.parse_args()

    try:
        train_and_evaluate(args.task, args.data, args.model_dir, seed=args.seed)
    except (FileNotFoundError, ValueError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        print(
            "Dataset contract: see AI_ML_LAB/classification/README.md. "
            "No model was created.",
            file=sys.stderr,
        )
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())