# Model training guide

The maintained classifier workflow is `AI_ML_LAB/train_intent_model.py`.

1. Back up the four matched files in `AI_ML_LAB/models/`.
2. Review and deduplicate `AI_ML_LAB/datasets/raw/model_v2.csv`.
3. Add independently authored examples to a separately versioned validation set; do not tune against the final test set.
4. Run `.venv/bin/python AI_ML_LAB/train_intent_model.py` from the repository root (or use the backend environment if it has the same sklearn/joblib dependencies).
5. Review per-class precision/recall/F1, confusion matrix, confidence calibration, inference time, and model dimensions.
6. Promote the vectorizer, labels, and NumPy weights together as one matched artifact set. Keep rollback copies.

The dataset is templated and the reported perfect score is not a production claim. Do not add chat logs to training data automatically. The separate LSTM generation experiment is not used by the web app and does not have a checked-in production checkpoint.
