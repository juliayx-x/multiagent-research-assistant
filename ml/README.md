# ml

PyTorch reranker fine-tuning. Phase 6.

- build (query, positive, hard negatives) triples, never from the test split
- fine-tune a small cross-encoder starting from RERANKER_MODEL
- compare against base reranker on the eval test split
