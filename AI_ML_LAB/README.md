# AI/ML Lab

This directory contains the intent-classification data, learning notebooks, and
the compact NumPy/Tf-IDF model used by the Flask application.

## Production intent model

The backend loads these files as a matched versioned set:

- `models/intent_model_v2.npz`
- `models/tfidf_vectorizer_v2.joblib`
- `models/labels_v2.json`

Retrain and evaluate from the repository root:

```bash
.venv/bin/python AI_ML_LAB/train_intent_model.py
```

The command performs exact deduplication, a stratified holdout split, and
per-class evaluation before writing the model, label map, vectorizer, and
`models/evaluation_v2.json`. The checked-in data is template-heavy. Holdout
scores on it do not establish real-world accuracy; add varied, independently
written validation examples before using scores as a production quality claim.

## Notebooks

The notebooks are educational exercises. The packaged processed arrays were
created for an earlier model and do not match the current v2 vectorizer. Use
`train_intent_model.py` as the source of truth for production model training.
The forward-propagation and loss notebooks use small self-contained examples.

## Requirements

Install the root requirements for the maintained classifier workflow. The
optional `generation/` LSTM experiment is not used by the web application and
has no checked-in trained checkpoint.
