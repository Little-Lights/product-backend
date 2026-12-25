import os
import time
import uuid
from pathlib import Path

import requests
from dotenv import load_dotenv

load_dotenv()

HIGGSFIELD_IMAGE = "https://api.higgsfield.ai/higgsfield-ai/soul/v2/standard"
HIGGSFIELD_VIDEO = "https://api.higgsfield.ai/alibaba/wan-3.0/text-to-video"


def raw_image_prompt(prompt: str) -> str:
    text = " ".join((prompt or "").split())
    return (
        f"{text.rstrip('.')}."
        " No text, no letters, no numbers, no logo, no watermark, no border."
    )


def _higgsfield_pair() -> tuple:
    key_id = (os.getenv("HF_API_KEY_ID") or "").strip()
    secret = (os.getenv("HF_API_KEY_SECRET") or "").strip()
    combined = (os.getenv("HF_KEY") or "").strip()
    if (not key_id or not secret) and ":" in combined:
        key_id, secret = combined.split(":", 1)
        key_id, secret = key_id.strip(), secret.strip()
    return key_id, secret


def _higgsfield_auth() -> str:
    key_id, secret = _higgsfield_pair()
    if not key_id or not secret:
        raise RuntimeError("HF_KEY must be set as key_id:key_secret")
    return f"Key {key_id}:{secret}"


def _missing_env() -> list:
    missing = []
    if not (os.getenv("OPENAI_API_KEY") or "").strip():
        missing.append("OPENAI_API_KEY")
    key_id, secret = _higgsfield_pair()
    if not key_id or not secret:
        missing.append("HF_KEY")
    return missing


def _api_error(response: requests.Response, label: str) -> None:
    if response.ok:
        return
    detail = response.text[:400]
    try:
        body = response.json()
        detail = body.get("detail", body)
    except ValueError:
        pass
    raise RuntimeError(f"{label} failed ({response.status_code}): {detail}")


def higgsfield_image(prompt: str, dest: Path, aspect_ratio: str = "1:1", should_stop=None) -> None:
    auth = _higgsfield_auth()
    response = requests.post(
        HIGGSFIELD_IMAGE,
        headers={
            "Authorization": auth,
            "Content-Type": "application/json",
            "Idempotency-Key": str(uuid.uuid4()),
        },
        json={
            "prompt": raw_image_prompt(prompt),
            "aspect_ratio": aspect_ratio,
            "resolution": "1080p",
            "enhance_prompt": False,
            "batch_size": 1,
        },
        timeout=60,
    )
    _api_error(response, "Higgsfield")
    status_url = response.json().get("status_url")
    if not status_url:
        raise RuntimeError("Higgsfield did not return a status URL")
    for _ in range(90):
        if should_stop and should_stop():
            raise RuntimeError("Lesson generation was cancelled")
        time.sleep(2)
        check = requests.get(status_url, headers={"Authorization": auth}, timeout=30)
        _api_error(check, "Higgsfield")
        body = check.json()
        status = body.get("status")
        if status == "completed":
            images = body.get("images") or []
            if not images or not images[0].get("url"):
                raise RuntimeError("Higgsfield finished without an image")
            image = requests.get(images[0]["url"], timeout=60)
            _api_error(image, "Higgsfield download")
            dest.write_bytes(image.content)
            return
        if status in ("failed", "nsfw", "canceled"):
            raise RuntimeError(body.get("error") or f"Higgsfield image {status}")
    raise TimeoutError("Higgsfield image timed out")


def higgsfield_video(prompt: str, dest: Path, duration: int, should_stop=None) -> None:
    auth = _higgsfield_auth()
    response = requests.post(
        HIGGSFIELD_VIDEO,
        headers={
            "Authorization": auth,
            "Content-Type": "application/json",
            "Idempotency-Key": str(uuid.uuid4()),
        },
        json={
            "prompt": prompt,
            "duration": duration,
            "resolution": "480p",
            "aspect_ratio": "16:9",
            "generate_audio": True,
            "enable_thinking": False,
        },
        timeout=60,
    )
    _api_error(response, "Higgsfield")
    status_url = response.json().get("status_url")
    if not status_url:
        raise RuntimeError("Higgsfield did not return a status URL")
    for _ in range(400):
        if should_stop and should_stop():
            raise RuntimeError("Lesson generation was cancelled")
        time.sleep(3)
        check = requests.get(status_url, headers={"Authorization": auth}, timeout=30)
        _api_error(check, "Higgsfield")
        body = check.json()
        status = body.get("status")
        if status == "completed":
            video = body.get("video") or {}
            if not video.get("url"):
                raise RuntimeError("Higgsfield finished without a video")
            clip = requests.get(video["url"], timeout=120)
            _api_error(clip, "Higgsfield download")
            dest.write_bytes(clip.content)
            return
        if status in ("failed", "nsfw", "canceled"):
            raise RuntimeError(body.get("error") or f"Higgsfield video {status}")
    raise TimeoutError("Higgsfield video timed out")
