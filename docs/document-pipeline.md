# Document pipeline

Upload validates supported PDF/JPEG/PNG extensions, declared media type, file signatures, and configured byte limit. SHA-256 detects exact repeats within the authenticated user's organization. Original files are saved under UUID names outside the static directory. A document row and its unique processing job are committed in one database transaction before returning `202`.

Digital PDFs use PyMuPDF native text. Pages with little native text are passed to Tesseract when available. Images use Tesseract when enabled and installed. Text includes page markers. The deterministic classifier recognizes invoice, purchase order, delivery receipt, expense receipt, and credit note signals, with `unknown` fallback. Invoice extraction is a small regex baseline; absent fields remain null. Financial consistency uses Decimal and a two-cent tolerance.

The worker polls for ready jobs, claims them through a conditional database update, and sets a 15-minute lease. Failures retry up to three total attempts with delays; expired leases are recovered automatically. The reviewer can inspect job attempts and request a manual retry after terminal failure. The queue uses the same SQL database as document records instead of a separate broker.

This baseline does not yet preserve bounding boxes or field-level provenance. Add layout provenance before using extraction values in operational decisions.
