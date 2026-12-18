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


# FR-52: voice notes and videos, kept with the ticket so staff can play them. Same rules as photos: the type comes from
# the file's first bytes, a new random name, in uploads/ (not in Git), only served behind the staff login.
MEDIA_TYPES = {"ogg": "audio/ogg", "mp3": "audio/mpeg", "m4a": "audio/mp4", "mp4": "video/mp4", "mov": "video/quicktime",
               "webm": "audio/webm", "wav": "audio/wav"}


def media_type(data: bytes, kind: str) -> str | None:
    """"ogg", "webm", "wav", "mp3", "m4a", "mp4" or "mov" from the first bytes, or None for anything else."""
    if data.startswith(b"OggS"):
        return "ogg"
    if data[:4] == b"RIFF" and data[8:12] == b"WAVE":  # a recorder app or Windows voice file uploaded to Test Telegram
        return "wav"
    if data.startswith(b"\x1aE\xdf\xa3"):  # WebM: what a browser records (the Test Telegram page, FR-53)
        return "webm"
    if data.startswith(b"ID3") or data[:2] in (b"\xff\xfb", b"\xff\xf3", b"\xff\xf2"):
        return "mp3"
    if data[4:8] == b"ftyp":  # MP4 family: the brand says QuickTime, else MP4 (sound only: M4A)
        if data[8:10] == b"qt":
            return "mov"
        return "mp4" if kind == "video" else "m4a"
    return None


def save_media(data: bytes, kind: str) -> str | None:
    """Saves a voice note or video and returns its file name (complaints.media_path), or None if the type is unknown."""
    ending = media_type(data, kind)
    if ending is None:
        return None
    UPLOAD_DIR.mkdir(exist_ok=True)
    name = f"{uuid.uuid4().hex}.{ending}"
    (UPLOAD_DIR / name).write_bytes(data)
    return name
