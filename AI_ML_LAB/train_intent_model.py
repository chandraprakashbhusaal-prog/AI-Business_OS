"""Train and evaluate the lightweight NumPy intent classifier.

Uses a deduplicated, stratified holdout evaluation and exports the fitted
scikit-learn MLP weights in the NumPy format consumed by backend/app.py.
"""
from __future__ import annotations

import csv
import json
from pathlib import Path

import joblib
import numpy as np
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.metrics import accuracy_score, classification_report, confusion_matrix
from sklearn.model_selection import train_test_split
from sklearn.neural_network import MLPClassifier

ROOT = Path(__file__).resolve().parent
DATA = ROOT / "datasets" / "raw" / "model_v2.csv"
MODELS = ROOT / "models"
SEED = 42


def load_examples():
    rows = {}
    with DATA.open(encoding="utf-8", newline="") as stream:
        for row in csv.DictReader(stream):
            text = " ".join(row.get("text", "").split())
            label = row.get("intent", "").strip().upper()
            if text and label:
                rows[(text.casefold(), label)] = (text, label)
    examples = list(rows.values())
    texts = np.array([item[0] for item in examples])
    labels = np.array([item[1] for item in examples])
    return texts, labels


def main():
    texts, labels = load_examples()
    if len(set(labels)) < 2:
        raise SystemExit("Training data must contain at least two intent labels.")

    train_texts, test_texts, train_y, test_y = train_test_split(
        texts, labels, test_size=0.2, random_state=SEED, stratify=labels
    )
    vectorizer = TfidfVectorizer(
        lowercase=True, strip_accents="unicode", ngram_range=(1, 2),
        min_df=1, max_features=5000, sublinear_tf=True,
    )
    train_x = vectorizer.fit_transform(train_texts).toarray().astype(np.float32)
    test_x = vectorizer.transform(test_texts).toarray().astype(np.float32)
    model = MLPClassifier(
        hidden_layer_sizes=(128,), activation="relu", solver="adam",
        alpha=0.001, batch_size=64, learning_rate_init=0.001,
        max_iter=350, early_stopping=True, validation_fraction=0.12,
        n_iter_no_change=25, random_state=SEED,
    )
    model.fit(train_x, train_y)
    pred = model.predict(test_x)
    probabilities = model.predict_proba(test_x)
    labels_order = [str(value) for value in model.classes_]

    metrics = {
        "dataset": str(DATA.relative_to(ROOT)),
        "examples_after_deduplication": int(len(texts)),
        "train_examples": int(len(train_y)),
        "test_examples": int(len(test_y)),
        "random_seed": SEED,
        "vectorizer_features": int(train_x.shape[1]),
        "hidden_units": 128,
        "iterations": int(model.n_iter_),
        "accuracy": float(accuracy_score(test_y, pred)),
        "mean_confidence": float(probabilities.max(axis=1).mean()),
        "labels": labels_order,
        "classification_report": classification_report(
            test_y, pred, labels=labels_order, output_dict=True, zero_division=0
        ),
        "confusion_matrix": confusion_matrix(test_y, pred, labels=labels_order).tolist(),
    }

    MODELS.mkdir(exist_ok=True)
    # sklearn weights already have the dimensions expected by NumPy inference.
    np.savez_compressed(
        MODELS / "intent_model_v2.npz",
        W1=model.coefs_[0].astype(np.float32),
        b1=model.intercepts_[0].reshape(1, -1).astype(np.float32),
        W2=model.coefs_[1].astype(np.float32),
        b2=model.intercepts_[1].reshape(1, -1).astype(np.float32),
    )
    joblib.dump(vectorizer, MODELS / "tfidf_vectorizer_v2.joblib", compress=3)
    label_to_index = {label: index for index, label in enumerate(labels_order)}
    (MODELS / "labels_v2.json").write_text(
        json.dumps(label_to_index, indent=2) + "\n", encoding="utf-8"
    )
    (MODELS / "evaluation_v2.json").write_text(
        json.dumps(metrics, indent=2) + "\n", encoding="utf-8"
    )
    print(json.dumps({
        "examples": metrics["examples_after_deduplication"],
        "train": metrics["train_examples"],
        "test": metrics["test_examples"],
        "features": metrics["vectorizer_features"],
        "accuracy": round(metrics["accuracy"], 4),
        "mean_confidence": round(metrics["mean_confidence"], 4),
        "iterations": metrics["iterations"],
        "per_class": {
            label: {
                "precision": round(metrics["classification_report"][label]["precision"], 3),
                "recall": round(metrics["classification_report"][label]["recall"], 3),
                "f1": round(metrics["classification_report"][label]["f1-score"], 3),
                "support": metrics["classification_report"][label]["support"],
            }
            for label in labels_order
        },
    }, indent=2))


if __name__ == "__main__":
    main()
