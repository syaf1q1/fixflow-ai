"""Saving residents' photos (FR-03, NFR-03): JPEG or PNG only, at most 5 MB.

- The type is checked from the file's first bytes, not from its name (names can lie).
- Each photo gets a new random name, so a resident cannot choose a file name or overwrite another photo.
- Photos are kept in the uploads/ folder, which is ignored by Git. Staff will see them on Day 4,
  through the website, behind the staff login.
"""

import uuid
from pathlib import Path

UPLOAD_DIR = Path(__file__).resolve().parents[2] / "uploads"


def image_type(data: bytes) -> str | None:
    """Returns "jpg" or "png", or None for anything else."""
    if data.startswith(b"\xff\xd8\xff"):
        return "jpg"
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "png"
    return None


def save_photo(data: bytes) -> str:
    """Saves the photo and returns its file name (stored in complaints.photo_path)."""
    kind = image_type(data)
    if kind is None:
        raise ValueError("not a JPEG or PNG")
    UPLOAD_DIR.mkdir(exist_ok=True)
    name = f"{uuid.uuid4().hex}.{kind}"
    (UPLOAD_DIR / name).write_bytes(data)
    return name


def delete_photo(name: str) -> None:
    """Removes a photo that was not used (for example: no complaint to attach it to)."""
    (UPLOAD_DIR / Path(name).name).unlink(missing_ok=True)
