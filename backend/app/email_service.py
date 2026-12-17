
import smtplib
import os
from email.message import EmailMessage
from dotenv import load_dotenv

load_dotenv()


def send_otp_email(receiver_email, otp):

    sender_email = os.getenv("EMAIL_ADDRESS")
    app_password = os.getenv("EMAIL_APP_PASSWORD")

    message = EmailMessage()

    message["Subject"] = "DRISHTI - Password Reset OTP"
    message["From"] = sender_email
    message["To"] = receiver_email

    message.set_content(
        f"""
Hello,

We received a request to reset your DRISHTI account password.

Your OTP is: {otp}

This OTP is valid for 5 minutes.

If you did not request this password reset, please ignore this email.

Regards,
DRISHTI Team
"""
    )

    with smtplib.SMTP_SSL("smtp.gmail.com", 465) as server:

        server.login(sender_email, app_password)

        server.send_message(message)
