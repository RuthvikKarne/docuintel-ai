"""Optional synthetic OCR scorecard. Results are regression signals, not field accuracy claims."""
from pathlib import Path
import json
import shutil
import statistics
import tempfile
import time

from PIL import Image, ImageDraw, ImageFont


CASES = [
    "INVOICE NUMBER NW 1001 TOTAL USD 135.00",
    "SUPPLIER KAVERI OFFICE SUPPLY TAX INR 450.00",
    "INVOICE DATE 2026 04 12 AMOUNT DUE 84.25",
]


def distance(left: list, right: list) -> int:
    previous = list(range(len(right) + 1))
    for index, a in enumerate(left, 1):
        current = [index]
        for j, b in enumerate(right, 1):
            current.append(min(current[-1] + 1, previous[j] + 1, previous[j - 1] + (a != b)))
        previous = current
    return previous[-1]


def percentile(values: list[float], fraction: float) -> float:
    values = sorted(values)
    return values[min(len(values) - 1, max(0, int(len(values) * fraction + 0.999) - 1))]


def run() -> dict:
    if not shutil.which("tesseract"):
        return {"status": "skipped", "reason": "Tesseract is not installed.", "cases": len(CASES)}
    import pytesseract
    errors, latencies, char_count, word_count = [], [], 0, 0
    with tempfile.TemporaryDirectory() as directory:
        for index, expected in enumerate(CASES):
            image = Image.new("RGB", (1800, 260), "white")
            draw = ImageDraw.Draw(image)
            font_path = "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"
            font = ImageFont.truetype(font_path, 64) if Path(font_path).is_file() else ImageFont.load_default()
            draw.text((60, 70), expected, fill="black", font=font)
            image_path = Path(directory) / f"ocr-{index}.png"
            image.save(image_path)
            started = time.perf_counter()
            actual = pytesseract.image_to_string(str(image_path), config="--psm 6").strip().upper()
            latencies.append((time.perf_counter() - started) * 1000)
            target = expected.upper()
            errors.append(distance(list(target.replace(" ", "")), list(actual.replace(" ", ""))))
            char_count += len(target.replace(" ", ""))
            target_words, actual_words = target.split(), actual.split()
            word_count += len(target_words)
            errors[-1] = (errors[-1], distance(target_words, actual_words))
    return {
        "status": "measured", "dataset": "synthetic-invoice-ocr-v1", "cases": len(CASES),
        "character_error_rate": round(sum(row[0] for row in errors) / char_count, 4),
        "word_error_rate": round(sum(row[1] for row in errors) / word_count, 4),
        "latency_ms": {"p50": round(statistics.median(latencies), 2), "p95": round(percentile(latencies, .95), 2)},
        "scope_note": "Synthetic rendered text only; not representative of photographed or scanned finance documents.",
    }


if __name__ == "__main__":
    print(json.dumps(run(), indent=2))
