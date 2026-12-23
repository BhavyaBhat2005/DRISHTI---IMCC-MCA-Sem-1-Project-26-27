import logging
import os
import smtplib
from email.message import EmailMessage
from html import escape

from dotenv import load_dotenv

load_dotenv()

logger = logging.getLogger(__name__)

BRAND = "#162d4c"
ACCENT = "#2f5a8a"


def _base_html(title: str, body_html: str) -> str:
    """Shared branded HTML wrapper used by every DRISHTI email."""
    safe_title = escape(title)
    return f"""
    <div style="background:#f4f6fa;padding:24px 0;font-family:Arial,Helvetica,sans-serif;">
      <div style="max-width:560px;margin:0 auto;background:#ffffff;border:1px solid #e0e2e6;border-radius:8px;overflow:hidden;">
        <div style="background:{BRAND};padding:18px 28px;">
          <span style="color:#ffffff;font-size:18px;font-weight:bold;letter-spacing:1px;">DRISHTI</span>
          <span style="color:#9db4d0;font-size:11px;display:block;margin-top:2px;">Digital Regulatory Intelligence System for Holistic Insights</span>
        </div>
        <div style="padding:28px;">
          <h2 style="color:{BRAND};font-size:17px;margin:0 0 14px 0;">{safe_title}</h2>
          {body_html}
        </div>
        <div style="background:#f4f6fa;border-top:1px solid #e0e2e6;padding:16px 28px;">
          <p style="margin:0;font-size:11px;color:#858b94;line-height:1.6;">
            DRISHTI &middot; AI-assisted compliance assessment &middot; Not legal advice.<br/>
            If you did not expect this email, you can safely ignore it.
          </p>
        </div>
      </div>
    </div>
    """


def _send_message(to_email: str, subject: str, text_body: str, html_body: str,
                  attachments: list | None = None) -> None:
    sender_email = os.getenv("EMAIL_ADDRESS")
    app_password = os.getenv("EMAIL_APP_PASSWORD")

    if not sender_email or not app_password:
        raise RuntimeError("EMAIL_ADDRESS / EMAIL_APP_PASSWORD not configured")

    message = EmailMessage()
    message["Subject"] = subject
    message["From"] = sender_email
    message["To"] = to_email
    message.set_content(text_body)
    message.add_alternative(html_body, subtype="html")

    for attachment in attachments or []:
        message.add_attachment(
            attachment["bytes"],
            maintype="application",
            subtype="pdf",
            filename=attachment["filename"],
        )

    with smtplib.SMTP_SSL("smtp.gmail.com", 465, timeout=30) as server:
        server.login(sender_email, app_password)
        server.send_message(message)


def send_welcome_email(full_name: str, receiver_email: str) -> bool:
    """
    Send a welcome email after signup. Never raises — a mail failure must not
    break account creation.
    """
    name = (full_name or "").strip() or "there"
    safe_name = escape(name)

    text_body = f"""Hello {name},

Welcome to DRISHTI — your privacy and regulatory compliance workspace.

Your account has been created successfully. You can now:

  1. Log in to your workspace
  2. Upload a privacy policy PDF or enter a website URL
  3. Generate an evidence-based compliance report

If you did not create this account, please ignore this email.

Regards,
DRISHTI Team
"""

    html_body = _base_html(
        "Welcome to DRISHTI",
        f"""
        <p style="margin:0 0 12px 0;font-size:14px;color:#1b2636;">Hello <b>{safe_name}</b>,</p>
        <p style="margin:0 0 16px 0;font-size:13px;color:#3d4a5c;line-height:1.6;">
          Your DRISHTI workspace is ready. Upload a privacy policy PDF or enter a website URL
          to generate an evidence-based compliance report.
        </p>
        <table style="width:100%;border-collapse:collapse;margin:0 0 8px 0;">
          <tr><td style="padding:8px 0;font-size:13px;color:#3d4a5c;"><b>1.</b>&nbsp; Log in to your workspace</td></tr>
          <tr><td style="padding:8px 0;font-size:13px;color:#3d4a5c;"><b>2.</b>&nbsp; Upload a policy PDF or enter a website URL</td></tr>
          <tr><td style="padding:8px 0;font-size:13px;color:#3d4a5c;"><b>3.</b>&nbsp; Review your compliance report and emailed PDF</td></tr>
        </table>
        <p style="margin:16px 0 0 0;font-size:12px;color:#858b94;">
          If you did not create this account, you can safely ignore this email.
        </p>
        """,
    )

    try:
        _send_message(
            receiver_email,
            "Welcome to DRISHTI — your workspace is ready",
            text_body,
            html_body,
        )
        return True
    except Exception as exc:
        logger.warning("Welcome email to %s failed: %s", receiver_email, exc)
        return False


def send_otp_email(receiver_email: str, otp: str) -> None:
    """Send the password-reset OTP. Raises on failure so the endpoint can respond."""
    text_body = f"""Hello,

We received a request to reset your DRISHTI account password.

Your OTP is: {otp}

This OTP is valid for 5 minutes and can be used once.

If you did not request this password reset, please ignore this email — your password will not change.

Regards,
DRISHTI Team
"""

    html_body = _base_html(
        "Password Reset OTP",
        f"""
        <p style="margin:0 0 12px 0;font-size:14px;color:#1b2636;">Hello,</p>
        <p style="margin:0 0 16px 0;font-size:13px;color:#3d4a5c;line-height:1.6;">
          We received a request to reset your DRISHTI account password. Use the code below to continue.
        </p>
        <div style="background:#f4f7fb;border:1px solid #d9e0ea;border-radius:6px;padding:16px;text-align:center;margin:0 0 16px 0;">
          <span style="font-size:28px;font-weight:bold;letter-spacing:8px;color:{BRAND};">{escape(otp)}</span>
        </div>
        <p style="margin:0 0 6px 0;font-size:12px;color:#5b6b82;">This OTP is valid for <b>5 minutes</b> and can be used once.</p>
        <p style="margin:0;font-size:12px;color:#858b94;">
          If you did not request this reset, please ignore this email — your password will not change.
        </p>
        """,
    )

    try:
        _send_message(
            receiver_email,
            "DRISHTI - Password Reset OTP",
            text_body,
            html_body,
        )
    except Exception as exc:
        logger.warning("OTP email to %s failed: %s", receiver_email, exc)
        raise


def send_report_email(
    receiver_email: str,
    user_name: str,
    assessment_name: str,
    coverage_percent: int,
    overall_status: str,
    pdf_bytes: bytes,
    pdf_filename: str,
) -> tuple[bool, str]:
    """
    Send the generated PDF compliance report via Gmail SMTP SSL.
    If EMAIL_ADDRESS / EMAIL_APP_PASSWORD are not configured in backend/.env,
    returns (False, 'not_configured') without failing the assessment request.
    """
    sender_email = os.getenv("EMAIL_ADDRESS")
    app_password = os.getenv("EMAIL_APP_PASSWORD")

    if not sender_email or not app_password:
        return False, "not_configured"

    if not receiver_email:
        return False, "missing_recipient"

    safe_name = escape(user_name or "there")
    safe_assessment = escape(assessment_name or "Assessment")

    text_body = f"""Hello {user_name or 'there'},

Your DRISHTI privacy policy compliance assessment is complete.

Assessment: {assessment_name}
Overall Status: {overall_status}
Evidence Coverage: {coverage_percent}%

Please find the full compliance report PDF attached to this email.
You can also view and re-download this report anytime from your DRISHTI dashboard.

Note: This automated report is an informational aid and does not constitute legal advice.

Regards,
DRISHTI Team
"""

    html_body = _base_html(
        f"Compliance Report: {assessment_name}",
        f"""
        <p style="margin:0 0 12px 0;font-size:14px;color:#1b2636;">Hello <b>{safe_name}</b>,</p>
        <p style="margin:0 0 16px 0;font-size:13px;color:#3d4a5c;line-height:1.6;">
          Your DRISHTI privacy policy compliance assessment is complete. The full report PDF is attached to this email.
        </p>
        <table style="width:100%;border-collapse:collapse;background:#f4f7fb;border:1px solid #d9e0ea;margin:0 0 16px 0;">
          <tr>
            <td style="padding:10px 14px;font-size:12px;color:#5b6b82;">Assessment</td>
            <td style="padding:10px 14px;font-size:12px;color:#162d4c;text-align:right;"><b>{safe_assessment}</b></td>
          </tr>
          <tr>
            <td style="padding:10px 14px;font-size:12px;color:#5b6b82;border-top:1px solid #d9e0ea;">Overall Status</td>
            <td style="padding:10px 14px;font-size:12px;color:{ACCENT};text-align:right;border-top:1px solid #d9e0ea;"><b>{escape(str(overall_status))}</b></td>
          </tr>
          <tr>
            <td style="padding:10px 14px;font-size:12px;color:#5b6b82;border-top:1px solid #d9e0ea;">Evidence Coverage</td>
            <td style="padding:10px 14px;font-size:12px;color:#162d4c;text-align:right;border-top:1px solid #d9e0ea;"><b>{int(coverage_percent)}%</b></td>
          </tr>
        </table>
        <p style="margin:0 0 6px 0;font-size:12px;color:#5b6b82;">
          You can also view and re-download this report anytime from your DRISHTI dashboard.
        </p>
        <p style="margin:0;font-size:11px;color:#858b94;">
          Note: This automated report is an informational aid and does not constitute legal advice.
        </p>
        """,
    )

    try:
        _send_message(
            receiver_email,
            f"DRISHTI Compliance Report: {assessment_name}",
            text_body,
            html_body,
            attachments=[{"bytes": pdf_bytes, "filename": pdf_filename}],
        )
        return True, "sent"
    except Exception as exc:
        logger.warning("Report email to %s failed: %s", receiver_email, exc)
        return False, "failed"
