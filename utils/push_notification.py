"""Expo push tokens and sending.

is_expo_token checks the token shape the app registers.
send_expo_push posts a batch to Expo and returns one ticket per message.
If EXPO_ACCESS_TOKEN is set, it is sent as a Bearer token.
"""
import os
import re
from typing import Any, Dict, List

import requests

EXPO_PUSH_URL = "https://exp.host/--/api/v2/push/send"
_TOKEN = re.compile(r"^ExponentPushToken\[[A-Za-z0-9_-]+\]$")


def is_expo_token(token: Any) -> bool:
    return isinstance(token, str) and bool(_TOKEN.match(token))


def send_expo_push(messages: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    if not messages:
        return []
    headers = {"Accept": "application/json", "Content-Type": "application/json"}
    access = (os.getenv("EXPO_ACCESS_TOKEN") or "").strip()
    if access:
        headers["Authorization"] = f"Bearer {access}"
    response = requests.post(
        EXPO_PUSH_URL,
        json=messages,
        headers=headers,
        timeout=15,
    )
    response.raise_for_status()
    data = response.json().get("data") or []
    if isinstance(data, dict):
        return [data]
    return list(data)
