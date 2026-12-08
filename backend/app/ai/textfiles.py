"""Reads the text of an uploaded file (policy documents, document intake; NFR-SEC-07).

The kind of file is decided by its content and extension, never by the content type the browser claims.
Scanned pages have no text: OCR is out of scope, and the user is told so.
"""

import io
import logging
from pathlib import PurePath

from pypdf import PdfReader

from app.errors import ValidationFailed

log = logging.getLogger(__name__)

TEXT_SUFFIXES = {".md", ".txt"}
MAX_PAGES = 100
MAX_CHARS = 200_000


class NoTextFound(ValidationFailed):
    """The file is fine, but there is no text in it: a scan or a photo."""


def extract_text(filename: str, content: bytes) -> str:
    if not content:
        raise ValidationFailed("The file is empty")
    suffix = PurePath(filename).suffix.lower()
    if suffix == ".pdf":
        text = _pdf_text(content)
    elif suffix in TEXT_SUFFIXES:
        try:
            text = content.decode("utf-8-sig")
        except UnicodeDecodeError:
            raise ValidationFailed("The text file must be saved as UTF-8") from None
        if "\x00" in text:
            raise ValidationFailed("This is not a text file")
    else:
        raise ValidationFailed("Upload a Markdown (.md), text (.txt) or PDF file")
    text = text.replace("\r\n", "\n").strip()
    if not text:
        raise NoTextFound("No text was found in the file; scanned documents are not supported")
    if len(text) > MAX_CHARS:
        raise ValidationFailed(f"The document is longer than {MAX_CHARS:,} characters")
    return text


def _pdf_text(content: bytes) -> str:
    if not content.startswith(b"%PDF-"):
        raise ValidationFailed("This is not a PDF file")
    try:
        reader = PdfReader(io.BytesIO(content))
        if len(reader.pages) > MAX_PAGES:
            raise ValidationFailed(f"The PDF has more than {MAX_PAGES} pages")
        parts, size = [], 0
        for page in reader.pages:
            parts.append(page.extract_text() or "")
            size += len(parts[-1])
            if size > MAX_CHARS:
                break  # refused by the caller
        return "\n\n".join(parts)
    except ValidationFailed:
        raise
    except Exception as error:  # a damaged or protected file raises many kinds of errors
        log.info("PDF could not be read: %s", type(error).__name__)
        raise ValidationFailed("The PDF could not be read; it may be damaged or protected") from None
