from dotenv import load_dotenv
import os
import random
import string
import argparse
from pathlib import Path
import resend

load_dotenv()

LOGO_PATH = Path(__file__).resolve().parent.parent / "email_templates" / "logo.png"
LOGO_CID = "little-lights-logo"

def generate_otp(length=6):
    """Generate a random OTP of specified length"""
    return ''.join(random.choices(string.digits, k=length))



def send_email(to_email, subject, body, reply_to=None, text=None):
    """
    Send an HTML email through Resend.

    Args:
        to_email: Recipient email address
        subject: Email subject
        body: HTML body
        reply_to: Optional address replies should go to
        text: Optional plain-text part

    Returns:
        bool: True if Resend accepted the email, False otherwise
    """
    api_key = os.getenv("RESEND_API_KEY")
    from_email = os.getenv("EMAIL_FROM")
    if not api_key or not from_email:
        print("RESEND_API_KEY and EMAIL_FROM must be set")
        return False

    resend.api_key = api_key
    params = {
        "from": from_email,
        "to": [to_email],
        "subject": subject,
        "html": body,
    }
    if text:
        params["text"] = text
    if reply_to:
        params["reply_to"] = reply_to
    if f"cid:{LOGO_CID}" in (body or "") and LOGO_PATH.is_file():
        params["attachments"] = [
            {
                "filename": "little-lights-logo.png",
                "content": list(LOGO_PATH.read_bytes()),
                "content_type": "image/png",
                "content_id": LOGO_CID,
            }
        ]

    try:
        resend.Emails.send(params)
        return True
    except Exception as exc:
        print(f"Failed to send email: {exc}")
        return False


def send_verification_email(to_email, otp):
    """Send a verification email with OTP using the designed sign-in layout."""
    return send_sign_in_code_email(to_email, otp)


def _child_first_name(child_name):
    text = (child_name or "").strip()
    if not text:
        return "their family"
    return text.split()[0]


def send_sign_in_code_email(to_email, code):
    """Send the 6-digit sign-in code from the designed template."""
    from utils.email_templates import code_expires_minutes, render_email

    try:
        subject, body, text = render_email(
            "sign-in-code",
            {"code": code, "expires_minutes": code_expires_minutes(), "to_email": to_email},
        )
    except Exception as exc:
        print(f"Failed to render sign-in email: {exc}")
        return False
    return send_email(to_email, subject, body, text=text)


def send_invitation_email(to_email, code, inviter_name, child_name=None, role=None):
    """Send a family invitation from the designed template."""
    from utils.email_templates import invite_expires_in, invite_link, render_email, role_label

    try:
        subject, body, text = render_email(
            "invitation",
            {
                "inviter_name": inviter_name or "Someone",
                "child_first_name": _child_first_name(child_name),
                "role_label": role_label(role),
                "link": invite_link(code),
                "expires_in": invite_expires_in(),
                "to_email": to_email,
                "display_code": code,
            },
        )
    except Exception as exc:
        print(f"Failed to render invitation email: {exc}")
        return False
    return send_email(to_email, subject, body, text=text)


def send_join_request_email(to_email, requester_name, requester_email):
    """Tell a parent that someone asked to join their family."""
    from utils.email_templates import render_email

    try:
        subject, body, text = render_email(
            "invite-request",
            {
                "requester_name": requester_name,
                "requester_email": requester_email,
                "to_email": to_email,
            },
        )
    except Exception as exc:
        print(f"Failed to render join-request email: {exc}")
        return False
    return send_email(to_email, subject, body, text=text)


def send_account_deletion_email(to_email, delete_on, grace_days):
    """Tell someone their account is scheduled to be deleted, and how long they have to cancel."""
    from utils.email_templates import render_email

    try:
        subject, body, text = render_email(
            "account-deletion",
            {
                "to_email": to_email,
                "delete_on": str(delete_on),
                "grace_days": str(grace_days),
            },
        )
    except Exception as exc:
        print(f"Failed to render account-deletion email: {exc}")
        return False
    return send_email(to_email, subject, body, text=text)


def send_notification_email(to_email, title, body, category_label):
    """Email the same title and body the app shows for an in-app notification."""
    from utils.email_templates import render_email

    try:
        subject, html, text = render_email(
            "notification",
            {
                "title": title or "Little Lights update",
                "body": body or "Open Little Lights to see this update.",
                "category_label": category_label or "Update",
                "to_email": to_email,
            },
        )
    except Exception as exc:
        print(f"Failed to render notification email: {exc}")
        return False
    return send_email(to_email, subject, html, text=text)


def send_pin_reset_code_email(to_email, code):
    """Email a code so a grown-up can set a new child-mode PIN."""
    from utils.email_templates import code_expires_minutes, render_email

    try:
        subject, body, text = render_email(
            "pin-reset",
            {
                "code": code,
                "expires_minutes": code_expires_minutes(),
                "to_email": to_email,
            },
        )
    except Exception as exc:
        print(f"Failed to render PIN reset email: {exc}")
        return False
    return send_email(to_email, subject, body, text=text)


def send_password_reset_email(to_email, otp):
    """Send a password reset OTP from the designed template."""
    from utils.email_templates import code_expires_minutes, render_email

    try:
        subject, body, text = render_email(
            "password-reset",
            {
                "code": otp,
                "expires_minutes": code_expires_minutes(),
                "to_email": to_email,
            },
        )
    except Exception as exc:
        print(f"Failed to render password-reset email: {exc}")
        return False
    return send_email(to_email, subject, body, text=text)


def main():
    """CLI interface for testing email functionality"""
    parser = argparse.ArgumentParser(description='Send test emails via command line')
    parser.add_argument('--to', required=True, help='Recipient email address')
    parser.add_argument('--subject', default='Test Email', help='Email subject')
    parser.add_argument('--body', default='This is a test email sent from the CLI.', help='Email body')
    parser.add_argument('--verify', action='store_true', help='Send a verification email with OTP instead')
    
    args = parser.parse_args()
    
    if args.verify:
        otp = generate_otp()
        print(f"Generated OTP: {otp}")
        success = send_verification_email(args.to, otp)
    else:
        success = send_email(args.to, args.subject, args.body)
    
    if success:
        print("Email sent successfully!")
    else:
        print("Failed to send email.")

if __name__ == "__main__":
    main() 