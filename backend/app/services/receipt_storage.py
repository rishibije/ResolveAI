"""Private local storage for receipt uploads."""

from dataclasses import dataclass
import hashlib
import os
from pathlib import Path
import uuid

from fastapi import UploadFile

from app.core.config import Settings

_MIME_EXTENSIONS = {
    "image/jpeg": ".jpg",
    "image/png": ".png",
    "application/pdf": ".pdf",
}
_SIGNATURES = {
    "image/jpeg": lambda header: header.startswith(b"\xff\xd8\xff"),
    "image/png": lambda header: header.startswith(b"\x89PNG\r\n\x1a\n"),
    "application/pdf": lambda header: header.startswith(b"%PDF-"),
}
_CHUNK_SIZE = 64 * 1024


class InvalidReceiptFile(ValueError):
    """The upload is empty, unsupported, or has a mismatched file signature."""


class ReceiptUploadTooLarge(ValueError):
    """The upload exceeds the configured byte limit."""


class UnsafeStorageLocation(ValueError):
    """The configured receipt storage location is publicly served."""


@dataclass(frozen=True)
class StoredReceipt:
    file_name: str
    relative_path: str
    absolute_path: Path
    mime_type: str
    file_hash: str


def _is_within(path: Path, parent: Path) -> bool:
    try:
        path.relative_to(parent)
        return True
    except ValueError:
        return False


def _receipt_directory(settings: Settings) -> Path:
    backend_root = Path(__file__).resolve().parents[2]
    storage_root = Path(settings.LOCAL_STORAGE_PATH).expanduser()
    if not storage_root.is_absolute():
        storage_root = backend_root / storage_root
    storage_root = storage_root.resolve()
    receipt_directory = (storage_root / "receipts").resolve()

    project_root = backend_root.parent
    public_directories = (
        project_root / "frontend" / "public",
        backend_root / "public",
        backend_root / "app" / "static",
    )
    if any(
        _is_within(receipt_directory, public_directory.resolve())
        for public_directory in public_directories
    ):
        raise UnsafeStorageLocation(
            "Receipt storage must be outside publicly served directories."
        )
    if not _is_within(receipt_directory, storage_root):
        raise UnsafeStorageLocation("Receipt storage path escapes its configured root.")
    return receipt_directory


async def store_receipt_upload(
    upload: UploadFile,
    settings: Settings,
) -> StoredReceipt:
    mime_type = upload.content_type or ""
    extension = _MIME_EXTENSIONS.get(mime_type)
    if extension is None:
        raise InvalidReceiptFile("Unsupported receipt media type.")

    receipt_directory = _receipt_directory(settings)
    receipt_directory.mkdir(parents=True, exist_ok=True)

    file_name = f"{uuid.uuid4().hex}{extension}"
    destination = receipt_directory / file_name
    temporary_path = receipt_directory / f".{file_name}.part"
    digest = hashlib.sha256()
    header = bytearray()
    total_bytes = 0

    try:
        with temporary_path.open("xb") as output:
            while chunk := await upload.read(_CHUNK_SIZE):
                total_bytes += len(chunk)
                if total_bytes > settings.RECEIPT_MAX_UPLOAD_BYTES:
                    raise ReceiptUploadTooLarge(
                        "Receipt exceeds the configured upload limit."
                    )
                if len(header) < 16:
                    header.extend(chunk[: 16 - len(header)])
                digest.update(chunk)
                output.write(chunk)

        if total_bytes == 0:
            raise InvalidReceiptFile("Receipt file is empty.")
        if not _SIGNATURES[mime_type](bytes(header)):
            raise InvalidReceiptFile("File content does not match its media type.")

        os.replace(temporary_path, destination)
    except Exception:
        temporary_path.unlink(missing_ok=True)
        raise

    return StoredReceipt(
        file_name=file_name,
        relative_path=f"receipts/{file_name}",
        absolute_path=destination,
        mime_type=mime_type,
        file_hash=digest.hexdigest(),
    )


def remove_stored_receipt(stored: StoredReceipt) -> None:
    stored.absolute_path.unlink(missing_ok=True)
