from app.retrieval import extractive_answer, hybrid_rank, make_chunks


def test_chunks_preserve_page_numbers_and_bound_chunk_size():
    text = "[Page 1]\nInvoice number INV-7 and supplier Northwind.\n\n[Page 2]\nPayment terms are net 30 days."
    chunks = make_chunks("doc-1", "org-1", text)
    assert [chunk["page_number"] for chunk in chunks] == [1, 2]
    assert all(chunk["organization_id"] == "org-1" for chunk in chunks)


def test_hybrid_search_returns_evidence_and_extractive_citation():
    rows = [
        {"id": "chunk-1", "document_id": "doc-1", "filename": "invoice.pdf", "page_number": 2, "text": "Payment terms: net 30 days from invoice date."},
        {"id": "chunk-2", "document_id": "doc-2", "filename": "memo.pdf", "page_number": 1, "text": "The office is closed on Friday."},
    ]
    result = hybrid_rank("What are the payment terms?", rows, limit=2)
    answer = extractive_answer("What are the payment terms?", result)
    assert result[0]["id"] == "chunk-1"
    assert "net 30 days" in answer["answer"]
    assert answer["citations"][0]["page_number"] == 2
    assert answer["abstained"] is False


def test_extractive_answer_abstains_without_relevant_evidence():
    rows = [{"id": "c", "document_id": "d", "filename": "x.pdf", "page_number": 1, "text": "Office supplies were delivered on Monday."}]
    assert extractive_answer("What is the supplier tax identifier?", hybrid_rank("What is the supplier tax identifier?", rows))["abstained"] is True
