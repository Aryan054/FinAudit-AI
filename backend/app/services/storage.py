from __future__ import annotations

import hashlib
import io
import tempfile
import uuid
from pathlib import Path

from pypdf import PdfReader

from app.config import get_settings


def compute_sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sanitize_filename(filename: str, max_len: int = 200) -> str:
    """Strip NUL bytes/path parts and cap length for PostgreSQL VARCHAR(255) safety."""
    raw = (filename or "document.pdf").replace("\x00", "").strip()
    name = Path(raw).name.replace(" ", "_") or "document.pdf"
    if len(name) <= max_len:
        return name
    stem = Path(name).stem
    suffix = Path(name).suffix[:20]
    keep = max(1, max_len - len(suffix))
    return f"{stem[:keep]}{suffix}"


def _clean_text_for_db(text: str) -> str:
    """Remove NUL (0x00) bytes rejected by PostgreSQL text columns."""
    return (text or "").replace("\x00", "")


def save_uploaded_file(filename: str, content: bytes) -> tuple[str, str]:
    """Save uploaded bytes to disk and return (file_path, sha256)."""
    settings = get_settings()
    # Keep on-disk filename short so Windows MAX_PATH (260 chars) is never exceeded.
    safe_disk_name = sanitize_filename(filename, max_len=80)
    unique_name = f"{uuid.uuid4().hex}_{safe_disk_name}"
    try:
        dest = settings.upload_path / unique_name
        dest.write_bytes(content)
    except OSError:
        fallback_dir = Path(tempfile.gettempdir()) / "finaudit_uploads"
        fallback_dir.mkdir(parents=True, exist_ok=True)
        dest = fallback_dir / unique_name
        dest.write_bytes(content)
    return str(dest)[:512], compute_sha256(content)


def extract_text_from_bytes(filename: str, content_type: str, data: bytes) -> str:
    """Extract text from PDF, plain text, JSON, or CSV uploads."""
    lower_name = (filename or "").lower()
    ctype = (content_type or "").lower()
    if lower_name.endswith(".pdf") or "pdf" in ctype:
        try:
            reader = PdfReader(io.BytesIO(data))
            pages = [page.extract_text() or "" for page in reader.pages]
            text = _clean_text_for_db("\n".join(pages)).strip()
            if text:
                return text
        except Exception:
            pass

    if any(
        lower_name.endswith(ext)
        for ext in (".txt", ".csv", ".json", ".md", ".log", ".xml", ".html")
    ) or ctype.startswith("text/"):
        return _clean_text_for_db(data.decode("utf-8", errors="replace"))

    # Fallback: attempt utf-8 decode if printable
    decoded = _clean_text_for_db(data.decode("utf-8", errors="ignore"))
    return decoded if len(decoded.strip()) > 20 else ""
