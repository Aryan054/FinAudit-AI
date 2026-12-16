from __future__ import annotations

import hashlib
import io
import uuid
from pathlib import Path

from pypdf import PdfReader

from app.config import get_settings


def compute_sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def save_uploaded_file(filename: str, content: bytes) -> tuple[str, str]:
    """Save uploaded bytes to disk and return (file_path, sha256)."""
    settings = get_settings()
    safe_name = Path(filename).name.replace(" ", "_")
    unique_name = f"{uuid.uuid4().hex}_{safe_name}"
    dest = settings.upload_path / unique_name
    dest.write_bytes(content)
    return str(dest), compute_sha256(content)


def extract_text_from_bytes(filename: str, content_type: str, data: bytes) -> str:
    """Extract text from PDF, plain text, JSON, or CSV uploads."""
    lower_name = filename.lower()
    if lower_name.endswith(".pdf") or "pdf" in (content_type or "").lower():
        try:
            reader = PdfReader(io.BytesIO(data))
            pages = [page.extract_text() or "" for page in reader.pages]
            text = "\n".join(pages).strip()
            if text:
                return text
        except Exception:
            pass

    if any(
        lower_name.endswith(ext)
        for ext in (".txt", ".csv", ".json", ".md", ".log", ".xml", ".html")
    ) or content_type.startswith("text/"):
        return data.decode("utf-8", errors="replace")

    # Fallback: attempt utf-8 decode if printable
    decoded = data.decode("utf-8", errors="ignore")
    return decoded if len(decoded.strip()) > 20 else ""

