"""Profile photos: check the file, make a square JPEG with no EXIF, then save it with main's save_image.

The circle crop happens in the app. HEIC is refused with a clear message because
Pillow here cannot read it (pillow-heif is not installed); the app sends JPEG.
"""
import io
from typing import Optional

from fastapi import UploadFile
from PIL import Image, ImageOps
from starlette.datastructures import Headers

from utils.file_handler import save_image

MAX_PHOTO_BYTES = 8 * 1024 * 1024
MAX_PHOTO_PIXELS = 40_000_000
PHOTO_SIDE = 1024


class PhotoError(Exception):
    def __init__(self, status_code: int, code: str, detail: str) -> None:
        super().__init__(detail)
        self.status_code = status_code
        self.code = code
        self.detail = detail


def sniff_image(data: bytes) -> Optional[str]:
    if data[:3] == b"\xff\xd8\xff":
        return "jpeg"
    if data[:8] == b"\x89PNG\r\n\x1a\n":
        return "png"
    if len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "webp"
    if len(data) >= 12 and data[4:8] == b"ftyp" and data[8:12] in (
        b"heic", b"heix", b"heif", b"mif1", b"msf1", b"hevc", b"hevx",
    ):
        return "heic"
    return None


def square_jpeg(data: bytes) -> bytes:
    Image.MAX_IMAGE_PIXELS = MAX_PHOTO_PIXELS
    try:
        with Image.open(io.BytesIO(data)) as opened:
            opened.load()
            img = ImageOps.exif_transpose(opened) or opened
            if img.mode in ("RGBA", "LA", "P"):
                rgba = img.convert("RGBA")
                flat = Image.new("RGB", rgba.size, (255, 255, 255))
                flat.paste(rgba, mask=rgba.split()[-1])
                img = flat
            else:
                img = img.convert("RGB")
            side = min(img.width, img.height)
            left = (img.width - side) // 2
            top = (img.height - side) // 2
            img = img.crop((left, top, left + side, top + side))
            if side > PHOTO_SIDE:
                img = img.resize((PHOTO_SIDE, PHOTO_SIDE), Image.Resampling.LANCZOS)
            out = io.BytesIO()
            # No exif= argument, so camera data and GPS location are not written.
            img.save(out, format="JPEG", quality=88, optimize=True)
            return out.getvalue()
    except Exception as exc:
        raise PhotoError(400, "photo_unreadable", "We couldn't open that photo. Please try another one.") from exc


async def store_photo(upload: UploadFile) -> str:
    """Return the stored path or R2 key of a checked, square, EXIF-free JPEG."""
    data = await upload.read(MAX_PHOTO_BYTES + 1)
    if not data:
        raise PhotoError(400, "photo_empty", "That file is empty.")
    if len(data) > MAX_PHOTO_BYTES:
        raise PhotoError(413, "photo_too_large", "That photo is too big. The limit is 8 MB.")
    kind = sniff_image(data)
    if kind == "heic":
        raise PhotoError(
            415, "photo_type_not_supported", "HEIC photos can't be read here yet. Please send a JPEG, PNG or WebP."
        )
    if kind is None:
        raise PhotoError(415, "photo_type_not_allowed", "Please choose a JPEG, PNG or WebP photo.")
    square = square_jpeg(data)
    upload_file = UploadFile(
        file=io.BytesIO(square), filename="photo.jpg", headers=Headers({"content-type": "image/jpeg"})
    )
    stored = await save_image(upload_file)
    if not stored:
        raise PhotoError(500, "save_failed", "Could not save that. Please try again.")
    # Local saves on Windows come back as media\images\x.jpg; keep the media/ form main expects.
    return stored.replace("\\", "/") if stored.startswith("media\\") else stored
