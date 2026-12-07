from dotenv import load_dotenv
import os
import random
import string
import argparse
import resend

load_dotenv()

def generate_otp(length=6):
    """Generate a random OTP of specified length"""
    return ''.join(random.choices(string.digits, k=length))



def send_email(to_email, subject, body, reply_to=None):
    """
    Send an HTML email through Resend.

    Args:
        to_email: Recipient email address
        subject: Email subject
        body: HTML body
        reply_to: Optional address replies should go to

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
    if reply_to:
        params["reply_to"] = reply_to

    try:
        resend.Emails.send(params)
        return True
    except Exception as exc:
        print(f"Failed to send email: {exc}")
        return False


def send_verification_email(to_email, otp):
    """
    Send a verification email with OTP
    
    Args:
        to_email: Recipient email address
        otp: One-time password for verification
        
    Returns:
        bool: True if email was sent successfully, False otherwise
    """
    subject = "Verify Your Email Address"
    body = f"""
    <html>
    <body>
        <h2>Email Verification</h2>
        <p>Thank you for signing up! Please use the following verification code to complete your registration:</p>
        <h1 style="font-size: 24px; background-color: #f0f0f0; padding: 10px; text-align: center;">{otp}</h1>
        <p>This code will expire in 10 minutes.</p>
        <p>If you didn't request this verification, please ignore this email.</p>
    </body>
    </html>
    """
    
    return send_email(to_email, subject, body)


def send_invitation_email(to_email, code, inviter_name, child_name=None):
    """Send a guardian invitation code."""
    subject = "You've been invited to Little Lights"
    child_line = f"<p>This invite is for <strong>{child_name}</strong>.</p>" if child_name else ""
    body = f"""
    <html>
    <body>
        <h2>Invitation</h2>
        <p>{inviter_name} invited you to Little Lights.</p>
        {child_line}
        <p>Use this code to join:</p>
        <h1 style="font-size: 24px; background-color: #f0f0f0; padding: 10px; text-align: center;">{code}</h1>
        <p>If you weren't expecting this, you can ignore this email.</p>
    </body>
    </html>
    """
    return send_email(to_email, subject, body)


def send_password_reset_email(to_email, otp):
    """
    Send a password reset email with OTP
    
    Args:
        to_email: Recipient email address
        otp: One-time password for password reset
        
    Returns:
        bool: True if email was sent successfully, False otherwise
    """
    subject = "Reset Your Password"
    body = f"""
    <html>
    <body>
        <h2>Password Reset Request</h2>
        <p>We received a request to reset your password. Please use the following verification code to reset your password:</p>
        <h1 style="font-size: 24px; background-color: #f0f0f0; padding: 10px; text-align: center;">{otp}</h1>
        <p>This code will expire in 10 minutes.</p>
        <p><strong>If you didn't request this password reset, please ignore this email and your password will remain unchanged.</strong></p>
        <p>For security reasons, this code can only be used once.</p>
    </body>
    </html>
    """
    
    return send_email(to_email, subject, body)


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