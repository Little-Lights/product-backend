import os
import shutil
import uuid
from fastapi import UploadFile
from pathlib import Path
from dotenv import load_dotenv
from .s3_handler import (
    upload_image_to_s3,
    upload_video_to_s3,
    upload_attachment_to_s3,
    delete_file_from_s3,
    get_presigned_url,
    GET_URL_TTL_SECONDS,
    R2_ENABLED,
)

# Load environment variables
load_dotenv()

# Create media directories if they don't exist
MEDIA_ROOT = Path("media")
IMAGES_DIR = MEDIA_ROOT / "images"
VIDEOS_DIR = MEDIA_ROOT / "videos"
AUDIO_DIR = MEDIA_ROOT / "audio"
FILES_DIR = MEDIA_ROOT / "files"

# Create directories if they don't exist
IMAGES_DIR.mkdir(parents=True, exist_ok=True)
VIDEOS_DIR.mkdir(parents=True, exist_ok=True)
AUDIO_DIR.mkdir(parents=True, exist_ok=True)
FILES_DIR.mkdir(parents=True, exist_ok=True)

_LOCAL_DIRS = {
    "images": IMAGES_DIR,
    "videos": VIDEOS_DIR,
    "audio": AUDIO_DIR,
    "files": FILES_DIR,
    "documents": FILES_DIR,
}


async def save_upload_file(upload_file: UploadFile, directory: Path) -> str:
    """
    Save an uploaded file to the specified directory and return the file path.

    Args:
        upload_file: The uploaded file
        directory: The directory to save the file in

    Returns:
        The relative path to the saved file
    """
    if not upload_file:
        return None

    # Generate a unique filename to prevent collisions
    file_extension = os.path.splitext(upload_file.filename or "")[1]
    unique_filename = f"{uuid.uuid4()}{file_extension}"

    # Create the full file path
    file_path = directory / unique_filename

    # Save the file
    with open(file_path, "wb") as buffer:
        shutil.copyfileobj(upload_file.file, buffer)

    # Return the relative path from the media root
    return str(file_path.relative_to(MEDIA_ROOT.parent))


async def save_image(image: UploadFile) -> str:
    """Save an uploaded image and return its path or R2 object key"""
    if not image:
        return None

    # Try R2 upload first if enabled
    if R2_ENABLED:
        object_key = await upload_image_to_s3(image)
        if object_key:
            return object_key

    # Fall back to local storage
    return await save_upload_file(image, IMAGES_DIR)


async def save_video(video: UploadFile) -> str:
    """Save an uploaded video and return its path or R2 object key"""
    if not video:
        return None

    if R2_ENABLED:
        object_key = await upload_video_to_s3(video)
        if object_key:
            return object_key

    return await save_upload_file(video, VIDEOS_DIR)


async def save_attachment(upload_file: UploadFile, directory: str = "files") -> str:
    """Save a PDF, audio file, or other attachment and return its path or R2 object key."""
    if not upload_file:
        return None

    local_dir = _LOCAL_DIRS.get(directory)
    if local_dir is None:
        return None

    if R2_ENABLED:
        object_key = await upload_attachment_to_s3(upload_file, directory)
        if object_key:
            return object_key

    return await save_upload_file(upload_file, local_dir)


def delete_file(file_path: str) -> bool:
    """Delete a local file or a private R2 object key."""
    if not file_path:
        return False

    # Local media, including the default avatar, stays on disk.
    if file_path.startswith("media/") or file_path.startswith("/media/"):
        full_path = Path(file_path)
        if full_path.exists() and full_path.is_file():
            os.remove(full_path)
            return True
        return False

    # Object keys stored from R2 uploads.
    if R2_ENABLED:
        return delete_file_from_s3(file_path)

    full_path = Path(file_path)
    if full_path.exists() and full_path.is_file():
        os.remove(full_path)
        return True
    return False


def get_file_url(stored_path: str, expires_in: int = None) -> str:
    """
    Return a client-usable location for a value stored on a model.

    Local paths such as media/images/default.jpeg are returned unchanged.
    An R2 object key becomes a presigned GET URL that lasts 15 minutes and
    is refreshed when it is close to expiry. That URL is a bearer credential:
    call this only after authentication and ownership checks, and do not
    write it back to PostgreSQL.
    """
    if not stored_path:
        return None

    if stored_path.startswith("media/") or stored_path.startswith("/media/"):
        return stored_path

    if expires_in is None:
        expires_in = GET_URL_TTL_SECONDS
    return get_presigned_url(stored_path, expires_in)
