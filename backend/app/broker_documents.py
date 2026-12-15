"""
Documents a broker uploads with their registration, one per number (RERA, RERA application, PAN, GSTIN), so sales managers and
admins can check the numbers against them. They hold personal data, so they're kept in the database rather than in the
public media folder, and only reviewers can open them (portal login, or the link in their approval email).

The app uploads each file first (POST /auth/register/documents, before there's a login) and gets a one-time token,
which the registration then names. Files never attached to a registration are deleted after a day.
"""

import json
from datetime import timedelta
from urllib.parse import quote

from fastapi.responses import Response
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app import account_form
from app.account_form import AccountField
from app.db import utcnow
from app.models import BrokerDocument, Registration
from app.notify import Attachment
from app.security import hash_token, new_token

MAX_MB = 5
UNATTACHED_HOURS = 24


class DocumentError(ValueError):
    """Bad upload; the message is shown to the broker."""


def _content_type(data: bytes) -> str:
    """Trust the bytes, not the file name or the type the app sent."""
    if data.startswith(b"%PDF-"):
        return "application/pdf"
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if data.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    raise DocumentError("Upload a PDF, JPG or PNG file.")


def save_upload(db: Session, form: list[AccountField], field_key: str, filename: str, data: bytes) -> str:
    """Stores a file not attached to a registration yet; returns its token. Caller commits."""
    if not any(f.enabled and f.key == field_key and account_form.takes_document(f) for f in form):
        raise DocumentError("This field doesn't take a document.")
    if not data:
        raise DocumentError("The file is empty.")
    if len(data) > MAX_MB * 1024 * 1024:
        raise DocumentError(f"The file is too large. The limit is {MAX_MB} MB.")
    content_type = _content_type(data)
    db.execute(delete(BrokerDocument).where(BrokerDocument.registration_id.is_(None),
                                            BrokerDocument.created_at < utcnow() - timedelta(hours=UNATTACHED_HOURS)))
    token, token_hash = new_token()
    name = "".join(c for c in filename if c.isprintable() and c not in '/\\"')[-120:].strip() or field_key
    db.add(BrokerDocument(token_hash=token_hash, field_key=field_key, filename=name, content_type=content_type, size=len(data), data=data))
    return token


def attach(db: Session, reg: Registration, form: list[AccountField], tokens: dict) -> None:
    """Links the uploaded files ({field key: token}) to the registration. Caller commits."""
    labels = {f.key: f.label for f in form}
    for key, token in tokens.items():
        doc = db.scalar(select(BrokerDocument).where(BrokerDocument.token_hash == hash_token(str(token)))) if token else None
        if not doc or doc.registration_id or doc.field_key != key:
            raise DocumentError(f"{labels.get(key, 'A document')}: please attach the document again.")
        doc.registration_id = reg.id


def for_review(db: Session, reg: Registration, form: list[AccountField]) -> list[dict]:
    """Each number the broker gave (or uploaded a document for), with its document if there is one."""
    docs = {d.field_key: d for d in db.scalars(select(BrokerDocument).where(BrokerDocument.registration_id == reg.id))}
    values = json.loads(reg.fields)
    result = []
    for f in form:
        doc, number = docs.get(f.key), values.get(f.sfField)
        if account_form.takes_document(f) and (doc or (f.enabled and number)):
            result.append({"key": f.key, "label": f.label, "number": number, "id": doc.id if doc else None,
                           "filename": doc.filename if doc else None})
    return result


def attachments(db: Session, reg: Registration, form: list[AccountField]) -> list[Attachment]:
    """The registration's documents to attach to an email, named after their field: "PAN - scan.pdf"."""
    labels = {f.key: f.label for f in form}
    result = []
    for d in db.scalars(select(BrokerDocument).where(BrokerDocument.registration_id == reg.id).order_by(BrokerDocument.id)):
        name = "".join(c for c in f"{labels.get(d.field_key, d.field_key)} - {d.filename}" if c.isprintable() and c not in '/\\"')
        result.append(Attachment(name, d.content_type, d.data))
    return result


def get(db: Session, document_id: int) -> BrokerDocument | None:
    doc = db.get(BrokerDocument, document_id)
    return doc if doc and doc.registration_id else None


def as_response(doc: BrokerDocument) -> Response:
    return Response(doc.data, media_type=doc.content_type, headers={
        "Content-Disposition": f"inline; filename*=UTF-8''{quote(doc.filename)}",
        "Cache-Control": "no-store", "X-Content-Type-Options": "nosniff", "Referrer-Policy": "no-referrer",
    })
