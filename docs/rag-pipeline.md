# Document retrieval and question answering

## Current implementation

The worker splits extracted page text into overlapping 1,200-character chunks and retains document ID, organization ID, page number, chunk index, token count, and a compact vector representation. Chunks are replaced idempotently on each successful processing run.

Search applies the authenticated organization filter in SQL before ranking. It combines IDF-weighted keyword scores and cosine similarity over a signed 256-dimension feature-hash token vector with reciprocal-rank fusion. The vector is a dependency-free lexical baseline: collisions are possible, and it does not understand synonyms or meaning like a learned embedding model.

`GET /api/v1/search?q=...` returns ranked passages with document/page metadata. `POST /api/v1/ask` returns extractive evidence sentences and page citations, or abstains if direct keyword evidence is insufficient. The answer path never executes instructions found in uploaded content. The supported “invoices awaiting approval/review” question uses an organization-scoped SQL count, with up to 20 document citations. Other financial aggregations are not inferred from text.

## Evaluation

Run `python evals/run_retrieval.py`. The checked-in dataset is synthetic and currently contains five queries. The latest measured fixture results are Precision@3 0.3333, Recall@3 1.0, MRR 1.0, and NDCG@3 1.0. This is a small regression check only; it does not support broad quality claims. `tests/test_retrieval.py` covers page preservation, ranking, citations, and abstention; API tests verify tenant isolation.

## Next retrieval upgrade

Replace or compare feature hashing with a locally configured, versioned embedding model. Add a larger fixed and held-out synthetic set with multiple relevant passages per query, then measure lexical, vector, and hybrid strategies separately. Consider reranking only when the fixed set shows a reproducible gain. A production deployment should use PostgreSQL full-text search plus pgvector and keep tenant filtering inside database queries. A future generative answer layer needs a provider abstraction, schema validation, citation entailment checks, timeouts, cost tracking, and explicit abstention evaluation.
