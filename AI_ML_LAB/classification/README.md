# AI Business OS — Machine Learning Plan and Training Toolkit

This directory contains the project's intent classifier, local generation assets,
and a reusable, reproducible training/evaluation toolkit for the remaining AI tasks.

The platform must not claim a capability before it has data, a model, and an
evaluation. The sections below identify what is trained, what is generative/local,
and what still requires a labeled dataset.

## 1. Task map

| # | Task | Current implementation | Training required |
|---|------|------------------------|-------------------|
| 1 | Intent classification | Trained NumPy + TF-IDF model (`models/intent_model_v2.npz`, `tfidf_vectorizer_v2.joblib`) | Already trained; evaluate on independent data |
| 2 | Business assistant | Local Qwen via `backend/local_ai_engine.py` | No classifier; evaluate answer quality/rubric |
| 3 | Social content generation | Local Qwen (or local LSTM generator asset) | Human/LLM rubric; no classifier accuracy claim |
| 4 | Caption generation | Local Qwen with platform-specific prompts | Human review; quality rubric |
| 5 | Content improvement | Local Qwen rewrite | Human review; factuality/edit rubric |
| 6 | Content category classification | Not deployed | Train `content_category` with labeled posts |
| 7 | Hashtag suggestions | Prompted by Qwen; optional rule fallback | Train/evaluate a suggestion model or use a licensed hashtag corpus |
| 8 | Business analytics interpretation | Structured summary + local Qwen where available | Evaluate interpretation quality on tenant reports |
| 9 | Customer message classification | Intent/rule routing; no dedicated classifier | Train `comment_classification` or a message-intent dataset |
| 10 | Comment classification | Rule-based reply generation; no trained classifier | Train `comment_classification` with labels |
| 11 | Suggested customer replies | Local Qwen, always requires review | Evaluation rubric; human approval required |
| 12 | Job description generation | Local Qwen | Human/HR rubric; no accuracy claim |
| 13 | CV screening | Transparent keyword matching (`screen_cv_text`) | Optional ML ranking; legal/fairness review required |
| 14 | Candidate-job matching | Not deployed | Train `candidate_matching` with paired labels; evaluate precision/recall@k |
| 15 | Email drafting | Local Qwen with placeholder cleanup | Human review; factuality/completeness rubric |
| 16 | Security event classification | Rule-based inspection of event text | Train `security_event_classification` with labeled events |
| 17 | Suspicious activity detection | Rule-based inspection + security events | Needs labeled incident data; tune thresholds carefully |
| 18 | Business recommendations | Not deployed as a model | Need interaction/outcome data; evaluate offline and online |

Only train a task when a properly licensed, representative dataset is available.
Do not create a model artifact from synthetic placeholders and present it as
production accuracy.

## 2. Classification toolkit

`classification/ml_toolkit.py` and `classification/train_classifier.py` implement:

- CSV loading and required-column validation.
- Missing-value removal and exact duplicate removal (including text/label pairs).
- Stratified 70/15/15 train/validation/test splits with a fixed seed.
- Class-minimum validation and imbalance reporting.
- TF-IDF (word/unigram-bigram, or separate text columns for pairs) + balanced
  logistic regression.
- Validation and test metrics: accuracy, per-class precision/recall/F1, support,
  confusion matrix, and a majority-class baseline.
- Model + metadata versioning: timestamped filename, dataset SHA-256, split sizes,
  class counts, environment versions, and metrics.
- No test-set usage during fitting; no random shuffling before deduplication.

Run:

```bash
cd AI_ML_LAB
python -m classification.train_classifier \
  --task content_category \
  --data datasets/raw/content_categories.csv \
  --model-dir models
```

The command exits with status 2 and creates no model if the data is missing,
malformed, has too few examples per class, or has only one class.

### Dataset contracts

- `content_category`: columns `text,category`; categories such as
  `product,service,promotion,event,hiring,general`.
- `comment_classification`: columns `text,sentiment_or_topic`; use a small,
  explicit label set (for example `complaint,praise,question,suggestion`).
- `security_event_classification`: columns `text,event_category`; labels such as
  `failed_login,access_denied,injection,xss,malware,permission_change,normal`.
- `candidate_matching`: columns `candidate_text,job_text,label` where `label`
  is `1` for a defensible strong match and `0` otherwise. Define the matching
  rubric before labeling; do not use the model as the sole hiring decision.

Use properly licensed datasets and document source, license, collection date,
and any anonymization. Do not upload confidential company data to external
services. For internal data, obtain consent/approval and apply privacy controls.

## 3. Evaluation rules

- Report precision, recall, F1, support, and confusion matrices for every
  classification task. Include the majority baseline so improvement is visible.
- Check class imbalance before choosing metrics; macro-F1 and per-class recall
  matter more than accuracy for rare classes.
- Remove duplicates before splitting. For text near-duplicates, use a
  similarity-aware split or group by source/document/author to prevent leakage.
- Keep test data untouched until final evaluation. Use validation for model
  selection and thresholds.
- For generation, use a written rubric (factual correctness, task completion,
  tone, safety, hallucination/placeholder rate) and human review. Report sample
  size and disagreements; do not report a single fabricated accuracy number.
- For recommendations, evaluate offline with precision/recall@k, NDCG, and
  coverage, then monitor online outcomes where lawful.
- For CV screening and candidate matching, audit adverse impact and document
  that a human makes the hiring decision.

## 4. Existing intent model

`models/intent_model_v2.npz` and `models/tfidf_vectorizer_v2.joblib` are trained
on `datasets/raw/model_v2.csv` (2,000 rows, 10 classes). The stored
`evaluation_v2.json` reports 100% test accuracy with a low mean confidence
(0.214). That result describes the curated, near-template evaluation set; it is
not evidence of 100% performance on real, paraphrased business language.
The backend deliberately uses a margin threshold and an explicit `UNKNOWN`
label for low-confidence or out-of-vocabulary input. Retrain with real
paraphrases and report a fresh held-out evaluation before treating the model
as production-grade.

## 5. Hardware and retraining

The trained models are small scikit-learn/NumPy artifacts and train on CPU.
For the project hardware (Intel Core Ultra 5, ~15 GB RAM, integrated graphics,
no dedicated GPU), use the bundled TF-IDF/logistic-regression models, cap
`max_iter`, and avoid loading large language checkpoints for batch training.
The local Qwen server is optional and separate; generation never depends on a
paid API.

Retrain by replacing the input CSV with a validated dataset, running the command
above, reviewing the metadata and test report, and deploying the timestamped
model bundle only after comparison against the current model. Keep the previous
bundle until the new model passes review. Document any dataset update, label
change, metric, and rollback plan in `DEVELOPMENT_PROGRESS.md` and
`KNOWN_ISSUES.md`.