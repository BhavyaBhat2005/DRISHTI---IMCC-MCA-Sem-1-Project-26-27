import logging
import os
import smtplib
from datetime import datetime
from email.message import EmailMessage
from html import escape
from pathlib import Path

from dotenv import load_dotenv

load_dotenv()

logger = logging.getLogger(__name__)

BRAND = "#162d4c"
ACCENT = "#2f5a8a"

EMAIL_FOOTER_TEXT = (
    "\n\n--\n"
    "DRISHTI · AI-assisted compliance assessment · Not legal advice.\n"
    "If you did not expect this email, you can safely ignore it.\n"
)

LOGO_PATH = (
    Path(__file__).resolve().parents[2]
    / "frontend" / "assets" / "drishti_logo.png"
)
LOGO_CID = "drishti-logo"


def _base_html(title: str, body_html: str) -> str:
    """Shared branded HTML wrapper used by every DRISHTI email."""
    safe_title = escape(title)
    logo_html = (
        '<div style="display:inline-block;background:#ffffff;border-radius:10px;padding:9px 16px;margin-bottom:10px;">'
        f'<img src="cid:{LOGO_CID}" alt="DRISHTI" height="40" '
        'style="display:block;height:40px;width:auto;"/></div>'
        if LOGO_PATH.is_file() else ""
    )
    return f"""
    <div style="background:#eef1f6;padding:28px 12px;font-family:Arial,Helvetica,sans-serif;">
      <div style="max-width:560px;margin:0 auto;background:#ffffff;border:1px solid #e0e2e6;border-radius:10px;overflow:hidden;">
        <div style="background:linear-gradient(135deg,#162d4c 0%,#2f5a8a 100%);padding:26px 28px;text-align:center;">
          {logo_html}
          <div style="color:#ffffff;font-size:18px;font-weight:bold;letter-spacing:3px;">DRISHTI</div>
          <div style="color:#c8d4e8;font-size:10px;letter-spacing:1px;margin-top:4px;text-transform:uppercase;">Digital Regulatory Intelligence</div>
        </div>
        <div style="padding:30px 32px;">
          <h2 style="color:{BRAND};font-size:17px;margin:0 0 16px 0;letter-spacing:0.3px;">{safe_title}</h2>
          {body_html}
          <div style="margin-top:24px;padding-top:14px;border-top:1px solid #e6ebf2;">
            <p style="margin:0;font-size:11px;color:#8a93a3;line-height:1.7;">
              DRISHTI &middot; AI-assisted compliance assessment &middot; Not legal advice.<br/>
              If you did not expect this email, you can safely ignore it.
            </p>
          </div>
          <p style="margin:18px 0 0;font-size:13px;color:#3d4a5c;line-height:1.6;">
            Regards,<br/><b>DRISHTI Team</b>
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

    # Test mode: when EMAIL_REDIRECT_TO is set, every email is delivered to that
    # address instead of the real recipient, with the intended recipient shown
    # inside the message so you can tell who it was meant for.
    redirect_to = (os.getenv("EMAIL_REDIRECT_TO") or "").strip()
    intended_for = to_email
    if redirect_to and to_email.strip().lower() != redirect_to.lower():
        banner_html = (
            '<div style="background:#fff4e5;border:1px solid #f0c36d;border-radius:6px;'
            'padding:10px 14px;margin:0 0 18px 0;font-size:12px;color:#7a4d00;">'
            '<b>TEST MODE</b> &mdash; this email was intended for '
            f'<b>{escape(intended_for)}</b> but was redirected for testing.'
            '</div>'
        )
        html_body = html_body.replace(
            '<div style="padding:30px 32px;">',
            '<div style="padding:30px 32px;">' + banner_html,
            1,
        )
        text_body = (
            f"[TEST MODE] Intended for: {intended_for}\n"
            "(redirected for testing — not delivered to the real recipient)\n\n"
            + text_body
        )
        to_email = redirect_to

    # Always append the footer to the plain-text part so it shows in every
    # client (text-only view, clipped previews, spam-check snippets).
    text_body = text_body.rstrip() + EMAIL_FOOTER_TEXT

    message = EmailMessage()
    # Unique timestamp suffix keeps every email in its own Gmail thread
    # instead of grouping same-subject notifications into one chain.
    message["Subject"] = f"{subject} · {datetime.now():%d %b %Y, %H:%M}"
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

    # Inline logo so every email shows the DRISHTI brand without a hosted URL
    if LOGO_PATH.is_file():
        message.add_attachment(
            LOGO_PATH.read_bytes(),
            maintype="image",
            subtype="png",
            filename="drishti_logo.png",
            cid=f"<{LOGO_CID}>",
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


def send_otp_email(receiver_email: str, otp: str, user_name: str = "") -> None:
    """Send the password-reset OTP. Raises on failure so the endpoint can respond."""
    name = (user_name or "").strip() or "there"
    safe_name = escape(name)
    text_body = f"""Hello {name},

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
        <p style="margin:0 0 12px 0;font-size:14px;color:#1b2636;">Hello <b>{safe_name}</b>,</p>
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


def send_profile_update_email(
    receiver_email: str,
    user_name: str,
    changes: dict,
) -> bool:
    """
    Notify the user that their profile details were changed.
    `changes` maps field label -> (old_value, new_value). Never raises.
    """
    name = (user_name or "").strip() or "there"
    safe_name = escape(name)

    def _val(v) -> str:
        s = str(v).strip() if v is not None else ""
        return s if s else "(empty)"

    rows = []
    text_lines = []
    for label, (old, new) in changes.items():
        rows.append(
            f"""
            <tr>
              <td style="padding:9px 14px;font-size:12px;color:#5b6b82;border-top:1px solid #e6ebf2;vertical-align:top;"><b>{escape(label)}</b></td>
              <td style="padding:9px 14px;font-size:12px;color:#8a93a3;border-top:1px solid #e6ebf2;vertical-align:top;">{escape(_val(old))}</td>
              <td style="padding:9px 14px;font-size:12px;color:#162d4c;border-top:1px solid #e6ebf2;vertical-align:top;"><b>{escape(_val(new))}</b></td>
            </tr>"""
        )
        text_lines.append(f"{label}: {_val(old)} -> {_val(new)}")

    text_body = f"""Hello {name},

Your DRISHTI profile was just updated. Here is what changed:

""" + "\n".join(text_lines) + """

If you did not make these changes, please contact support immediately
and reset your password.

Regards,
DRISHTI Team
"""

    html_body = _base_html(
        "Your profile was updated",
        f"""
        <p style="margin:0 0 12px 0;font-size:14px;color:#1b2636;">Hello <b>{safe_name}</b>,</p>
        <p style="margin:0 0 16px 0;font-size:13px;color:#3d4a5c;line-height:1.6;">
          Your DRISHTI profile details were changed. Review the differences below.
        </p>
        <div style="background:#fff4e5;border:1px solid #f0c36d;border-radius:6px;padding:10px 14px;margin:0 0 16px 0;font-size:12px;color:#7a4d00;">
          <b>Security note:</b> if you did not make these changes, contact
          <a href="mailto:privacy.drishti@gmail.com" style="color:{ACCENT};">privacy.drishti@gmail.com</a>
          and reset your password immediately.
        </div>
        <table style="width:100%;border-collapse:collapse;background:#f4f7fb;border:1px solid #d9e0ea;margin:0 0 16px 0;">
          <tr style="background:#eaf0f7;">
            <td style="padding:8px 14px;font-size:11px;color:#5b6b82;font-weight:600;">Field</td>
            <td style="padding:8px 14px;font-size:11px;color:#8a93a3;font-weight:600;">Was</td>
            <td style="padding:8px 14px;font-size:11px;color:#162d4c;font-weight:600;">Now</td>
          </tr>
          {''.join(rows)}
        </table>
        """,
    )

    try:
        _send_message(
            receiver_email,
            "DRISHTI - Your profile was updated",
            text_body,
            html_body,
        )
        return True
    except Exception as exc:
        logger.warning("Profile update email to %s failed: %s", receiver_email, exc)
        return False


def send_payment_receipt_email(
    receiver_email: str,
    user_name: str,
    receipt: dict,
) -> bool:
    """
    Send a payment receipt email. Never raises — mail failure must not break
    the payment flow. `receipt` is the dict returned by /payments/{id}/receipt.
    """
    name = (user_name or "").strip() or "there"
    safe_name = escape(name)

    def inr(amount_rupees) -> str:
        return f"₹{float(amount_rupees or 0):,.2f}"

    kind = receipt.get("kind") or "subscription"
    is_consult = kind == "consultation"
    is_resched = kind == "consultation_reschedule"
    item_label = receipt.get("plan_name") or (
        "Reschedule Fee" if is_resched else (receipt.get("plan") or "-").title() or "-"
    )

    rows = [
        ("Receipt No.", receipt.get("receipt_no") or "-"),
        ("Date", receipt.get("paid_at") or receipt.get("created_at") or "-"),
        ("Item", item_label),
        ("Amount Paid", inr(receipt.get("amount") or 0)),
    ]
    if not is_consult and not is_resched:
        rows.append(("Credits Added", str(receipt.get("credits") or "-")))
    rows += [
        ("Payment Method", (receipt.get("payment_method") or "Online").replace("_", " ").title()),
        ("Transaction ID", receipt.get("razorpay_payment_id") or "-"),
        ("Order ID", receipt.get("razorpay_order_id") or "-"),
    ]

    what_text = (
        "legal consultation" if is_consult
        else "consultation reschedule" if is_resched
        else "subscription"
    )
    closing_text = (
        "Your consultation request has been sent to the advisor."
        if is_consult else
        "Your consultation has been moved to the new slot."
        if is_resched else
        "Your subscription is now active. You can view this receipt anytime under Plan & Credits on your dashboard."
    )
    text_lines = [
        f"Receipt No.: {receipt.get('receipt_no') or '-'}",
        f"Date: {receipt.get('paid_at') or receipt.get('created_at') or '-'}",
        f"Item: {item_label}",
        f"Amount Paid: {inr(receipt.get('amount') or 0)}",
    ]
    if not is_consult and not is_resched:
        text_lines.append(f"Credits Added: {receipt.get('credits') or '-'}")
    text_lines += [
        f"Payment Method: {(receipt.get('payment_method') or 'Online').replace('_', ' ').title()}",
        f"Transaction ID: {receipt.get('razorpay_payment_id') or '-'}",
        "",
        closing_text,
    ]
    text_body = (
        f"Hello {name},\n\n"
        f"Thank you for your payment. Your DRISHTI {what_text} receipt is below.\n\n"
        + "\n".join(text_lines)
        + "\n\nRegards,\nDRISHTI Team\n"
    )

    table_rows = "".join(
        f"""
        <tr>
          <td style="padding:9px 14px;font-size:12px;color:#5b6b82;border-top:1px solid #e6ebf2;">{escape(label)}</td>
          <td style="padding:9px 14px;font-size:12px;color:#162d4c;text-align:right;border-top:1px solid #e6ebf2;"><b>{escape(str(value))}</b></td>
        </tr>"""
        for label, value in rows
    )

    html_body = _base_html(
        "Payment Receipt",
        f"""
        <p style="margin:0 0 12px 0;font-size:14px;color:#1b2636;">Hello <b>{safe_name}</b>,</p>
        <p style="margin:0 0 16px 0;font-size:13px;color:#3d4a5c;line-height:1.6;">
          Thank you for your payment. Your DRISHTI {what_text} receipt is below.
        </p>
        <table style="width:100%;border-collapse:collapse;background:#f4f7fb;border:1px solid #d9e0ea;margin:0 0 16px 0;">
          {table_rows}
        </table>
        <p style="margin:0;font-size:12px;color:#5b6b82;">
          {escape(closing_text)}
        </p>
        """,
    )

    try:
        _send_message(
            receiver_email,
            f"DRISHTI Payment Receipt: {receipt.get('receipt_no') or ''}".strip(),
            text_body,
            html_body,
        )
        return True
    except Exception as exc:
        logger.warning("Receipt email to %s failed: %s", receiver_email, exc)
        return False


def send_payment_failed_email(
    receiver_email: str,
    user_name: str,
    plan_name: str = "",
    amount_inr: float = 0,
) -> bool:
    """Notify the user that a subscription payment attempt failed. Never raises."""
    name = (user_name or "").strip() or "there"
    safe_name = escape(name)
    plan_text = f" for the {escape(plan_name.title())} plan" if plan_name else ""
    amount_text = f" of ₹{float(amount_inr or 0):,.2f}" if amount_inr else ""

    text_body = (
        f"Hello {name},\n\n"
        f"Your recent DRISHTI payment{amount_text}{(' for ' + plan_name.title() + ' plan') if plan_name else ''} could not be completed. "
        "No amount has been charged.\n\n"
        "You can retry anytime from your dashboard under Plan & Credits. If you believe this is a mistake, "
        "please contact privacy.drishti@gmail.com.\n\n"
        "Regards,\nDRISHTI Team\n"
    )

    html_body = _base_html(
        "Payment Failed",
        f"""
        <p style="margin:0 0 12px 0;font-size:14px;color:#1b2636;">Hello <b>{safe_name}</b>,</p>
        <p style="margin:0 0 12px 0;font-size:13px;color:#3d4a5c;line-height:1.6;">
          Your recent DRISHTI payment{amount_text}{plan_text} could not be completed.
          <b>No amount has been charged.</b>
        </p>
        <p style="margin:0 0 12px 0;font-size:13px;color:#3d4a5c;line-height:1.6;">
          You can retry anytime from your dashboard under <b>Plan &amp; credits</b>.
          If you believe this is a mistake, please contact
          <a href="https://mail.google.com/mail/?view=cm&amp;to=privacy.drishti@gmail.com" style="color:#122a4b;">privacy.drishti@gmail.com</a>.
        </p>
        """,
    )

    try:
        _send_message(
            receiver_email,
            "DRISHTI Payment Failed — No amount charged",
            text_body,
            html_body,
        )
        return True
    except Exception as exc:
        logger.warning("Payment-failed email to %s failed: %s", receiver_email, exc)
        return False


def send_subscription_reminder_email(
    receiver_email: str,
    user_name: str,
    plan_name: str,
    expires_at: str,
    days_left: int,
) -> bool:
    """Remind the user their subscription expires soon. Never raises."""
    name = (user_name or "").strip() or "there"
    safe_name = escape(name)
    plan = escape((plan_name or "").title())
    when = escape(expires_at or "")

    text_body = (
        f"Hello {name},\n\n"
        f"Your DRISHTI {plan_name.title() if plan_name else ''} plan expires in {days_left} day(s) ({when}). "
        "Renew before it expires to keep your credits and legal consultation benefits active.\n\n"
        "Renew anytime from your dashboard under Plan & Credits. Plans are valid for 30 days per payment; "
        "all sales are final.\n\n"
        "Regards,\nDRISHTI Team\n"
    )

    html_body = _base_html(
        "Subscription Expiring Soon",
        f"""
        <p style="margin:0 0 12px 0;font-size:14px;color:#1b2636;">Hello <b>{safe_name}</b>,</p>
        <div style="background:#fff8ec;border:1px solid #f0dfc0;border-radius:8px;padding:12px 14px;margin:0 0 14px 0;">
          <p style="margin:0;font-size:13px;color:#6b5320;line-height:1.6;">
            Your <b>{plan}</b> plan expires in <b>{days_left} day(s)</b> ({when}).
          </p>
        </div>
        <p style="margin:0 0 12px 0;font-size:13px;color:#3d4a5c;line-height:1.6;">
          Renew before it expires to keep your credits and legal consultation benefits active.
          Go to your dashboard and open <b>Plan &amp; credits</b> to renew.
        </p>
        <p style="margin:0;font-size:12px;color:#5b6b82;">
          Plans are valid for 30 days per payment. All sales are final.
        </p>
        """,
    )

    try:
        _send_message(
            receiver_email,
            f"DRISHTI Plan Expiring in {days_left} Day(s)",
            text_body,
            html_body,
        )
        return True
    except Exception as exc:
        logger.warning("Reminder email to %s failed: %s", receiver_email, exc)
        return False


def send_consultation_requested_email(
    receiver_email: str,
    receiver_name: str,
    assessment_name: str,
    advisor_name: str,
    scheduled_at: str = "",
    time_slot: str = "",
) -> bool:
    """Confirm to the user that their consultation request was received."""
    name = (receiver_name or "").strip() or "there"
    safe_name = escape(name)

    when_bits = " ".join(b for b in [scheduled_at, time_slot] if b)
    when_html = f"<b>{escape(when_bits)}</b>" if when_bits else "to be confirmed by your advisor"

    text_body = (
        f"Hello {name},\n\n"
        "Your consultation request has been received.\n\n"
        f"Assessment: {assessment_name}\n"
        f"Advisor: {advisor_name}\n"
        f"Preferred time: {when_bits or 'to be confirmed'}\n\n"
        "Your advisor will review the request and confirm a schedule. You will get an email when the status changes.\n\n"
        "Regards,\nDRISHTI Team\n"
    )

    html_body = _base_html(
        "Consultation Request Received",
        f"""
        <p style="margin:0 0 12px 0;font-size:14px;color:#1b2636;">Hello <b>{safe_name}</b>,</p>
        <p style="margin:0 0 14px 0;font-size:13px;color:#3d4a5c;line-height:1.6;">
          Your consultation request has been received.
        </p>
        <table style="width:100%;border-collapse:collapse;background:#f4f7fb;border:1px solid #d9e0ea;margin:0 0 14px 0;">
          <tr><td style="padding:9px 14px;font-size:12px;color:#5b6b82;border-top:1px solid #e6ebf2;">Assessment</td>
              <td style="padding:9px 14px;font-size:12px;color:#162d4c;text-align:right;border-top:1px solid #e6ebf2;"><b>{escape(assessment_name)}</b></td></tr>
          <tr><td style="padding:9px 14px;font-size:12px;color:#5b6b82;border-top:1px solid #e6ebf2;">Advisor</td>
              <td style="padding:9px 14px;font-size:12px;color:#162d4c;text-align:right;border-top:1px solid #e6ebf2;"><b>{escape(advisor_name)}</b></td></tr>
          <tr><td style="padding:9px 14px;font-size:12px;color:#5b6b82;border-top:1px solid #e6ebf2;">Preferred time</td>
              <td style="padding:9px 14px;font-size:12px;color:#162d4c;text-align:right;border-top:1px solid #e6ebf2;"><b>{when_html}</b></td></tr>
        </table>
        <p style="margin:0;font-size:12px;color:#5b6b82;">
          Your advisor will review the request and confirm a schedule. You will get an email when the status changes.
        </p>
        """,
    )

    try:
        _send_message(receiver_email, "DRISHTI Consultation Request Received", text_body, html_body)
        return True
    except Exception as exc:
        logger.warning("Consultation-request email to %s failed: %s", receiver_email, exc)
        return False


def send_consultation_advisor_email(
    receiver_email: str,
    receiver_name: str,
    client_name: str,
    assessment_name: str,
    query: str,
) -> bool:
    """Notify the advisor that a new consultation request needs review."""
    name = (receiver_name or "").strip() or "there"
    safe_name = escape(name)

    text_body = (
        f"Hello {name},\n\n"
        "You have a new consultation request on DRISHTI.\n\n"
        f"Client: {client_name}\n"
        f"Assessment: {assessment_name}\n"
        f"Query: {query}\n\n"
        "Log in to your legal advisor dashboard to review and respond.\n\n"
        "Regards,\nDRISHTI Team\n"
    )

    html_body = _base_html(
        "New Consultation Request",
        f"""
        <p style="margin:0 0 12px 0;font-size:14px;color:#1b2636;">Hello <b>{safe_name}</b>,</p>
        <p style="margin:0 0 14px 0;font-size:13px;color:#3d4a5c;line-height:1.6;">
          You have a new consultation request on DRISHTI.
        </p>
        <table style="width:100%;border-collapse:collapse;background:#f4f7fb;border:1px solid #d9e0ea;margin:0 0 14px 0;">
          <tr><td style="padding:9px 14px;font-size:12px;color:#5b6b82;border-top:1px solid #e6ebf2;">Client</td>
              <td style="padding:9px 14px;font-size:12px;color:#162d4c;text-align:right;border-top:1px solid #e6ebf2;"><b>{escape(client_name)}</b></td></tr>
          <tr><td style="padding:9px 14px;font-size:12px;color:#5b6b82;border-top:1px solid #e6ebf2;">Assessment</td>
              <td style="padding:9px 14px;font-size:12px;color:#162d4c;text-align:right;border-top:1px solid #e6ebf2;"><b>{escape(assessment_name)}</b></td></tr>
        </table>
        <div style="background:#f4f7fb;border:1px solid #d9e0ea;border-radius:8px;padding:12px 14px;margin:0 0 14px 0;">
          <p style="margin:0 0 4px 0;font-size:11px;color:#5b6b82;text-transform:uppercase;letter-spacing:0.04em;">Client query</p>
          <p style="margin:0;font-size:13px;color:#1b2636;line-height:1.6;">{escape(query)}</p>
        </div>
        <p style="margin:0;font-size:12px;color:#5b6b82;">
          Log in to your legal advisor dashboard to review and respond.
        </p>
        """,
    )

    try:
        _send_message(receiver_email, "DRISHTI New Consultation Request", text_body, html_body)
        return True
    except Exception as exc:
        logger.warning("Advisor notification email to %s failed: %s", receiver_email, exc)
        return False


def send_consultation_update_email(
    receiver_email: str,
    receiver_name: str,
    assessment_name: str,
    status: str,
    advisor_name: str = "",
    advisor_response: str = "",
    scheduled_at: str = "",
    time_slot: str = "",
    meeting_link: str = "",
) -> bool:
    """Tell the user their consultation status changed (scheduled/completed/cancelled)."""
    name = (receiver_name or "").strip() or "there"
    safe_name = escape(name)
    status_label = (status or "").replace("_", " ").title()
    when_bits = " ".join(b for b in [scheduled_at, time_slot] if b)

    status_messages = {
        "scheduled": "Your consultation has been scheduled.",
        "completed": "Your consultation has been marked complete.",
        "cancelled": "Your consultation has been cancelled.",
        "requested": "Your consultation request was updated.",
    }
    headline = status_messages.get(status, f"Your consultation status is now {status_label}.")

    rows = [("Assessment", assessment_name), ("Status", status_label)]
    if advisor_name:
        rows.append(("Advisor", advisor_name))
    if when_bits:
        rows.append(("Schedule", when_bits))
    if meeting_link:
        rows.append(("Meeting link", meeting_link))
    table_rows = "".join(
        f"""
        <tr>
          <td style="padding:9px 14px;font-size:12px;color:#5b6b82;border-top:1px solid #e6ebf2;">{escape(label)}</td>
          <td style="padding:9px 14px;font-size:12px;color:#162d4c;text-align:right;border-top:1px solid #e6ebf2;"><b>{escape(str(value))}</b></td>
        </tr>"""
        for label, value in rows
    )

    response_html = ""
    if advisor_response:
        response_html = (
            '<div style="background:#f4f7fb;border:1px solid #d9e0ea;border-radius:8px;padding:12px 14px;margin:0 0 14px 0;">'
            '<p style="margin:0 0 4px 0;font-size:11px;color:#5b6b82;text-transform:uppercase;letter-spacing:0.04em;">Advisor note</p>'
            f'<p style="margin:0;font-size:13px;color:#1b2636;line-height:1.6;">{escape(advisor_response)}</p></div>'
        )

    text_lines = [f"{label}: {value}" for label, value in rows]
    if advisor_response:
        text_lines += ["", "Advisor note:", advisor_response]
    text_body = (
        f"Hello {name},\n\n{headline}\n\n" + "\n".join(text_lines) +
        "\n\nRegards,\nDRISHTI Team\n"
    )

    html_body = _base_html(
        f"Consultation {status_label}",
        f"""
        <p style="margin:0 0 12px 0;font-size:14px;color:#1b2636;">Hello <b>{safe_name}</b>,</p>
        <p style="margin:0 0 14px 0;font-size:13px;color:#3d4a5c;line-height:1.6;">{escape(headline)}</p>
        <table style="width:100%;border-collapse:collapse;background:#f4f7fb;border:1px solid #d9e0ea;margin:0 0 14px 0;">
          {table_rows}
        </table>
        {response_html}
        """,
    )

    try:
        _send_message(receiver_email, f"DRISHTI Consultation {status_label}", text_body, html_body)
        return True
    except Exception as exc:
        logger.warning("Consultation-update email to %s failed: %s", receiver_email, exc)
        return False



def send_consultation_reschedule_email(
    receiver_email: str,
    receiver_name: str,
    assessment_name: str,
    advisor_name: str,
    new_schedule: str,
    time_slot: str = "",
    meeting_link: str = "",
) -> bool:
    """Tell the user their advisor proposed a new consultation time."""
    name = (receiver_name or "").strip() or "there"
    safe_name = escape(name)
    when_bits = " ".join(b for b in [new_schedule, time_slot] if b)

    rows = [
        ("Assessment", assessment_name),
        ("Advisor", advisor_name or "-"),
        ("Proposed time", when_bits or "To be confirmed"),
    ]
    if meeting_link:
        rows.append(("Meeting link", meeting_link))
    table_rows = "".join(
        f"""
        <tr>
          <td style="padding:9px 14px;font-size:12px;color:#5b6b82;border-top:1px solid #e6ebf2;">{escape(label)}</td>
          <td style="padding:9px 14px;font-size:12px;color:#162d4c;text-align:right;border-top:1px solid #e6ebf2;"><b>{escape(str(value))}</b></td>
        </tr>"""
        for label, value in rows
    )

    text_lines = [f"{label}: {value}" for label, value in rows]
    text_body = (
        f"Hello {name},\n\n"
        f"{advisor_name or 'Your advisor'} has proposed a new time for your consultation on {assessment_name}.\n\n"
        + "\n".join(text_lines)
        + "\n\nLog in to DRISHTI to accept or decline the proposed slot.\n\n"
        "Regards,\nDRISHTI Team\n"
    )

    html_body = _base_html(
        "Consultation Reschedule Proposed",
        f"""
        <p style="margin:0 0 12px 0;font-size:14px;color:#1b2636;">Hello <b>{safe_name}</b>,</p>
        <p style="margin:0 0 14px 0;font-size:13px;color:#3d4a5c;line-height:1.6;">
          <b>{escape(advisor_name or 'Your advisor')}</b> has proposed a new time for your
          consultation on <b>{escape(assessment_name)}</b>. Please accept or decline it from
          your consultation history.
        </p>
        <table style="width:100%;border-collapse:collapse;background:#f4f7fb;border:1px solid #d9e0ea;margin:0 0 14px 0;">
          {table_rows}
        </table>
        <p style="margin:0;font-size:12px;color:#5b6b82;">
          If your advisor has rescheduled more than once, you may cancel with a full refund.
        </p>
        """,
    )

    try:
        _send_message(receiver_email, "DRISHTI Consultation Reschedule Proposed", text_body, html_body)
        return True
    except Exception as exc:
        logger.warning("Reschedule email to %s failed: %s", receiver_email, exc)
        return False


def send_support_reply_email(
    receiver_email: str,
    receiver_name: str,
    ticket_id: int,
    subject: str,
    status: str,
    reply_message: str,
) -> bool:
    """Send an admin reply to a submitted support enquiry. Never raises."""
    name = (receiver_name or "").strip() or "there"
    safe_name = escape(name)
    status_label = (status or "updated").replace("_", " ").title()

    text_body = (
        f"Hello {name},\n\n"
        f"Update on your DRISHTI support query #{ticket_id}: {subject}\n"
        f"Status: {status_label}\n\n"
        f"{reply_message}\n\n"
        "Regards,\nDRISHTI Support Team\n"
    )
    html_body = _base_html(
        f"Support Update · #{ticket_id}",
        f"""
        <p style="margin:0 0 12px 0;font-size:14px;color:#1b2636;">Hello <b>{safe_name}</b>,</p>
        <p style="margin:0 0 14px 0;font-size:13px;color:#3d4a5c;line-height:1.6;">
          Here is an update on your support query <b>#{ticket_id}: {escape(subject)}</b>.
        </p>
        <p style="margin:0 0 10px 0;font-size:12px;color:#5b6b82;">
          Status: <b style="color:{ACCENT};">{escape(status_label)}</b>
        </p>
        <div style="background:#f4f7fb;border:1px solid #d9e0ea;border-radius:8px;padding:12px 14px;margin:0 0 14px 0;">
          <p style="margin:0;font-size:13px;color:#1b2636;line-height:1.6;white-space:pre-line;">{escape(reply_message)}</p>
        </div>
        """,
    )
    try:
        _send_message(receiver_email, f"DRISHTI Support [#{ticket_id}]: {subject}", text_body, html_body)
        return True
    except Exception as exc:
        logger.warning("Support reply email to %s failed: %s", receiver_email, exc)
        return False
