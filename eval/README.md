# eval

Eval harness. Phase 2.

- `data/questions.jsonl`: question, gold chunk ids, gold answer, split (dev/test)
- `eval.py`: hit@5, recall@10, mrr, faithfulness (llm judge)
- one results row per config, kept in `results.csv`

Only touch the test split for final numbers.
