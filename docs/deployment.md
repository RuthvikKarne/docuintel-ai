# Local deployment

Run with Python 3.11 and `pip install -r requirements.txt`, then `uvicorn app.main:app --host 127.0.0.1 --port 8000`. Or use `docker compose up --build`; uploaded data persists in the named Docker volume. For local OCR, install Tesseract and ensure it is on PATH. Configure storage and maximum upload size through the environment. This is a development deployment only; do not publish it as a financial service.
