"""The designed Little Lights emails (email_templates/): HTML plus a plain-text twin and a subject.

Every {{placeholder}} must be given a value, or rendering raises, so an email can never go
out with a hole in it. Values are HTML-escaped in the HTML part and left as they are in the
subject and the text part. Expiry wording comes from the same constants the routes use.
The shared layout adds the real Little Lights logo, header, and footer.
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
LAYOUT_PATH = TEMPLATE_DIR / "layout.html"
LOGO_PATH = TEMPLATE_DIR / "logo.png"
LOGO_CID = "little-lights-logo"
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

PREHEADERS: Dict[str, str] = {
    "sign-in-code": "Your code is {{code}}. It works for {{expires_minutes}} minutes.",
    "invitation": "{{inviter_name}} invited you to join {{child_first_name}} as {{role_label}}. It works for {{expires_in}}.",
    "invite-request": "{{requester_name}} asked for an invite. Nothing has been shared.",
    "notification": "{{title}}",
    "pin-reset": "Your PIN reset code is {{code}}. It works for {{expires_minutes}} minutes.",
    "account-deletion": "Your Little Lights account is scheduled to be deleted on {{delete_on}}.",
    "password-reset": "Your password reset code is {{code}}. It works for {{expires_minutes}} minutes.",
}
FOOTERS: Dict[str, str] = {
    "sign-in-code": "You got this email because {{to_email}} was entered on the Little Lights sign-in screen.",
    "invitation": "You got this email because {{inviter_name}} sent an invite to {{to_email}}.",
    "invite-request": "You got this email because {{requester_email}} asked to join the family on your Little Lights account, {{to_email}}.",
    "notification": "You got this email because {{to_email}} has Little Lights email alerts turned on.",
    "pin-reset": "You got this email because {{to_email}} asked to reset a child-mode PIN.",
    "account-deletion": "You got this email because a deletion was requested for {{to_email}}.",
    "password-reset": "You got this email because a password reset was requested for {{to_email}}.",
}


def _fill(template: str, values: Dict[str, str], escape: bool) -> str:
    def sub(match: "re.Match[str]") -> str:
        key = match.group(1)
        if key not in values:
            raise KeyError(f"Missing email value: {key}")
        value = str(values[key])
        return html.escape(value, quote=True) if escape else value

    return _PLACEHOLDER.sub(sub, template)


def _wrap_html(name: str, inner_html: str, values: Dict[str, str], subject: str) -> str:
    layout = LAYOUT_PATH.read_text("utf-8")
    preheader = _fill(PREHEADERS.get(name, subject), values, escape=False)
    footer = _fill(FOOTERS.get(name, "Sent by Little Lights."), values, escape=False)
    filled_layout = _fill(
        layout.replace("{{content}}", "___EMAIL_CONTENT___"),
        {
            **values,
            "title": subject,
            "preheader": preheader,
            "footer_reason": footer,
        },
        escape=True,
    )
    return filled_layout.replace("___EMAIL_CONTENT___", inner_html)


def render_email(name: str, values: Dict[str, str]) -> Tuple[str, str, str]:
    """Return (subject, html, text)."""
    subject = _fill((TEMPLATE_DIR / f"{name}.subject.txt").read_text("utf-8").strip(), values, escape=False)
    subject = " ".join(subject.split())  # a header can't hold a line break
    inner_html = _fill((TEMPLATE_DIR / f"{name}.html").read_text("utf-8"), values, escape=True)
    body_html = _wrap_html(name, inner_html, values, subject)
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
