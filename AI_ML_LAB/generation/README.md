# Experimental LSTM generation package

This is an isolated learning experiment. The Flask application does not import
or use this package; live text generation uses the configured OpenAI-compatible
local Qwen service in `backend/local_ai_engine.py`.

The checked-in `data/generation_data.csv` contains only its header and there is
no trained checkpoint. Training intentionally stops until a suitable dataset is
prepared. Do not use this starter LSTM as the production content generator.

To experiment, add at least 30 non-sensitive prompt/response pairs with varied
examples to `data/generation_data.csv`, install the optional PyTorch
dependency from this directory's requirements file, and run
`python train_generator.py`. A small dataset is only enough to validate the
training code; it will not produce professional general-purpose writing.
