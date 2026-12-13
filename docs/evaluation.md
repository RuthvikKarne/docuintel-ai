# Evaluation plan

No accuracy or performance benchmarks have been run or claimed. The current tests are correctness checks for deterministic behavior.

Create seeded synthetic invoices and held-out splits. Record dataset version, generation seed, package versions, and configuration. Measure classification macro F1 and confusion matrix; extraction exact/normalized match and missing-field detection; OCR CER/WER and latency; reconciliation precision/recall on known cases; later retrieval Recall@K/MRR/NDCG and citation correctness. Report raw counts, failures, latency percentiles, and cost only when measured.
