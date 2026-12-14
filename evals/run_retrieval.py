"""Run the small synthetic retrieval regression set (no network/model required)."""
import json
import math
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app.retrieval import hashed_vector, hybrid_rank


def main():
    dataset = json.loads(Path(__file__).parent.joinpath("data/retrieval_cases.jsonl").read_text(encoding="utf-8").splitlines()[0])
    chunks = [
        {"id": item["id"], "document_id": item["id"], "filename": item["id"] + ".txt", "page_number": 1,
         "text": item["text"], "embedding_json": json.dumps(hashed_vector(item["text"]))}
        for item in dataset["chunks"]
    ]
    k = 3
    precision, recall, reciprocal_rank, ndcg = [], [], [], []
    details = []
    for case in dataset["queries"]:
        results = hybrid_rank(case["query"], chunks, limit=k)
        ranked = [result["id"] for result in results]
        relevant = set(case["relevant"])
        hits = [1 if item in relevant else 0 for item in ranked]
        precision.append(sum(hits) / k)
        recall.append(sum(hits) / max(len(relevant), 1))
        reciprocal_rank.append(next((1 / (index + 1) for index, hit in enumerate(hits) if hit), 0.0))
        dcg = sum(hit / math.log2(index + 2) for index, hit in enumerate(hits))
        ideal = sum(1 / math.log2(index + 2) for index in range(min(len(relevant), k)))
        ndcg.append(dcg / ideal if ideal else 0.0)
        details.append({"query": case["query"], "relevant": sorted(relevant), "ranked": ranked, "top_hit": bool(hits and hits[0])})
    summary = {"dataset": "synthetic-finance-retrieval-v1", "queries": len(dataset["queries"]), "k": k,
               "precision_at_k": round(sum(precision) / len(precision), 4),
               "recall_at_k": round(sum(recall) / len(recall), 4),
               "mrr": round(sum(reciprocal_rank) / len(reciprocal_rank), 4),
               "ndcg_at_k": round(sum(ndcg) / len(ndcg), 4), "cases": details}
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
