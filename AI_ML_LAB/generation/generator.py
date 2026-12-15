"""Load and use the locally trained business-content LSTM."""
import re
from pathlib import Path

import torch
from torch import nn

BASE = Path(__file__).resolve().parent
CHECKPOINT = BASE / "models" / "business_generator.pt"
PAD, UNK, BOS, SEP, EOS = "<PAD>", "<UNK>", "<BOS>", "<SEP>", "<EOS>"
TOKEN_RE = re.compile(r"<[^>]+>|[A-Za-z0-9_+#.-]+|[^\w\s]", re.UNICODE)

def tokenize(text):
    return TOKEN_RE.findall(str(text).lower())

class LocalLSTM(nn.Module):
    def __init__(self, vocab_size, embedding=192, hidden=256, layers=2, dropout=0.15):
        super().__init__()
        self.embedding = nn.Embedding(vocab_size, embedding, padding_idx=0)
        self.lstm = nn.LSTM(embedding, hidden, num_layers=layers, batch_first=True,
                            dropout=dropout if layers > 1 else 0)
        self.dropout = nn.Dropout(dropout)
        self.output = nn.Linear(hidden, vocab_size)
    def forward(self, x, state=None):
        out, state = self.lstm(self.embedding(x), state)
        return self.output(self.dropout(out)), state

class BusinessGenerator:
    def __init__(self, checkpoint_path=CHECKPOINT):
        if not Path(checkpoint_path).exists():
            raise FileNotFoundError(
                f"Generator model missing: {checkpoint_path}. Run train_generator.py first."
            )
        self.device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
        ckpt = torch.load(checkpoint_path, map_location=self.device, weights_only=False)
        self.vocab = ckpt["vocab"]
        self.stoi = {t: i for i, t in enumerate(self.vocab)}
        cfg = ckpt["config"]
        self.model = LocalLSTM(len(self.vocab), **cfg).to(self.device)
        self.model.load_state_dict(ckpt["model_state"])
        self.model.eval()
        self.metadata = {
            "training_examples": ckpt.get("training_examples"),
            "validation_loss": ckpt.get("best_val_loss"),
        }

    @torch.no_grad()
    def generate(self, instruction, max_new_tokens=120, temperature=0.85, top_k=8):
        instruction = str(instruction).strip()
        if not instruction:
            raise ValueError("Instruction cannot be empty.")
        seed = [BOS] + tokenize("instruction: " + instruction) + [SEP]
        ids = [self.stoi.get(t, self.stoi[UNK]) for t in seed]
        x = torch.tensor([ids], dtype=torch.long, device=self.device)
        logits, state = self.model(x)
        next_logits = logits[0, -1, :]

        generated = []
        for _ in range(max_new_tokens):
            scores = next_logits / max(temperature, 0.1)
            scores[self.stoi[PAD]] = -float("inf")
            scores[self.stoi[BOS]] = -float("inf")
            scores[self.stoi[SEP]] = -float("inf")
            k = min(top_k, scores.numel())
            values, indices = torch.topk(scores, k)
            probs = torch.softmax(values, dim=-1)
            chosen = indices[torch.multinomial(probs, 1)].item()
            token = self.vocab[chosen]
            if token == EOS:
                break
            generated.append(token)
            x = torch.tensor([[chosen]], dtype=torch.long, device=self.device)
            logits, state = self.model(x, state)
            next_logits = logits[0, -1, :]

        text = ""
        for token in generated:
            if token in {PAD, UNK, BOS, SEP, EOS}:
                continue
            if token in {".", ",", "!", "?", ":", ";", "%", ")", "]"}:
                text = text.rstrip() + token + " "
            elif token in {"(", "["}:
                text += token
            else:
                text += token + " "
        return text.strip()

_generator = None

def generate_business_content(instruction, intent="CREATE_CONTENT", platform="Facebook",
                              business_name="", extra_details=""):
    """Generate a draft. No publishing or external service calls."""
    global _generator
    if _generator is None:
        _generator = BusinessGenerator()
    task = "job vacancy" if str(intent).upper() == "CREATE_JOB" else "social media content"
    prompt = (
        f"Intent: {str(intent).upper()}. Create a {task} draft for {platform}. "
        f"Business name: {business_name or 'not supplied'}. "
        f"User request: {instruction}. "
        f"Additional factual details: {extra_details or 'none supplied'}. "
        "Do not invent prices, dates, addresses, qualifications, or contact details. "
        "Write a polished, useful draft."
    )
    output = _generator.generate(prompt)
    if not output:
        raise RuntimeError("The local model returned an empty response.")
    return {
        "content_type": "generated_draft",
        "platform": platform,
        "title": "AI-generated draft",
        "caption": output,
        "body": output,
        "status": "draft",
        "requires_user_review": True,
        "action_executed": False,
        "model": "local_lstm",
        "training_examples": _generator.metadata["training_examples"],
    }
