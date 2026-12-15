"""
Train a small local conditional LSTM language model.

Dataset CSV columns:
    prompt,response

No external API and no pretrained model. This model learns only from the
prompt/response examples in data/generation_data.csv.
"""
import csv
import json
import random
import re
from collections import Counter
from pathlib import Path

import torch
from torch import nn
from torch.utils.data import Dataset, DataLoader

BASE = Path(__file__).resolve().parent
DATA_FILE = BASE / "data" / "generation_data.csv"
MODEL_DIR = BASE / "models"
MODEL_DIR.mkdir(exist_ok=True)

PAD, UNK, BOS, SEP, EOS = "<PAD>", "<UNK>", "<BOS>", "<SEP>", "<EOS>"
SPECIAL = [PAD, UNK, BOS, SEP, EOS]
TOKEN_RE = re.compile(r"<[^>]+>|[A-Za-z0-9_+#.-]+|[^\w\s]", re.UNICODE)

def tokenize(text):
    return TOKEN_RE.findall(str(text).lower())

def read_pairs():
    if not DATA_FILE.exists():
        raise FileNotFoundError(f"Create dataset first: {DATA_FILE}")
    pairs = []
    with DATA_FILE.open(encoding="utf-8", newline="") as f:
        reader = csv.DictReader(f)
        if not {"prompt", "response"}.issubset(reader.fieldnames or []):
            raise ValueError("CSV must contain prompt,response columns.")
        for row in reader:
            prompt = str(row.get("prompt", "")).strip()
            response = str(row.get("response", "")).strip()
            if prompt and response:
                pairs.append((prompt, response))
    if len(pairs) < 30:
        raise ValueError(
            f"Only {len(pairs)} usable pairs found. Add at least 30 to test; "
            "500+ varied, high-quality pairs are recommended for better output."
        )
    return pairs

class PairDataset(Dataset):
    def __init__(self, pairs, stoi, max_len=180):
        self.rows = []
        self.stoi = stoi
        self.max_len = max_len
        for prompt, response in pairs:
            tokens = [BOS] + tokenize("instruction: " + prompt) + [SEP] + tokenize(response) + [EOS]
            ids = [stoi.get(t, stoi[UNK]) for t in tokens][:max_len]
            if len(ids) >= 5:
                self.rows.append(torch.tensor(ids, dtype=torch.long))
    def __len__(self):
        return len(self.rows)
    def __getitem__(self, i):
        return self.rows[i]

def collate(batch):
    max_len = max(len(x) for x in batch)
    x = torch.full((len(batch), max_len), 0, dtype=torch.long)
    for i, seq in enumerate(batch):
        x[i, :len(seq)] = seq
    return x

class LocalLSTM(nn.Module):
    def __init__(self, vocab_size, embedding=192, hidden=256, layers=2, dropout=0.15):
        super().__init__()
        self.embedding = nn.Embedding(vocab_size, embedding, padding_idx=0)
        self.lstm = nn.LSTM(
            embedding, hidden, num_layers=layers, batch_first=True,
            dropout=dropout if layers > 1 else 0
        )
        self.dropout = nn.Dropout(dropout)
        self.output = nn.Linear(hidden, vocab_size)
    def forward(self, x, state=None):
        emb = self.embedding(x)
        out, state = self.lstm(emb, state)
        return self.output(self.dropout(out)), state

def main():
    random.seed(42)
    torch.manual_seed(42)
    device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
    pairs = read_pairs()

    counts = Counter()
    for p, r in pairs:
        counts.update(tokenize("instruction: " + p))
        counts.update(tokenize(r))
    # Ignore extremely rare tokens; they map to <UNK>.
    vocab = SPECIAL + sorted(t for t, c in counts.items() if c >= 1 and t not in SPECIAL)
    stoi = {t: i for i, t in enumerate(vocab)}
    itos = vocab

    random.shuffle(pairs)
    split = max(1, int(len(pairs) * 0.9))
    train_pairs, val_pairs = pairs[:split], pairs[split:]
    train_ds = PairDataset(train_pairs, stoi)
    val_ds = PairDataset(val_pairs or train_pairs[:2], stoi)
    train_loader = DataLoader(train_ds, batch_size=16, shuffle=True, collate_fn=collate)
    val_loader = DataLoader(val_ds, batch_size=16, shuffle=False, collate_fn=collate)

    model = LocalLSTM(len(vocab)).to(device)
    optimizer = torch.optim.AdamW(model.parameters(), lr=0.001)
    criterion = nn.CrossEntropyLoss(ignore_index=stoi[PAD])

    best_val = float("inf")
    epochs = 35
    for epoch in range(1, epochs + 1):
        model.train()
        total = 0.0
        for batch in train_loader:
            batch = batch.to(device)
            inputs, targets = batch[:, :-1], batch[:, 1:]
            optimizer.zero_grad()
            logits, _ = model(inputs)
            loss = criterion(logits.reshape(-1, len(vocab)), targets.reshape(-1))
            loss.backward()
            nn.utils.clip_grad_norm_(model.parameters(), 1.0)
            optimizer.step()
            total += loss.item()

        model.eval()
        val_total = 0.0
        with torch.no_grad():
            for batch in val_loader:
                batch = batch.to(device)
                logits, _ = model(batch[:, :-1])
                loss = criterion(logits.reshape(-1, len(vocab)), batch[:, 1:].reshape(-1))
                val_total += loss.item()

        train_loss = total / max(1, len(train_loader))
        val_loss = val_total / max(1, len(val_loader))
        print(f"Epoch {epoch:02d}/{epochs} | train loss {train_loss:.4f} | val loss {val_loss:.4f}")

        if val_loss < best_val:
            best_val = val_loss
            torch.save({
                "model_state": model.state_dict(),
                "vocab": vocab,
                "config": {"embedding": 192, "hidden": 256, "layers": 2, "dropout": 0.15},
                "best_val_loss": best_val,
                "training_examples": len(pairs),
            }, MODEL_DIR / "business_generator.pt")

    print(f"\nSaved: {MODEL_DIR / 'business_generator.pt'}")
    print(f"Examples: {len(pairs)} | Vocabulary: {len(vocab)} | Device: {device}")
    print("This is a small model; output quality depends heavily on dataset size and quality.")

if __name__ == "__main__":
    main()
