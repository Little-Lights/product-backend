import os
import boto3
from botocore.config import Config
from botocore.exceptions import ClientError
from fastapi import UploadFile
import uuid
from dotenv import load_dotenv
import io
from PIL import Image
import tempfile
import subprocess
import re
import threading
import time

# Load environment variables
load_dotenv()

# Private Cloudflare R2 (S3-compatible). Credentials stay in the server environment.
R2_ACCESS_KEY_ID = os.getenv("R2_ACCESS_KEY_ID", "").strip()
R2_SECRET_ACCESS_KEY = os.getenv("R2_SECRET_ACCESS_KEY", "").strip()
R2_REGION = os.getenv("R2_REGION", "auto").strip() or "auto"
R2_BUCKET_NAME = os.getenv("R2_BUCKET_NAME", "").strip()
R2_ENDPOINT_URL = os.getenv("R2_ENDPOINT_URL", "").strip()
R2_ACCOUNT_ID = os.getenv("R2_ACCOUNT_ID", "").strip()

_endpoint_is_private = (
    R2_ENDPOINT_URL.startswith("https://")
    and "r2.dev" not in R2_ENDPOINT_URL
    and (not R2_ACCOUNT_ID or R2_ENDPOINT_URL.startswith(f"https://{R2_ACCOUNT_ID}."))
)
_key_shape_ok = len(R2_ACCESS_KEY_ID) == 32
if R2_ACCESS_KEY_ID and not _key_shape_ok:
    print("R2 access key length is invalid")
_credentials_present = bool(R2_ACCESS_KEY_ID and R2_SECRET_ACCESS_KEY and R2_BUCKET_NAME and _endpoint_is_private and _key_shape_ok)
_enabled_flag = os.getenv("R2_ENABLED")
if _enabled_flag is None:
    R2_ENABLED = _credentials_present
else:
    R2_ENABLED = _enabled_flag.lower() == "true" and _credentials_present

# Same name the history app checks, so callers can treat R2 as the S3 backend.
S3_ENABLED = R2_ENABLED
S3_BUCKET_NAME = R2_BUCKET_NAME

def _configured_ttl() -> int:
    raw = os.getenv("R2_PRESIGNED_URL_EXPIRY", "900").strip()
    try:
        value = int(raw)
    except ValueError:
        return 900
    if value < 1 or value > 900:
        return 900
    return value


GET_URL_TTL_SECONDS = _configured_ttl()
_REFRESH_LEEWAY_SECONDS = 60
_KEY_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._/-]*$")
_url_cache = {}
_url_lock = threading.Lock()

# Initialize the client only when private R2 settings are present.
s3_client = None
if R2_ENABLED:
    s3_client = boto3.client(
        "s3",
        endpoint_url=R2_ENDPOINT_URL,
        aws_access_key_id=R2_ACCESS_KEY_ID,
        aws_secret_access_key=R2_SECRET_ACCESS_KEY,
        region_name=R2_REGION,
        config=Config(
            signature_version="s3v4",
            s3={"addressing_style": "path"},
            request_checksum_calculation="when_required",
            response_checksum_validation="when_required",
        ),
    )


def _safe_object_key(object_key: str):
    if not isinstance(object_key, str):
        return None
    key = object_key.strip().lstrip("/")
    if not key or ".." in key or "\\" in key or "://" in key or "X-Amz-" in key:
        return None
    if not _KEY_RE.fullmatch(key):
        return None
    return key


async def compress_image(image_data: bytes, quality: int = 85, max_size: tuple = (1920, 1080)) -> bytes:
    """
    Compress an image using PIL

    Args:
        image_data: The original image data
        quality: JPEG compression quality (1-100)
        max_size: Maximum dimensions (width, height)

    Returns:
        Compressed image data
    """
    try:
        img = Image.open(io.BytesIO(image_data))

        # Convert RGBA to RGB if needed (JPEG doesn't support alpha channel)
        if img.mode == "RGBA":
            img = img.convert("RGB")

        # Resize if larger than max_size while maintaining aspect ratio
        if img.width > max_size[0] or img.height > max_size[1]:
            img.thumbnail(max_size, Image.Resampling.LANCZOS)

        # Save compressed image to bytes
        output = io.BytesIO()
        img.save(output, format="JPEG", quality=quality, optimize=True)

        return output.getvalue()
    except Exception as e:
        print(f"Error compressing image: {e}")
        return image_data  # Return original if compression fails


async def compress_video(video_data: bytes, crf: int = 28) -> bytes:
    """
    Compress a video using FFmpeg

    Args:
        video_data: The original video data
        crf: Constant Rate Factor (0-51, higher means more compression)

    Returns:
        Compressed video data or original if compression fails
    """
    input_path = None
    output_path = None
    try:
        # Create temporary files for input and output
        with tempfile.NamedTemporaryFile(delete=False, suffix=".mp4") as input_file:
            input_file.write(video_data)
            input_path = input_file.name

        output_path = input_path + "_compressed.mp4"

        # Run FFmpeg compression
        cmd = [
            "ffmpeg", "-i", input_path,
            "-c:v", "libx264", "-crf", str(crf),
            "-preset", "medium",
            "-c:a", "aac", "-b:a", "128k",
            output_path,
        ]

        result = subprocess.run(cmd, capture_output=True)

        if result.returncode != 0:
            print("FFmpeg error")
            os.unlink(input_path)
            return video_data

        # Read compressed video
        with open(output_path, "rb") as f:
            compressed_data = f.read()

        # Clean up temporary files
        os.unlink(input_path)
        os.unlink(output_path)

        return compressed_data
    except Exception as e:
        print(f"Error compressing video: {e}")
        try:
            if input_path:
                os.unlink(input_path)
            if output_path and os.path.exists(output_path):
                os.unlink(output_path)
        except Exception:
            pass
        return video_data  # Return original if compression fails


async def upload_file_to_s3(upload_file: UploadFile, directory: str, compress: bool = True) -> str:
    """
    Upload a file to the private R2 bucket and return its permanent object key.

    The key is what PostgreSQL should store. A presigned URL is not stored.
    """
    if not R2_ENABLED or not s3_client:
        return None

    if not upload_file:
        return None

    # Generate a unique filename to prevent collisions
    file_extension = os.path.splitext(upload_file.filename or "")[1].lower()
    unique_filename = f"{uuid.uuid4()}{file_extension}"

    # Create the full object key with directory prefix
    object_key = _safe_object_key(f"{directory}/{unique_filename}")
    if not object_key:
        return None

    try:
        # Read file content
        file_content = await upload_file.read()

        # Compress if needed
        if compress:
            if directory == "images" and file_extension in [".jpg", ".jpeg", ".png", ".webp"]:
                file_content = await compress_image(file_content)
                content_type = "image/jpeg"
            elif directory == "videos" and file_extension in [".mp4", ".mov", ".avi", ".mkv"]:
                file_content = await compress_video(file_content)
                content_type = upload_file.content_type
            else:
                content_type = upload_file.content_type
        else:
            content_type = upload_file.content_type

        # Upload the file. No public ACL; the bucket stays private.
        s3_client.put_object(
            Bucket=R2_BUCKET_NAME,
            Key=object_key,
            Body=file_content,
            ContentType=content_type or "application/octet-stream",
        )

        # Reset file cursor for potential further use
        await upload_file.seek(0)

        return object_key

    except ClientError as e:
        code = e.response.get("Error", {}).get("Code", "unknown") if isinstance(e.response, dict) else "unknown"
        print(f"Error uploading to R2: {code}")
        return None


async def upload_image_to_s3(image: UploadFile, compress: bool = True) -> str:
    """Upload an image to R2 and return its object key"""
    if not image:
        return None
    return await upload_file_to_s3(image, "images", compress)


async def upload_video_to_s3(video: UploadFile, compress: bool = True) -> str:
    """Upload a video to R2 and return its object key"""
    if not video:
        return None
    return await upload_file_to_s3(video, "videos", compress)


async def upload_attachment_to_s3(upload_file: UploadFile, directory: str = "files") -> str:
    """Upload a PDF, audio file, or other attachment and return its object key."""
    if not upload_file:
        return None
    if directory not in {"files", "audio", "documents"}:
        return None
    return await upload_file_to_s3(upload_file, directory, compress=False)


def delete_file_from_s3(stored_value: str) -> bool:
    """Delete a private object. stored_value is the object key saved in PostgreSQL."""
    if not R2_ENABLED or not s3_client:
        return False

    object_key = _safe_object_key(stored_value)
    if not object_key:
        return False

    try:
        s3_client.delete_object(
            Bucket=R2_BUCKET_NAME,
            Key=object_key,
        )
        with _url_lock:
            _url_cache.pop(object_key, None)
        return True
    except ClientError as e:
        code = e.response.get("Error", {}).get("Code", "unknown") if isinstance(e.response, dict) else "unknown"
        print(f"Error deleting from R2: {code}")

    return False


def get_presigned_url(object_key: str, expires_in: int = GET_URL_TTL_SECONDS) -> str:
    """
    Sign a temporary GET URL for a stored object key.

    The URL is a bearer credential. Default life is 15 minutes. A cached URL
    is signed again when under a minute remains. Call this only after the
    route has checked authentication and resource ownership. Never store it.
    """
    if not R2_ENABLED or not s3_client:
        return None

    key = _safe_object_key(object_key)
    if not key:
        return None

    if not isinstance(expires_in, int) or isinstance(expires_in, bool):
        return None
    if expires_in < 1 or expires_in > GET_URL_TTL_SECONDS:
        return None

    if expires_in != GET_URL_TTL_SECONDS:
        return _sign_get(key, expires_in)

    now = time.monotonic()
    with _url_lock:
        cached = _url_cache.get(key)
        if cached and cached[1] - now > _REFRESH_LEEWAY_SECONDS:
            return cached[0]
        url = _sign_get(key, GET_URL_TTL_SECONDS)
        if url:
            _url_cache[key] = (url, now + GET_URL_TTL_SECONDS)
        return url


def _sign_get(object_key: str, expires_in: int) -> str:
    try:
        return s3_client.generate_presigned_url(
            "get_object",
            Params={"Bucket": R2_BUCKET_NAME, "Key": object_key},
            ExpiresIn=expires_in,
            HttpMethod="GET",
        )
    except ClientError as e:
        code = e.response.get("Error", {}).get("Code", "unknown") if isinstance(e.response, dict) else "unknown"
        print(f"Error signing R2 URL: {code}")
        return None


def upload_local_file_to_s3(file_path, directory="images", compress: bool = True) -> str:
    """
    Upload a local file to R2 and return the object key.

    Args:
        file_path: Path to the local file
        directory: Directory prefix within the bucket (default: "images")
        compress: Whether to compress the file before uploading

    Returns:
        Object key if successful
    """
    if not R2_ENABLED or not s3_client:
        raise RuntimeError("R2 is not configured")

    if not os.path.exists(file_path):
        raise RuntimeError(f"File not found: {file_path}")

    try:
        # Generate a unique filename
        filename = os.path.basename(file_path)
        file_extension = os.path.splitext(filename)[1].lower()
        unique_filename = f"{uuid.uuid4()}{file_extension}"

        # Create the full object key with directory prefix
        object_key = _safe_object_key(f"{directory}/{unique_filename}")
        if not object_key:
            raise RuntimeError("Could not build a safe R2 object key")

        # Read and potentially compress the file
        with open(file_path, "rb") as file_obj:
            file_data = file_obj.read()

        if compress:
            if directory == "images" and file_extension in [".jpg", ".jpeg", ".png", ".webp"]:
                img = Image.open(io.BytesIO(file_data))
                if img.mode == "RGBA":
                    img = img.convert("RGB")
                if img.width > 1920 or img.height > 1080:
                    img.thumbnail((1920, 1080), Image.Resampling.LANCZOS)
                output = io.BytesIO()
                img.save(output, format="JPEG", quality=85, optimize=True)
                file_data = output.getvalue()
                content_type = "image/jpeg"
            elif directory == "videos" and file_extension in [".mp4", ".mov", ".avi", ".mkv"]:
                with tempfile.NamedTemporaryFile(delete=False, suffix=file_extension) as input_file:
                    input_file.write(file_data)
                    input_path = input_file.name

                output_path = input_path + "_compressed.mp4"

                cmd = [
                    "ffmpeg", "-i", input_path,
                    "-c:v", "libx264", "-crf", "28",
                    "-preset", "medium",
                    "-c:a", "aac", "-b:a", "128k",
                    output_path,
                ]

                result = subprocess.run(cmd, capture_output=True)

                if result.returncode == 0:
                    with open(output_path, "rb") as f:
                        file_data = f.read()
                    content_type = "video/mp4"
                else:
                    print("FFmpeg error")
                    content_type = "application/octet-stream"

                try:
                    os.unlink(input_path)
                    if os.path.exists(output_path):
                        os.unlink(output_path)
                except Exception as e:
                    print(f"Error cleaning up temp files: {e}")
            else:
                content_type = "image/png" if directory == "images" else "application/octet-stream"
        else:
            if file_extension in [".jpg", ".jpeg"]:
                content_type = "image/jpeg"
            elif file_extension == ".png":
                content_type = "image/png"
            elif file_extension == ".webp":
                content_type = "image/webp"
            elif file_extension == ".mp4":
                content_type = "video/mp4"
            else:
                content_type = "application/octet-stream"

        s3_client.put_object(
            Bucket=R2_BUCKET_NAME,
            Key=object_key,
            Body=file_data,
            ContentType=content_type,
        )

        return object_key

    except Exception as e:
        print(f"Error uploading to R2: {type(e).__name__}")
        raise RuntimeError("Could not upload the file to R2") from e
