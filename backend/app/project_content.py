"""
Photos, documents, schemes and videos that sales managers and admins upload for a project, shown to brokers in the app
next to Salesforce's own files. Files are kept with the other project media (unguessable names, public: brokers share
the links with customers). A scheme can be text only, and stops showing after its last day.
"""

import secrets
import shutil
from datetime import date, datetime, timedelta, timezone
from typing import BinaryIO

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.db import as_utc
from app.models import AdminUser, AuditLog, ProjectContent
from app.project_media import MediaError, media_dir, media_url
from app.salesforce.base import Record

IST = timezone(timedelta(hours=5, minutes=30))
KINDS = ("scheme", "photo", "document", "video")
LIMIT_MB = {"scheme": 25, "photo": 10, "document": 25, "video": 50}
MAX_PER_KIND = 50

IMAGES = {"png", "jpg", "webp"}
OFFICE = {"docx", "xlsx", "pptx"}
ALLOWED = {"scheme": IMAGES | {"pdf"}, "photo": IMAGES, "document": IMAGES | OFFICE | {"pdf"}, "video": {"mp4", "mov"}}
WRONG_TYPE = {
    "scheme": "Use a PDF, or a PNG, JPG or WebP image.",
    "photo": "Use a PNG, JPG or WebP image.",
    "document": "Use a PDF, Word, Excel or PowerPoint file, or an image.",
    "video": "Use an MP4 or MOV video, or add a YouTube link instead.",
}


def _extension(head: bytes, filename: str) -> str | None:
    """By the bytes, not the name; the name only tells Office formats (all zip files) and MP4/MOV apart."""
    named = filename.rsplit(".", 1)[-1].lower() if "." in filename else ""
    if head.startswith(b"%PDF-"):
        return "pdf"
    if head.startswith(b"\x89PNG\r\n\x1a\n"):
        return "png"
    if head.startswith(b"\xff\xd8\xff"):
        return "jpg"
    if head[:4] == b"RIFF" and head[8:12] == b"WEBP":
        return "webp"
    if head.startswith(b"PK\x03\x04") and named in OFFICE:
        return named
    if head[4:8] == b"ftyp":
        return "mov" if head[8:10] == b"qt" else "mp4"
    return None


def add(
    db: Session, project: Record, user: AdminUser, *, kind: str, title: str, description: str = "", valid_until: str = "",
    file: BinaryIO | None = None, filename: str = "", size: int = 0,
) -> ProjectContent:
    """Stores one item and its file. Caller commits. Raises MediaError with a message for the portal."""
    if kind not in KINDS:
        raise MediaError("Unknown type.")
    title, description = title.strip(), description.strip()
    if not title:
        title = filename.rsplit(".", 1)[0].strip()
    if not title:
        raise MediaError("Add a title.")
    last_day = None
    if kind == "scheme" and valid_until:
        try:
            last_day = date.fromisoformat(valid_until)
        except ValueError:
            raise MediaError("Enter the last day of the scheme as a valid date.") from None
        if last_day < datetime.now(IST).date():
            raise MediaError("The scheme's last day is already over.")
    if not file and not (kind == "scheme" and description):
        raise MediaError("Describe the scheme or attach a file." if kind == "scheme" else "Choose a file.")
    if len(list(db.scalars(select(ProjectContent.id).where(ProjectContent.sf_project_id == project["Id"], ProjectContent.kind == kind)))) >= MAX_PER_KIND:
        raise MediaError(f"This project already has {MAX_PER_KIND} of these. Remove one first.")

    stored = extension = None
    if file:
        if not size:
            raise MediaError("The file is empty.")
        if size > LIMIT_MB[kind] * 1024 * 1024:
            raise MediaError(f"The file is too large. The limit is {LIMIT_MB[kind]} MB.")
        head = file.read(16)
        file.seek(0)
        extension = _extension(head, filename)
        if extension not in ALLOWED[kind]:
            raise MediaError(WRONG_TYPE[kind])
        stored = f"{secrets.token_hex(16)}.{extension}"
        with open(media_dir() / stored, "wb") as out:
            shutil.copyfileobj(file, out)
    item = ProjectContent(
        id=secrets.token_hex(12), sf_project_id=project["Id"], kind=kind, title=title[:150], description=description[:2000] or None,
        valid_until=last_day.isoformat() if last_day else None, file=stored, extension=extension, size=size if stored else None, created_by=user.id,
    )
    db.add(item)
    db.add(AuditLog(admin_id=user.id, action=f"project_{kind}_add", detail=f"{project.get('Name')}: {item.title}"))
    db.flush()
    return item


def remove(db: Session, project: Record, item: ProjectContent, user: AdminUser) -> str | None:
    """Caller commits, then deletes the returned file (delete_file)."""
    db.delete(item)
    db.add(AuditLog(admin_id=user.id, action=f"project_{item.kind}_remove", detail=f"{project.get('Name')}: {item.title}"))
    return item.file


def delete_file(name: str | None) -> None:
    if name:
        (media_dir() / name).unlink(missing_ok=True)


def for_project(db: Session, project_id: str) -> list[ProjectContent]:
    """Newest first."""
    return list(db.scalars(select(ProjectContent).where(ProjectContent.sf_project_id == project_id).order_by(ProjectContent.created_at.desc())))


def expired(item: ProjectContent) -> bool:
    return bool(item.valid_until and item.valid_until < datetime.now(IST).date().isoformat())


def as_json(db: Session, item: ProjectContent) -> dict:
    """The portal's view."""
    by = db.get(AdminUser, item.created_by) if item.created_by else None
    return {
        "id": item.id, "kind": item.kind, "title": item.title, "description": item.description, "validUntil": item.valid_until,
        "expired": expired(item), "url": media_url(item.file), "extension": item.extension, "size": item.size,
        "createdAt": as_utc(item.created_at).isoformat(), "createdBy": by.name if by else None,
    }


def with_content(db: Session, project: Record) -> Record:
    """
    Adds the uploads to a project for the broker app. Files go into "Files" and videos into "Videos", which every app
    version shows; Kind (and "Schemes") let newer ones show photos and schemes on their own.
    """
    base = get_settings().public_base_url
    items = [i for i in for_project(db, project["Id"]) if not expired(i)]
    # Absolute: these open in the browser and get shared.
    url = {i.id: f"{base}{media_url(i.file)}" if i.file else None for i in items}
    files = [
        {"Id": i.id, "Title": i.title, "FileExtension": i.extension, "ContentSize": i.size, "CreatedDate": as_utc(i.created_at).isoformat(),
         "DownloadUrl": url[i.id], "Kind": i.kind}
        for i in items if i.file and i.kind != "video"
    ]
    return {
        **project,
        "Files": files + list(project.get("Files") or []),
        "Videos": [{"Id": i.id, "Title": i.title, "URL__c": url[i.id], "Thumbnail_URL__c": None} for i in items if i.kind == "video"]
        + list(project.get("Videos") or []),
        "Schemes": [
            {"Id": i.id, "Title": i.title, "Description": i.description, "Valid_Until": i.valid_until, "URL__c": url[i.id]}
            for i in items if i.kind == "scheme"
        ],
    }
