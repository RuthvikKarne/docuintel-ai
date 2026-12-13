# Local deployment

Run with Python 3.11 and `pip install -r requirements.txt`, then `uvicorn app.main:app --host 127.0.0.1 --port 8000`. Or use `docker compose up --build`; uploaded data and the development signing secret persist in the named Docker volume. For local OCR, install Tesseract and ensure it is on PATH. Configure storage, upload size, and `DOCUINTEL_AUTH_SECRET` through the environment. Register an organization administrator in the UI on first use. This is a development deployment only; do not publish it as a financial service.
