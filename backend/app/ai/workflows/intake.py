"""Document intake: upload → read the fields → the person checks them → a workflow starts (FR-AI-13).

The language model only fills in a form. Nothing happens until the owner has checked the fields, and HR compares
them with the document afterwards. Uploads are treated as untrusted (NFR-SEC-07): type by content, size limit,
random name outside the web root, and always sent back as a download.
"""

import logging
import uuid
from datetime import timedelta
from pathlib import Path

from sqlalchemy.orm import Session

from app.ai import leave_rules
from app.ai.llm.gateway import LLMGateway
from app.ai.names import person_name
from app.ai.textfiles import NoTextFound, extract_text
from app.ai.workflows import engine
from app.ai.workflows import repository as repo
from app.ai.workflows.extraction import read_sick_note
from app.ai.workflows.models import DocumentStatus, IntakeDocument
from app.ai.workflows.schemas import DocumentOut, SickNoteFields, SickNoteIn
from app.config import Settings
from app.core_hr.employees import service as employees
from app.core_hr.leave import service as leave
from app.database import utcnow
from app.errors import Conflict, NotFound, PermissionDenied, ValidationFailed
from app.platform.audit import service as audit
from app.platform.events import bus
from app.platform.roles import Role

log = logging.getLogger(__name__)

SICK_NOTE = "sick_note"
# The beginning of a file decides its type, not its name or what the browser says.
IMAGES = {b"\x89PNG\r\n\x1a\n": ("image/png", ".png"), b"\xff\xd8\xff": ("image/jpeg", ".jpg")}


def _out(document: IntakeDocument) -> DocumentOut:
    return DocumentOut(
        id=document.id, kind=document.kind, filename=document.filename, status=document.status,
        extracted=SickNoteFields.model_validate_json(document.extracted),
        verified=SickNoteIn.model_validate_json(document.verified) if document.verified else None,
        offline=document.offline, has_file=document.storage_key is not None, instance_id=document.instance_id,
        created_at=document.created_at)


def _read_file(filename: str, content: bytes) -> tuple[str, str, str]:
    """(media type, file extension, text). Photos and scans have no text: the person fills in the fields."""
    for start, (media_type, extension) in IMAGES.items():
        if content.startswith(start):
            return media_type, extension, ""
    is_pdf = content.startswith(b"%PDF-")
    if not is_pdf and not filename.lower().endswith((".txt", ".md")):
        raise ValidationFailed("Upload the report as a PDF, a PNG or JPEG photo, or a text file")
    try:
        text = extract_text("report.pdf" if is_pdf else filename, content)
    except NoTextFound:
        if not is_pdf:
            raise
        text = ""
    return ("application/pdf", ".pdf", text) if is_pdf else ("text/plain", ".txt", text)


def upload(db: Session, settings: Settings, llm: LLMGateway, user, filename: str, content: bytes) -> DocumentOut:
    employee = employees.get_own(db, user)
    if not employee.is_active:
        raise PermissionDenied("Former employees cannot upload documents")
    if len(content) > settings.app.max_upload_mb * 1024 * 1024:
        raise ValidationFailed(f"The file is larger than {settings.app.max_upload_mb} MB")
    filename = filename.replace("\\", "/").rpartition("/")[2] or "document"
    media_type, extension, text = _read_file(filename, content)
    db.commit()  # gives the database connection back while the model reads
    fields, offline = read_sick_note(db, llm, user, text)

    key = uuid.uuid4().hex + extension
    settings.uploads_path.mkdir(parents=True, exist_ok=True)
    path = settings.uploads_path / key
    path.write_bytes(content)
    try:
        document = repo.add(db, IntakeDocument(
            owner_id=user.id, owner_name=person_name(db, user), kind=SICK_NOTE, filename=filename[:255],
            storage_key=key, media_type=media_type, status=DocumentStatus.TO_VERIFY, extracted=fields.model_dump_json(),
            offline=offline))
        audit.record(db, "document.uploaded", user, "intake_document", document.id, SICK_NOTE)
        db.commit()
    except Exception:
        path.unlink(missing_ok=True)
        raise
    return _out(document)


def _own(db: Session, user, document_id: int) -> IntakeDocument:
    document = repo.get_document(db, document_id)
    if document is None or document.owner_id != user.id:
        raise NotFound("Document not found")
    return document


def mine(db: Session, user) -> list[DocumentOut]:
    return [_out(d) for d in repo.documents(db, user.id)]


def verify(db: Session, user, document_id: int, data: SickNoteIn) -> DocumentOut:
    """The owner confirms or corrects the fields; this starts the workflow through the event bus."""
    document = _own(db, user, document_id)
    if document.status != DocumentStatus.TO_VERIFY:
        raise Conflict("This document has already been checked")
    sick = next((t for t in leave.list_types(db, include_inactive=False) if t.code == "SICK"), None)
    if sick is None:
        raise Conflict("There is no sick leave type")
    problem = leave_rules.problem(db, user, employees.get_own(db, user), sick.id, data.start_date, data.end_date)
    if problem:
        raise ValidationFailed(problem)

    if not repo.claim_document(db, document.id):
        raise Conflict("This document has already been checked")
    db.refresh(document)
    document.verified = data.model_dump_json()
    started: list = []
    bus.publish("document.verified", db=db, actor=user, user_id=user.id, kind=document.kind, document_id=document.id,
                **data.model_dump(), started=started)
    if not started:  # no valid definition listens: nothing is saved, so the person can try again later
        db.rollback()
        raise Conflict("This process is not available at the moment; please contact HR")
    document.instance_id = started[0].id
    audit.record(db, "document.verified", user, "intake_document", document.id, document.kind)
    db.commit()
    for instance in started:
        engine.run(db, instance.id)
    return _out(document)


def discard(db: Session, settings: Settings, user, document_id: int) -> None:
    """The owner deletes a document that has not started a workflow."""
    document = _own(db, user, document_id)
    if document.status != DocumentStatus.TO_VERIFY:
        raise Conflict("This document belongs to a workflow and cannot be deleted")
    audit.record(db, "document.discarded", user, "intake_document", document.id, document.kind)
    key = document.storage_key
    repo.delete(db, document)
    db.commit()
    if key:
        (settings.uploads_path / key).unlink(missing_ok=True)


def file(db: Session, settings: Settings, user, document_id: int) -> tuple[IntakeDocument, Path]:
    """The file, for its owner and, once it belongs to a workflow, for HR. Every download is audited."""
    document = repo.get_document(db, document_id)
    allowed = document is not None and (
        document.owner_id == user.id or (user.has_any_role(Role.HR) and document.status == DocumentStatus.VERIFIED))
    if not allowed:
        raise NotFound("Document not found")
    path = settings.uploads_path / document.storage_key if document.storage_key else None
    if path is None or not path.is_file():
        raise NotFound("The file has been deleted")
    audit.record(db, "document.downloaded", user, "intake_document", document.id, document.kind)
    db.commit()
    return document, path


def delete_old_files(db: Session, settings: Settings) -> int:
    """Uploaded files are deleted after the retention time; the checked dates stay with the workflow."""
    documents = repo.documents_with_old_files(db, utcnow() - timedelta(days=settings.ai.workflows.document_days))
    for document in documents:
        (settings.uploads_path / document.storage_key).unlink(missing_ok=True)
        document.storage_key = None
        audit.record(db, "document.file_deleted", None, "intake_document", document.id, document.kind,
                     actor_email="system")
    if documents:
        db.commit()
    return len(documents)
