"""The designed Little Lights emails (email_templates/): HTML plus a plain-text twin and a subject.

Every {{placeholder}} must be given a value, or rendering raises, so an email can never go
out with a hole in it. Values are HTML-escaped in the HTML part and left as they are in the
subject and the text part. Expiry wording comes from the same constants the routes use.
"""
import html
import os
import re
from datetime import timedelta
from pathlib import Path
from typing import Dict, Optional, Tuple

import utils.expiry as expiry
import utils.invites as invites

TEMPLATE_DIR = Path(__file__).resolve().parent.parent / "email_templates"
_PLACEHOLDER = re.compile(r"\{\{(\w+)\}\}")

# What the app shows for each role. Keys are RoleType names.
ROLE_LABELS: Dict[str, str] = {
    "PARENT": "Parent",
    "GUARDIAN": "Guardian",
    "FAMILY": "Family",
    "CARER": "Carer",
    "EXTERNAL_ACCESS": "Visitor with limited access",
    "THERAPIST": "Therapist",
    "SCHOOL": "School",
}
# Links open the app through its own scheme until a web domain is chosen (see invite_link).
DEFAULT_LINK_BASE = "littlelights:/"


def _fill(template: str, values: Dict[str, str], escape: bool) -> str:
    def sub(match: "re.Match[str]") -> str:
        key = match.group(1)
        if key not in values:
            raise KeyError(f"Missing email value: {key}")
        value = str(values[key])
        return html.escape(value, quote=True) if escape else value

    return _PLACEHOLDER.sub(sub, template)


def render_email(name: str, values: Dict[str, str]) -> Tuple[str, str, str]:
    """Return (subject, html, text)."""
    subject = _fill((TEMPLATE_DIR / f"{name}.subject.txt").read_text("utf-8").strip(), values, escape=False)
    subject = " ".join(subject.split())  # a header can't hold a line break
    body_html = _fill((TEMPLATE_DIR / f"{name}.html").read_text("utf-8"), values, escape=True)
    body_text = _fill((TEMPLATE_DIR / f"{name}.txt").read_text("utf-8"), values, escape=False)
    return subject, body_html, body_text


def human_duration(value: timedelta) -> str:
    """24 hours, 1 hour, 3 days, 10 minutes."""
    seconds = int(value.total_seconds())
    if seconds % 86400 == 0 and seconds >= 2 * 86400:
        count, unit = seconds // 86400, "day"
    elif seconds % 3600 == 0:
        count, unit = seconds // 3600, "hour"
    else:
        count, unit = max(1, seconds // 60), "minute"
    return f"{count} {unit}" + ("" if count == 1 else "s")


def invite_expires_in() -> str:
    return human_duration(invites.INVITE_TTL)


def code_expires_minutes() -> str:
    return str(max(1, int(expiry.CODE_TTL.total_seconds() // 60)))


def invite_link(code: str, base: Optional[str] = None) -> str:
    """Absolute link to the invite. INVITE_LINK_BASE_URL from .env (https://host) when set;
    until then littlelights://i/<code>, which the app opens through its own scheme."""
    chosen = (base if base is not None else os.getenv("INVITE_LINK_BASE_URL") or "").strip().rstrip("/")
    if not chosen:
        chosen = DEFAULT_LINK_BASE
    return f"{chosen}/i/{code}"


def role_label(role: object) -> str:
    name = getattr(role, "name", None) or str(role or "")
    return ROLE_LABELS.get(name.upper(), "Guardian")
