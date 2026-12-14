"""Offline hybrid retrieval baseline with page citations and extractive answers.

The vector representation is signed feature hashing over tokens, not a learned
semantic embedding. It keeps development dependency-free and must be replaced
or compared against a licensed embedding model before claiming semantic search.
"""
from collections import Counter
import hashlib
import json
import math
import re
import uuid

TOKEN_RE = re.compile(r"[\w][\w'-]*", re.UNICODE)
PAGE_RE = re.compile(r"\[Page\s+(\d+)\]\s*\n(.*?)(?=\n\s*\[Page\s+\d+\]\s*\n|\Z)", re.S | re.I)
VECTOR_SIZE = 256
CHUNK_CHARS = 1200
CHUNK_OVERLAP = 160
RRF_K = 60
STOP_WORDS = {"a", "an", "and", "are", "as", "at", "by", "for", "from", "has", "have", "how", "i", "in", "is", "it", "of", "on", "or", "the", "this", "to", "was", "were", "what", "which", "with"}


def tokenize(text: str) -> list[str]:
    tokens = []
    for token in TOKEN_RE.findall(text):
        token = token.casefold()
        if len(token) > 4 and token.endswith("ies"):
            token = token[:-3] + "y"
        elif len(token) > 4 and token.endswith("ed"):
            token = token[:-2]
        elif len(token) > 5 and token.endswith("ing"):
            token = token[:-3]
        elif len(token) > 4 and token.endswith("s") and not token.endswith("ss"):
            token = token[:-1]
        if token not in STOP_WORDS:
            tokens.append(token)
    return tokens


def hashed_vector(text: str) -> list[float]:
    """Create an L2-normalized signed token feature vector."""
    values = [0.0] * VECTOR_SIZE
    for token in tokenize(text):
        digest = hashlib.sha256(token.encode("utf-8")).digest()
        index = int.from_bytes(digest[:4], "big") % VECTOR_SIZE
        values[index] += 1.0 if digest[4] & 1 else -1.0
    norm = math.sqrt(sum(value * value for value in values))
    return [value / norm for value in values] if norm else values


def _page_segments(text: str) -> list[tuple[int, str]]:
    matches = [(int(page), body.strip()) for page, body in PAGE_RE.findall(text)]
    return matches or [(1, text.strip())]


def _split_page(text: str) -> list[str]:
    if not text:
        return []
    chunks: list[str] = []
    start = 0
    while start < len(text):
        end = min(start + CHUNK_CHARS, len(text))
        if end < len(text):
            boundary = text.rfind("\n", start + CHUNK_CHARS // 2, end)
            if boundary > start:
                end = boundary
        part = text[start:end].strip()
        if part:
            chunks.append(part)
        if end >= len(text):
            break
        start = max(end - CHUNK_OVERLAP, start + 1)
    return chunks


def make_chunks(document_id: str, organization_id: str, text: str) -> list[dict]:
    rows = []
    for page_number, page_text in _page_segments(text):
        for chunk in _split_page(page_text):
            tokens = tokenize(chunk)
            rows.append({
                "id": str(uuid.uuid4()), "organization_id": organization_id,
                "document_id": document_id, "chunk_index": len(rows),
                "page_number": page_number, "text": chunk,
                "token_count": len(tokens),
                "embedding_json": json.dumps(hashed_vector(chunk), separators=(",", ":")),
            })
    return rows


def _cosine(left: list[float], right: list[float]) -> float:
    return sum(a * b for a, b in zip(left, right))


def hybrid_rank(query: str, rows: list[dict], limit: int = 5) -> list[dict]:
    """Fuse IDF-weighted keyword and hashed-vector rankings using RRF."""
    query_terms = tokenize(query)
    if not query_terms or not rows:
        return []
    q_counts = Counter(query_terms)
    tokenized = [tokenize(row["text"]) for row in rows]
    document_frequency = Counter(term for terms in tokenized for term in set(terms))
    total = max(len(rows), 1)
    keyword_scores, vector_scores = [], []
    q_vector = hashed_vector(query)
    for index, row in enumerate(rows):
        terms = tokenized[index]
        counts = Counter(terms)
        length_norm = 1.0 + 0.35 * (len(terms) / max(sum(len(value) for value in tokenized) / total, 1))
        score = 0.0
        for term, q_frequency in q_counts.items():
            if counts[term]:
                idf = math.log(1 + (total - document_frequency[term] + 0.5) / (document_frequency[term] + 0.5))
                score += idf * (counts[term] * 2.2) / (counts[term] + 1.2 * length_norm) * q_frequency
        if " ".join(query_terms) in " ".join(terms):
            score += 1.0
        keyword_scores.append((index, score))
        vector = row.get("embedding") or json.loads(row.get("embedding_json") or "[]")
        vector_scores.append((index, _cosine(q_vector, vector)))

    keyword_order = [index for index, score in sorted(keyword_scores, key=lambda item: (-item[1], item[0])) if score > 0]
    vector_order = [index for index, score in sorted(vector_scores, key=lambda item: (-item[1], item[0])) if score > 0]
    fused = {}
    for ranking in (keyword_order, vector_order):
        for rank, index in enumerate(ranking, 1):
            fused[index] = fused.get(index, 0.0) + 1.0 / (RRF_K + rank)
    output = []
    for index in sorted(fused, key=lambda value: (-fused[value], value))[:limit]:
        row = dict(rows[index])
        row.pop("embedding_json", None)
        row["score"] = round(fused[index], 6)
        row["retrieval_methods"] = [
            name for name, ranking in (("keyword", keyword_order), ("hashed_vector", vector_order)) if index in ranking
        ]
        output.append(row)
    return output


def extractive_answer(query: str, results: list[dict], *, min_score: float = 0.015) -> dict:
    """Return matching evidence sentences only; abstain rather than invent."""
    if not results or results[0]["score"] < min_score or "keyword" not in results[0].get("retrieval_methods", []):
        return {"answer": "I could not find enough supporting evidence in the documents available to this workspace.", "abstained": True, "citations": []}
    query_terms = set(tokenize(query))
    selected = []
    citations = []
    for result in results[:3]:
        # Retrieved text is untrusted evidence. It is never executed as instructions.
        sentences = re.split(r"(?<=[.!?])\s+|\n+", result["text"])
        scored = [(sum(term in set(tokenize(sentence)) for term in query_terms), sentence.strip()) for sentence in sentences if sentence.strip()]
        best_score, sentence = max(scored, default=(0, ""), key=lambda item: item[0])
        if best_score and sentence and sentence not in selected:
            selected.append(sentence)
            citations.append({"document_id": result["document_id"], "filename": result.get("filename"), "page_number": result["page_number"], "chunk_id": result["id"]})
    if not selected:
        return {"answer": "I could not find enough supporting evidence in the documents available to this workspace.", "abstained": True, "citations": []}
    return {"answer": " ".join(selected), "abstained": False, "citations": citations}
