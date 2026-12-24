"""fine-tune the base cross-encoder on ml/data/{train,val}.jsonl.

usage: uv run python -m ml.reranker.train [--epochs 3] [--batch-size 16] [--lr 2e-5] [--device cpu]
a plain PyTorch loop (not sentence-transformers' trainer): the data is a few thousand pairs, the loss is
binary cross-entropy on one logit, and a 40-line loop shows exactly what happens and is easy to keep within
the memory of a laptop. the model is a transformers sequence classifier with one output, which is also what
sentence_transformers.CrossEncoder loads at serving time.
validation = mean reciprocal rank of the positive among its own hard negatives, logged each epoch (epoch 0 is
the untrained base model). the best epoch is saved to ml/models/reranker-ft.
"""

import argparse
import json
import random
import sys
import time

import numpy as np
import torch
from transformers import AutoModelForSequenceClassification, AutoTokenizer, get_linear_schedule_with_warmup

from ml.reranker.data import to_pairs, val_mrr
from rag.config import ROOT, settings

DATA = ROOT / "ml" / "data"
REPORT = ROOT / "ml" / "reranker" / "train_report.json"


def read(path) -> list[dict]:
    return [json.loads(line) for line in open(path) if line.strip()]


def make_scorer(model, tok, device: str, max_length: int, batch_size: int = 16):
    @torch.no_grad()
    def score(query: str, passages: list[str]) -> list[float]:
        model.eval()
        out = []
        for i in range(0, len(passages), batch_size):
            enc = tok([query] * len(passages[i:i + batch_size]), passages[i:i + batch_size], truncation="only_second",
                      max_length=max_length, padding=True, return_tensors="pt").to(device)
            out.extend(model(**enc).logits[:, 0].tolist())
        return out

    return score


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--epochs", type=int, default=3)
    parser.add_argument("--batch-size", type=int, default=16)
    parser.add_argument("--lr", type=float, default=2e-5)
    parser.add_argument("--max-length", type=int, default=384, help="training length; serving uses RERANK_MAX_LENGTH")
    parser.add_argument("--seed", type=int, default=7)
    parser.add_argument("--device", default="cpu", help="cpu is the safe default on a mac; mps/cuda if you trust them")
    args = parser.parse_args()

    random.seed(args.seed)
    np.random.seed(args.seed)
    torch.manual_seed(args.seed)

    train_rows, val_rows = read(DATA / "train.jsonl"), read(DATA / "val.jsonl")
    pairs = to_pairs(train_rows)
    print(f"base {settings.reranker_model}; {len(train_rows)} train queries -> {len(pairs)} pairs; {len(val_rows)} val queries; {args.device}")

    tok = AutoTokenizer.from_pretrained(settings.reranker_model)
    model = AutoModelForSequenceClassification.from_pretrained(settings.reranker_model, num_labels=1).to(args.device)
    scorer = make_scorer(model, tok, args.device, args.max_length)

    opt = torch.optim.AdamW(model.parameters(), lr=args.lr, weight_decay=0.01)
    steps = args.epochs * -(-len(pairs) // args.batch_size)
    sched = get_linear_schedule_with_warmup(opt, int(0.1 * steps), steps)
    loss_fn = torch.nn.BCEWithLogitsLoss()

    started = time.perf_counter()
    history = [{"epoch": 0, "val_mrr": round(val_mrr(val_rows, scorer), 4)}]
    print(f"epoch 0 (base model): val mrr {history[0]['val_mrr']}", flush=True)
    best = history[0]["val_mrr"]
    best_epoch = 0  # epoch 0 = untrained; only save if training beats it
    for epoch in range(1, args.epochs + 1):
        model.train()
        order = list(range(len(pairs)))
        random.Random(args.seed + epoch).shuffle(order)
        total, n = 0.0, 0
        for i in range(0, len(order), args.batch_size):
            batch = [pairs[j] for j in order[i:i + args.batch_size]]
            enc = tok([b[0] for b in batch], [b[1] for b in batch], truncation="only_second", max_length=args.max_length,
                      padding=True, return_tensors="pt").to(args.device)
            labels = torch.tensor([b[2] for b in batch], device=args.device)
            loss = loss_fn(model(**enc).logits[:, 0], labels)
            loss.backward()
            torch.nn.utils.clip_grad_norm_(model.parameters(), 1.0)
            opt.step()
            sched.step()
            opt.zero_grad()
            total += loss.item() * len(batch)
            n += len(batch)
        mrr = round(val_mrr(val_rows, scorer), 4)
        history.append({"epoch": epoch, "train_loss": round(total / n, 4), "val_mrr": mrr})
        print(f"epoch {epoch}: train loss {total / n:.4f}, val mrr {mrr}, {time.perf_counter() - started:.0f}s", flush=True)
        if mrr > best:
            best, best_epoch = mrr, epoch
            out = settings.reranker_ft_path
            out.mkdir(parents=True, exist_ok=True)
            model.save_pretrained(out)
            tok.save_pretrained(out)

    report = {
        "base_model": settings.reranker_model, "device": args.device, "seed": args.seed,
        "config": {"epochs": args.epochs, "batch_size": args.batch_size, "lr": args.lr, "max_length": args.max_length,
                   "loss": "bce_with_logits", "optimizer": "adamw", "warmup": 0.1},
        "data": {"train_queries": len(train_rows), "train_pairs": len(pairs), "val_queries": len(val_rows)},
        "val_mrr_base": history[0]["val_mrr"], "val_mrr_best": best, "best_epoch": best_epoch,
        "history": history, "train_seconds": round(time.perf_counter() - started),
    }
    REPORT.write_text(json.dumps(report, indent=1) + "\n")
    print(f"best epoch {best_epoch}, val mrr {best}; wrote {REPORT.relative_to(ROOT)}"
          + ("" if best_epoch else "; training did not beat the base model, nothing saved"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
