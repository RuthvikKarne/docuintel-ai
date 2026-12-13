# Document pipeline

Upload validates supported PDF/JPEG/PNG extensions, declared media type, file signatures, and configured byte limit. SHA-256 detects exact repeats within the supplied organization identifier. Original files are saved under UUID names outside the static directory.

Digital PDFs use PyMuPDF native text. Pages with little native text are passed to Tesseract when available. Images use Tesseract when enabled and installed. Text includes page markers. The deterministic classifier recognizes invoice, purchase order, delivery receipt, expense receipt, and credit note signals, with `unknown` fallback. Invoice extraction is a small regex baseline; absent fields remain null. Financial consistency uses Decimal and a two-cent tolerance.

This baseline does not yet preserve bounding boxes or field-level provenance. Add layout provenance before using extraction values in operational decisions.
