# Evaluation status and plan

The current extraction scorecard covers 14 hand-authored synthetic cases (`synthetic-invoice-extraction-v2`, seed `20261214`). It checks classification, field exact match, and required-field findings. The latest local run passed all 55 expected field comparisons and all 14 classifications. This is a regression fixture, not a representative accuracy benchmark.

The retrieval fixture currently covers five synthetic queries. Its reported precision@3 was 0.3333, recall@3 was 1.0, and MRR/NDCG@3 were 1.0. The small fixture size makes these values unsuitable for production decisions. An image-only smoke invoice passed through Tesseract in the Docker app, but OCR character/word error rates have not been measured.

Before relying on extraction or search for real work, obtain permission to use a representative, appropriately de-identified, human-labeled document sample. Keep train/tune/evaluation splits separate. Record dataset version, labeling process, parser versions, and configuration. Measure per-field precision/recall and exact match, missing-field detection, OCR CER/WER by scan quality, reconciliation discrepancy detection, retrieval/citation correctness, and latency. Report sample sizes and failure examples; do not treat synthetic fixture scores as real-world accuracy.
