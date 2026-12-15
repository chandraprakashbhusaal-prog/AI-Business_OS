# AI and ML documentation

## Inference paths

1. `backend/app.py` loads the matched v2 vectorizer, labels, and NumPy MLP weights and classifies short requests.
2. `backend/local_ai_engine.py` sends generation prompts to the OpenAI-compatible local Qwen endpoint configured by `LOCAL_LLM_URL` and `LOCAL_LLM_MODEL`.
3. PostgreSQL persists conversations and generated drafts. Classification, generation, and storage are distinct operations; a successful classifier result does not mean Qwen generated a response.

## Current evaluation interpretation

`AI_ML_LAB/models/evaluation_v2.json` reports a perfect stratified holdout score on a deduplicated 2,000-example dataset. Templates and phrase patterns overlap across examples, and the confidence values are low. This is a development check, not a trustworthy estimate of generalization. Collect independently authored, consented, varied evaluation data and freeze it before training comparisons.

## Qwen reliability

`/healthz.ai_generation_transport` indicates whether the configured host/port accepts TCP. It does not verify model identity, available memory, valid chat completions, or response quality. Use a bounded inference check for those properties when the local model is available. Keep timeouts and error messages explicit.

## Privacy and learning

Do not silently train on conversation history. Chat may contain confidential business or personal information. A future feedback workflow should be opt-in, redact sensitive data, have deletion controls, and produce a versioned dataset reviewed by an administrator. Training must be a deliberate batch job with frozen evaluation data, not an online update from each chat.
