
import os
import secrets
import smtplib

from pathlib import Path
from email.message import EmailMessage
from email.utils import formataddr, parseaddr
from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent
load_dotenv(BASE_DIR / ".env")


# ======================================
# GENERATE SIX-DIGIT OTP
# ======================================

def generate_otp():
    return str(secrets.randbelow(900000) + 100000)


# ======================================
# SEND BRANDED HTML EMAIL
# ======================================

def send_otp(receiver_email, otp):

    sender_email = os.getenv("MAIL_USERNAME") or os.getenv("SMTP_USER")
    app_password = os.getenv("MAIL_PASSWORD") or os.getenv("SMTP_PASSWORD")
    mail_server = os.getenv("MAIL_SERVER") or os.getenv("SMTP_HOST", "smtp.gmail.com")
    mail_port = int(os.getenv("MAIL_PORT") or os.getenv("SMTP_PORT", "587"))
    use_tls = (os.getenv("MAIL_USE_TLS", "true").lower() == "true")

    if not sender_email or not app_password:
        raise RuntimeError("Gmail credentials are missing from .env")

    message = EmailMessage()

    message["Subject"] = "Your AI Business OS verification code"
    from_name, from_address = parseaddr(os.getenv("SMTP_FROM", ""))
    message["From"] = formataddr((from_name or "AI Business OS", from_address or sender_email))
    message["To"] = receiver_email

    # Plain-text fallback
    message.set_content(f"""
Hello,

Thank you for registering with AI Business OS.

Your email verification code is:

{otp}

This code expires in 5 minutes.

If you did not request this verification, please ignore this email.

AI Business OS Team
""")

    # HTML email design
    html_content = f"""
    <!DOCTYPE html>
    <html lang="en">
    <head>
        <meta charset="UTF-8">
        <meta name="viewport" content="width=device-width, initial-scale=1.0">
        <title>Email Verification</title>
    </head>

    <body style="
        margin: 0;
        padding: 35px 15px;
        background-color: #f3f5f9;
        font-family: Arial, Helvetica, sans-serif;
        color: #172033;
    ">

        <table width="100%" cellpadding="0" cellspacing="0" border="0">
            <tr>
                <td align="center">

                    <table width="100%" cellpadding="0" cellspacing="0"
                        border="0"
                        style="
                            max-width: 520px;
                            background: #ffffff;
                            border: 1px solid #e5e9f0;
                            border-radius: 10px;
                            overflow: hidden;
                        ">

                        <tr>
                            <td style="
                                background: #14243a;
                                padding: 25px 30px;
                                color: #ffffff;
                            ">

                                <table cellpadding="0" cellspacing="0">
                                    <tr>
                                        <td style="
                                            width: 38px;
                                            height: 38px;
                                            background: #ffffff;
                                            color: #14243a;
                                            text-align: center;
                                            vertical-align: middle;
                                            font-size: 21px;
                                            font-weight: bold;
                                            border-radius: 6px;
                                        ">
                                            B
                                        </td>

                                        <td style="
                                            padding-left: 12px;
                                            font-size: 19px;
                                            font-weight: bold;
                                            color: #ffffff;
                                        ">
                                            AI Business OS
                                        </td>
                                    </tr>
                                </table>

                            </td>
                        </tr>

                        <tr>
                            <td style="padding: 35px 30px;">

                                <p style="
                                    color: #64748b;
                                    font-size: 11px;
                                    font-weight: bold;
                                    letter-spacing: 1.5px;
                                    margin: 0 0 12px;
                                ">
                                    EMAIL VERIFICATION
                                </p>

                                <h1 style="
                                    font-size: 25px;
                                    color: #14243a;
                                    margin: 0 0 15px;
                                ">
                                    Verify your email
                                </h1>

                                <p style="
                                    color: #64748b;
                                    font-size: 14px;
                                    line-height: 1.7;
                                    margin: 0 0 25px;
                                ">
                                    Thank you for registering with AI Business OS.
                                    Use the verification code below to confirm
                                    your email address and submit your company
                                    registration for approval.
                                </p>

                                <div style="
                                    background: #f3f6fa;
                                    border: 1px solid #e2e8f0;
                                    border-radius: 8px;
                                    padding: 23px 15px;
                                    text-align: center;
                                ">

                                    <p style="
                                        color: #64748b;
                                        font-size: 11px;
                                        font-weight: bold;
                                        letter-spacing: 1px;
                                        margin: 0 0 12px;
                                    ">
                                        YOUR VERIFICATION CODE
                                    </p>

                                    <div style="
                                        color: #14243a;
                                        font-size: 34px;
                                        font-weight: bold;
                                        letter-spacing: 9px;
                                    ">
                                        {otp}
                                    </div>

                                </div>

                                <p style="
                                    color: #64748b;
                                    font-size: 13px;
                                    line-height: 1.6;
                                    margin: 22px 0 0;
                                ">
                                    This verification code expires in
                                    <strong style="color: #14243a;">
                                        5 minutes
                                    </strong>.
                                </p>

                                <p style="
                                    color: #64748b;
                                    font-size: 13px;
                                    line-height: 1.6;
                                    margin: 15px 0 0;
                                ">
                                    If you did not request this verification,
                                    you can safely ignore this email.
                                </p>

                            </td>
                        </tr>

                        <tr>
                            <td style="
                                background: #f8fafc;
                                border-top: 1px solid #e5e9f0;
                                padding: 20px 30px;
                                text-align: center;
                            ">

                                <p style="
                                    color: #14243a;
                                    font-size: 13px;
                                    font-weight: bold;
                                    margin: 0 0 6px;
                                ">
                                    AI Business OS
                                </p>

                                <p style="
                                    color: #94a3b8;
                                    font-size: 11px;
                                    margin: 0;
                                ">
                                    Secure business workspace
                                </p>

                            </td>
                        </tr>

                    </table>

                </td>
            </tr>
        </table>

    </body>
    </html>
    """

    message.add_alternative(html_content, subtype="html")

    with smtplib.SMTP(mail_server, mail_port, timeout=30) as server:
        if use_tls:
            server.starttls()
        server.login(sender_email, app_password)
        server.send_message(message)

    return True
