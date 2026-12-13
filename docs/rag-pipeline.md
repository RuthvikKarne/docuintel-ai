# RAG pipeline (planned)

RAG is not implemented in the current MVP. Planned design: page-aware chunks retain document/page/organization metadata; PostgreSQL full-text and pgvector retrieval run with permission filters applied before results leave the database; reciprocal-rank fusion combines lexical and vector rankings; optional cross-encoder reranking is retained only if a fixed retrieval set shows value. Generation must cite source pages, validate citations, and abstain when evidence is insufficient. Exact financial totals and counts use SQL queries, never LLM arithmetic.
