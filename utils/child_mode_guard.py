"""While child mode is on, the session can only reach the child's own screens.

Child mode is a flag in main's signed session cookie (set by POST
/api/auth/child-mode). This middleware runs inside SessionMiddleware and
refuses every /api request that is not on the allow list below with 403
{"code": "child_mode"}. Leaving needs the PIN (POST /api/auth/child-mode/exit,
or /child-pin/verify, or the email-code reset).
"""
import json
import re
from urllib.parse import parse_qs
from typing import Any, Callable, List, Tuple

from starlette.types import ASGIApp, Message, Receive, Scope, Send

from utils.child_pin import SESSION_KEY

BLOCKED_BODY = json.dumps(
    {"detail": "Child mode is on. A grown-up needs to type the PIN first.", "code": "child_mode"}
).encode("utf-8")

# Always allowed in child mode: see the state, unlock, or reset a forgotten PIN.
# Sign-up and log-in are not child-mode screens. A leftover flag on this device
# must not block sending or checking the email code.
OPEN: List[Tuple[str, str]] = [
    ("POST", r"/api/auth/email/start"),
    ("POST", r"/api/auth/email/verify"),
    ("POST", r"/api/auth/login"),
    ("POST", r"/api/auth/create-user"),
    ("GET", r"/api/auth/child-mode"),
    ("POST", r"/api/auth/child-mode/exit"),
    ("GET", r"/api/auth/child-pin"),
    ("POST", r"/api/auth/child-pin/verify"),
    ("POST", r"/api/auth/child-pin/forgot/start"),
    ("POST", r"/api/auth/child-pin/forgot/verify"),
    ("POST", r"/api/auth/child-pin/forgot/reset"),
    # Lessons and games content (read only).
    ("GET", r"/api/learning/categories(/\d+)?"),
    ("GET", r"/api/learning/skills(/\d+)?"),
    ("GET", r"/api/learning/steps/\d+"),
    ("GET", r"/api/game/skill/\d+"),
    ("GET", r"/api/game/questions/\d+/hint"),
    # Pip's shop catalogue (read only).
    ("GET", r"/api/coins/shop"),
]
# Allowed only for the child in child mode ({child} is that child's id).
FOR_CHILD: List[Tuple[str, str]] = [
    ("GET", r"/api/child/{child}"),
    ("GET", r"/api/learning/children/{child}/schedule"),
    ("GET", r"/api/game/attempts/{child}"),
    # The routine steps the child follows (Add sheet routines, read only).
    ("GET", r"/api/routine/children/{child}"),
    # My day, the jar, rewards, treats, Pip's room, cheers; picking a goal or what Pip wears.
    ("GET", r"/api/routine/children/{child}/day"),
    ("GET", r"/api/coins/children/{child}/(jar|rewards|treats|items)"),
    ("PATCH", r"/api/coins/children/{child}/prefs"),
    ("GET", r"/api/cheers/children/{child}"),
    ("GET", r"/api/game/children/{child}/results"),
    # Pip calm cards (read only).
    ("GET", r"/api/care/children/{child}/calm-plan/pip"),
]
# Allowed when every child_id in the query string is the active child (or there is none).
FOR_CHILD_QUERY: List[Tuple[str, str]] = [
    ("GET", r"/api/learning/library"),
    ("GET", r"/api/learning/categories/summary"),
    ("GET", r"/api/game/skill/\d+/play"),
]
# Allowed when the JSON body's child_id is the active child.
FOR_CHILD_BODY: List[Tuple[str, str]] = [
    ("POST", r"/api/game/submit"),
    ("POST", r"/api/game/play/submit"),
    ("POST", r"/api/game/mini/submit"),
    ("POST", r"/api/game/mini/hint"),
    ("POST", r"/api/game/mini/point"),
    ("POST", r"/api/game/questions/\d+/hint/use"),
    ("POST", r"/api/game/questions/\d+/check"),
    # Marking a routine done, asking for coins, hold-to-approve, shop, treats, opening a cheer.
    ("POST", r"/api/routine/occurrences"),
    ("POST", r"/api/coins/requests"),
    ("POST", r"/api/coins/requests/[0-9a-fA-F-]{36}/decide"),
    ("POST", r"/api/coins/shop/buy"),
    ("POST", r"/api/coins/treats"),
    ("POST", r"/api/cheers/\d+/seen"),
]


def _matches(rules: List[Tuple[str, str]], method: str, path: str) -> bool:
    return any(method == allowed and re.fullmatch(pattern, path) for allowed, pattern in rules)


def _query_child_ok(query_string: bytes, child_id: int) -> bool:
    values = parse_qs(query_string.decode("latin-1")).get("child_id", [])
    return all(value.strip() == str(child_id) for value in values)


def is_allowed(method: str, path: str, child_id: int) -> bool:
    for allowed_method, pattern in OPEN:
        if method == allowed_method and re.fullmatch(pattern, path):
            return True
    for allowed_method, pattern in FOR_CHILD:
        if method == allowed_method and re.fullmatch(pattern.replace("{child}", str(child_id)), path):
            return True
    return False


class ChildModeGuard:
    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or not scope["path"].startswith("/api/"):
            await self.app(scope, receive, send)
            return
        session = scope.get("session") or {}
        mode = session.get(SESSION_KEY) if isinstance(session, dict) else None
        if not isinstance(mode, dict) or scope["method"] == "OPTIONS":
            await self.app(scope, receive, send)
            return
        child_id = int(mode.get("child_id") or 0)
        method, path = scope["method"], scope["path"].rstrip("/") or "/"
        if is_allowed(method, path, child_id):
            await self.app(scope, receive, send)
            return
        if _matches(FOR_CHILD_QUERY, method, path) and _query_child_ok(scope.get("query_string", b""), child_id):
            await self.app(scope, receive, send)
            return
        if _matches(FOR_CHILD_BODY, method, path):
            body, replay = await _read_body(receive)
            if _submit_child(body) == child_id:
                await self.app(scope, replay, send)
                return
        await _refuse(send)


async def _read_body(receive: Receive) -> Tuple[bytes, Callable[[], Any]]:
    chunks = []
    more = True
    while more:
        message = await receive()
        chunks.append(message.get("body", b""))
        more = message.get("more_body", False)
    body = b"".join(chunks)
    sent = False

    async def replay() -> Message:
        nonlocal sent
        if not sent:
            sent = True
            return {"type": "http.request", "body": body, "more_body": False}
        return await receive()

    return body, replay


def _submit_child(body: bytes) -> int:
    try:
        data = json.loads(body or b"{}")
        return int(data.get("child_id"))
    except (ValueError, TypeError, AttributeError):
        return -1


async def _refuse(send: Send) -> None:
    await send({
        "type": "http.response.start",
        "status": 403,
        "headers": [(b"content-type", b"application/json"), (b"content-length", str(len(BLOCKED_BODY)).encode())],
    })
    await send({"type": "http.response.body", "body": BLOCKED_BODY})
