"""
Credits, subscriptions & payments for DRISHTI.

Model:
  - Every user gets FREE_CREDITS credits at signup (ledger reason 'signup_grant').
    Credits are spent 1-per-action: compliance report today, AI usage later.
  - When credits run out, the user must subscribe:
      premium      ₹2,999 / month  -> 25 credits, 1 free legal consultation
      institution  ₹5,999 / month -> 50 credits, 2 free legal consultations
  - Legal consultations are for paid subscribers only. Consultations beyond the
    plan allowance are charged per advisor experience tier:
      1-5 yrs  -> ₹1,000 | 5-10 yrs -> ₹3,000 | 10-15+ yrs -> ₹5,000

Keys are read from backend/.env:
  RAZORPAY_KEY_ID      
  RAZORPAY_KEY_SECRET  (server-only, used for order creation + signature checks)
"""

import hashlib
import hmac
import json
import logging
import os
import threading
import time
from datetime import datetime, timedelta, timezone
from typing import Optional

import requests
from fastapi import APIRouter, Depends, HTTPException, Request
from psycopg.rows import dict_row
from pydantic import BaseModel

from app.auth import get_current_payload
from app.database import get_connection
from app.email_service import (
    send_payment_failed_email,
    send_payment_receipt_email,
    send_subscription_reminder_email,
)

logger = logging.getLogger(__name__)

router = APIRouter(prefix = "/payments", tags = ["payments"])

FREE_CREDITS = 2
ASSESSMENT_CREDIT_COST = 1

PLANS = {
    "premium": {
        "price_inr": 2999,
        "credits": 25,
        "consultations": 1,
        "duration_days": 30,
    },
    "institution": {
        "price_inr": 5999,
        "credits": 50,
        "consultations": 2,
        "duration_days": 30,
    },
}

# Legal consultation pricing by advisor experience (INR)
def consultation_price_inr(experience_years: Optional[int]) -> int:
    years = experience_years if experience_years is not None else 0
    if years <= 5:
        return 1599
    if years <= 10:
        return 2599
    return 4599

RAZORPAY_API = "https://api.razorpay.com/v1"

_METHOD_KEYS = ("card", "upi", "netbanking", "wallet", "emi", "paylater")


def _method_fields(entity: dict) -> tuple[Optional[str], Optional[str]]:
    """Extract (method, method_info_json) from a Razorpay payment entity."""
    method = entity.get("method")
    info = None
    for key in _METHOD_KEYS:
        sub = entity.get(key)
        if isinstance(sub, dict) and sub:
            info = json.dumps(sub)[:1000]
            break
    return method, info


def _fetch_payment_entity(payment_id: str) -> Optional[dict]:
    """Fetch the full payment entity from Razorpay (method, payer email/contact)."""
    key_id, key_secret = _razorpay_keys()
    if not key_id or not key_secret or not payment_id:
        return None
    try:
        resp = requests.get(
            f"{RAZORPAY_API}/payments/{payment_id}",
            auth=(key_id, key_secret),
            timeout=15,
        )
        if resp.ok:
            return resp.json()
    except requests.RequestException:
        pass
    return None


def _payer_phone(contact: Optional[str]) -> Optional[str]:
    """Normalize a Razorpay contact into +91XXXXXXXXXX, or None if not an Indian mobile."""
    if not contact:
        return None
    digits = "".join(ch for ch in str(contact) if ch.isdigit())
    if len(digits) == 12 and digits.startswith("91"):
        digits = digits[2:]
    elif len(digits) == 11 and digits.startswith("0"):
        digits = digits[1:]
    if len(digits) == 10 and digits[0] in "6789":
        return f"+91{digits}"
    return None


def _razorpay_keys() -> tuple[str, str]:
    return (
        (os.getenv("RAZORPAY_KEY_ID") or "").strip(),
        (os.getenv("RAZORPAY_KEY_SECRET") or "").strip(),
    )


def payments_configured() -> bool:
    key_id, key_secret = _razorpay_keys()
    return bool(key_id and key_secret)


def grant_signup_credits(cursor, user_id: int) -> None:
    """Called inside the signup transaction: 4 free credits for every new user."""
    cursor.execute(
        """
        INSERT INTO credit_ledger (user_id, delta, reason)
        VALUES (%s, %s, 'signup_grant')
        """,
        (user_id, FREE_CREDITS),
    )


def credit_balance(cursor, user_id: int) -> int:
    cursor.execute(
        "SELECT COALESCE(SUM(delta), 0) AS balance FROM credit_ledger WHERE user_id = %s",
        (user_id,),
    )
    return int(cursor.fetchone()["balance"])


def active_subscription(cursor, user_id: int) -> Optional[dict]:
    cursor.execute(
        """
        SELECT * FROM subscriptions
        WHERE user_id = %s AND status = 'active' AND expires_at > NOW()
        ORDER BY expires_at DESC
        LIMIT 1
        """,
        (user_id,),
    )
    return cursor.fetchone()


def spend_credit(cursor, user_id: int, reason: str, reference_type: Optional[str] = None,
                 reference_id: Optional[int] = None) -> None:
    """Deduct 1 credit. Caller must ensure balance > 0 first."""
    cursor.execute(
        """
        INSERT INTO credit_ledger (user_id, delta, reason, reference_type, reference_id)
        VALUES (%s, %s, %s, %s, %s)
        """,
        (user_id, -ASSESSMENT_CREDIT_COST, reason, reference_type, reference_id),
    )


def ensure_credit_available(user_id: int, action: str = "generate this report") -> None:
    """Raise 402 when the user has no credits left."""
    with get_connection() as connection:
        with connection.cursor(row_factory=dict_row) as cursor:
            balance = credit_balance(cursor, user_id)

    if balance > 0:
        return

    raise HTTPException(
        status_code=402,
        detail={
            "code": "credits_exhausted",
            "message": (
                f"Your free credits are used up. Subscribe to keep going — "
                f"Premium ₹{PLANS['premium']['price_inr']}/month ({PLANS['premium']['credits']} credits) "
                f"or Institution ₹{PLANS['institution']['price_inr']}/month ({PLANS['institution']['credits']} credits) "
                f"to {action}."
            ),
            "balance": 0,
            "plans": PLANS,
        },
    )


def has_active_subscription(user_id: int) -> bool:
    """Legal features are restricted to paid subscribers."""
    with get_connection() as connection:
        with connection.cursor(row_factory=dict_row) as cursor:
            return active_subscription(cursor, user_id) is not None


def _create_razorpay_order(amount_paise: int, receipt: str, notes: dict) -> dict:
    """Create a Razorpay order. Raises HTTPException on failure."""
    key_id, key_secret = _razorpay_keys()
    if not key_id or not key_secret:
        raise HTTPException(
            status_code=503,
            detail="Online payments are not configured yet. Please contact support.",
        )
    try:
        resp = requests.post(
            f"{RAZORPAY_API}/orders",
            auth=(key_id, key_secret),
            json={
                "amount": amount_paise,
                "currency": "INR",
                "receipt": receipt,
                "notes": notes,
            },
            timeout=20,
        )
        resp.raise_for_status()
        return resp.json()
    except requests.RequestException as exc:
        raise HTTPException(status_code=502, detail=f"Could not create payment order: {exc}")


def _razorpay_refund(razorpay_payment_id: str, amount_paise: Optional[int] = None) -> bool:
    """Issue a Razorpay refund (full amount when amount_paise is None). Never raises."""
    key_id, key_secret = _razorpay_keys()
    if not key_id or not key_secret or not razorpay_payment_id:
        return False
    try:
        payload = {"amount": amount_paise} if amount_paise else {}
        resp = requests.post(
            f"{RAZORPAY_API}/payments/{razorpay_payment_id}/refund",
            auth=(key_id, key_secret),
            json=payload,
            timeout=20,
        )
        return resp.ok
    except requests.RequestException:
        return False


class CreateOrderRequest(BaseModel):
    plan: str


class VerifyPaymentRequest(BaseModel):
    razorpay_order_id: str
    razorpay_payment_id: str
    razorpay_signature: str


@router.get("/config")
def payment_config(payload: dict = Depends(get_current_payload)):
    key_id, _ = _razorpay_keys()
    return {
        "key_id": key_id or None,
        "currency": "INR",
        "free_credits": FREE_CREDITS,
        "assessment_cost": ASSESSMENT_CREDIT_COST,
        "plans": {
            name: {
                "price_inr": p["price_inr"],
                "credits": p["credits"],
                "consultations": p["consultations"],
                "duration_days": p["duration_days"],
            }
            for name, p in PLANS.items()
        },
        "legal_consultation_prices": {
            "0-5 years": 1599,
            "6-10 years": 2599,
            "10+ years": 4599,
        },
        "configured": payments_configured(),
    }


@router.get("/status")
def payment_status(payload: dict = Depends(get_current_payload)):
    user_id = int(payload.get("sub"))
    with get_connection() as connection:
        with connection.cursor(row_factory=dict_row) as cursor:
            balance = credit_balance(cursor, user_id)
            sub = active_subscription(cursor, user_id)

    sub_info = None
    if sub:
        sub_info = {
            "plan": sub["plan"],
            "status": sub["status"],
            "credits_granted": sub["credits_granted"],
            "consultations_allowance": sub["consultations_allowance"],
            "consultations_used": sub["consultations_used"],
            "consultations_remaining": max(
                0, sub["consultations_allowance"] - sub["consultations_used"]
            ),
            "expires_at": sub["expires_at"].isoformat() if sub.get("expires_at") else None,
        }

    return {
        "credit_balance": balance,
        "free_credits_grant": FREE_CREDITS,
        "assessment_cost": ASSESSMENT_CREDIT_COST,
        "subscription": sub_info,
        "is_paid_subscriber": sub_info is not None,
        "payment_configured": payments_configured(),
    }


@router.post("/create-order")
def create_order(
    data: CreateOrderRequest,
    payload: dict = Depends(get_current_payload),
):
    plan = (data.plan or "").strip().lower()
    if plan not in PLANS:
        raise HTTPException(status_code=400, detail="Invalid plan. Choose 'premium' or 'institution'.")

    user_id = int(payload.get("sub"))
    plan_cfg = PLANS[plan]
    receipt = f"drishti_{user_id}_{plan}_{int(datetime.now(timezone.utc).timestamp())}"

    order = _create_razorpay_order(
        plan_cfg["price_inr"] * 100,
        receipt,
        {"user_id": str(user_id), "plan": plan, "product": "drishti_subscription"},
    )

    with get_connection() as connection:
        with connection.cursor(row_factory=dict_row) as cursor:
            cursor.execute(
                """
                INSERT INTO payments (user_id, amount, status, kind, plan, razorpay_order_id)
                VALUES (%s, %s, 'pending', 'subscription', %s, %s)
                RETURNING id
                """,
                (user_id, plan_cfg["price_inr"], plan, order["id"]),
            )
            cursor.fetchone()

    key_id, _ = _razorpay_keys()
    return {
        "order_id": order["id"],
        "key_id": key_id,
        "amount": order["amount"],
        "currency": order["currency"],
        "plan": plan,
        "price_inr": plan_cfg["price_inr"],
        "credits": plan_cfg["credits"],
        "consultations": plan_cfg["consultations"],
    }


@router.post("/verify")
def verify_payment(
    data: VerifyPaymentRequest,
    payload: dict = Depends(get_current_payload),
):
    _, key_secret = _razorpay_keys()
    if not key_secret:
        raise HTTPException(status_code=503, detail="Payments are not configured.")

    expected = hmac.new(
        key_secret.encode(),
        f"{data.razorpay_order_id}|{data.razorpay_payment_id}".encode(),
        hashlib.sha256,
    ).hexdigest()

    if not hmac.compare_digest(expected, data.razorpay_signature):
        raise HTTPException(status_code=400, detail="Payment signature verification failed.")

    entity = _fetch_payment_entity(data.razorpay_payment_id)
    payment_method, payment_method_info = (
        _method_fields(entity) if entity else (None, None)
    )
    payer_email = (entity or {}).get("email") or None
    payer_phone = _payer_phone((entity or {}).get("contact"))

    user_id = int(payload.get("sub"))
    with get_connection() as connection:
        with connection.cursor(row_factory=dict_row) as cursor:
            cursor.execute(
                """
                UPDATE payments
                SET status = 'paid',
                    razorpay_payment_id = %s,
                    payment_method = COALESCE(%s, payment_method),
                    payment_method_info = COALESCE(%s, payment_method_info),
                    payer_email = COALESCE(%s, payer_email),
                    payer_phone = COALESCE(%s, payer_phone)
                WHERE razorpay_order_id = %s
                  AND user_id = %s
                  AND status IN ('pending', 'failed')
                RETURNING id, plan, kind, amount
                """,
                (
                    data.razorpay_payment_id,
                    payment_method,
                    payment_method_info,
                    payer_email,
                    payer_phone,
                    data.razorpay_order_id,
                    user_id,
                ),
            )
            updated = cursor.fetchone()
            if not updated:
                # Webhook may have already fulfilled this order — return idempotent success
                cursor.execute(
                    """
                    SELECT id, plan, kind, amount, status, receipt_no
                    FROM payments
                    WHERE razorpay_order_id = %s AND user_id = %s
                    """,
                    (data.razorpay_order_id, user_id),
                )
                existing_pay = cursor.fetchone()
                if existing_pay and existing_pay.get("status") == "paid":
                    return {
                        "message": "Payment already confirmed.",
                        "kind": existing_pay.get("kind") or "subscription",
                        "plan": existing_pay.get("plan"),
                        "payment_id": existing_pay["id"],
                        "receipt_no": existing_pay.get("receipt_no"),
                        "amount": float(existing_pay["amount"]) if existing_pay.get("amount") is not None else None,
                        "already_processed": True,
                        "payer_email": payer_email,
                        "payer_phone": payer_phone,
                    }
                raise HTTPException(status_code=404, detail="Payment order not found")

            payment_id = updated["id"]
            kind = updated.get("kind") or "subscription"
            consult_ctx = None
            reschedule_ctx = None
            plan_cfg = expires_at = receipt_no = plan = None
            if kind == "consultation":
                consult_ctx = _activate_consultation_payment(cursor, updated)
                consult_id = consult_ctx["consultation_id"] if consult_ctx else None
            elif kind == "consultation_reschedule":
                reschedule_ctx = _activate_reschedule_payment(cursor, updated)
                consult_id = reschedule_ctx["consultation_id"] if reschedule_ctx else None
            else:
                plan_cfg, expires_at, receipt_no = _activate_subscription(
                    cursor,
                    user_id=user_id,
                    plan=updated.get("plan"),
                    order_id=data.razorpay_order_id,
                    payment_id=data.razorpay_payment_id,
                    payment_ref_id=updated["id"],
                )
                plan = (updated.get("plan") or "premium").lower()
                consult_id = None

    refunded = bool(
        (consult_ctx and consult_ctx.get("refunded"))
        or (reschedule_ctx and (reschedule_ctx.get("refunded") or reschedule_ctx.get("slot_taken")))
    )
    if not refunded:
        _dispatch_receipt_email(user_id, payment_id)
    if consult_ctx:
        if consult_ctx.get("refunded"):
            _dispatch_consultation_refund_email(consult_ctx)
        else:
            _dispatch_consultation_paid_emails(consult_ctx)
    if reschedule_ctx:
        if reschedule_ctx.get("refunded") or reschedule_ctx.get("slot_taken"):
            _dispatch_reschedule_refund_email(reschedule_ctx)
        else:
            _dispatch_reschedule_paid_email(reschedule_ctx)

    if consult_ctx is not None and consult_ctx.get("refunded"):
        return {
            "message": "This consultation was cancelled — your payment has been refunded.",
            "kind": "consultation",
            "consultation_id": consult_ctx["consultation_id"],
            "refunded": True,
            "payment_id": payment_id,
            "payer_email": payer_email,
            "payer_phone": payer_phone,
        }

    if reschedule_ctx is not None and (reschedule_ctx.get("refunded") or reschedule_ctx.get("slot_taken")):
        return {
            "message": "The requested slot was no longer available — your reschedule fee has been refunded.",
            "kind": "consultation_reschedule",
            "consultation_id": reschedule_ctx["consultation_id"],
            "refunded": True,
            "payment_id": payment_id,
            "payer_email": payer_email,
            "payer_phone": payer_phone,
        }

    if consult_ctx is not None:
        return {
            "message": "Consultation payment received — your request is now with the advisor.",
            "kind": "consultation",
            "consultation_id": consult_id,
            "payment_id": payment_id,
            "amount": float(updated["amount"]) if updated.get("amount") is not None else None,
            "payer_email": payer_email,
            "payer_phone": payer_phone,
        }

    if reschedule_ctx is not None:
        return {
            "message": "Reschedule fee paid — your consultation has been moved to the new slot.",
            "kind": "consultation_reschedule",
            "consultation_id": consult_id,
            "payment_id": payment_id,
            "amount": float(updated["amount"]) if updated.get("amount") is not None else None,
            "payer_email": payer_email,
            "payer_phone": payer_phone,
        }

    return {
        "message": f"{plan.title()} plan activated — {plan_cfg['credits']} credits added.",
        "kind": "subscription",
        "plan": plan,
        "credits_added": plan_cfg["credits"],
        "consultations_allowance": plan_cfg["consultations"],
        "expires_at": expires_at.isoformat(),
        "payment_id": payment_id,
        "receipt_no": receipt_no,
        "amount": PLANS[plan]["price_inr"],
        "payer_email": payer_email,
        "payer_phone": payer_phone,
    }


def _activate_subscription(
    cursor,
    user_id: int,
    plan: Optional[str],
    order_id: str,
    payment_id: str,
    payment_ref_id: int,
):
    """Activate/extend the subscription and deposit plan credits into the ledger.
    Must run inside the caller's transaction. Idempotent per payment row."""
    plan = (plan or "premium").lower()
    if plan not in PLANS:
        plan = "premium"
    plan_cfg = PLANS[plan]

    cursor.execute(
        """
        SELECT expires_at, consultations_allowance, consultations_used
        FROM subscriptions
        WHERE user_id = %s AND status = 'active' AND expires_at > NOW()
        ORDER BY expires_at DESC
        LIMIT 1
        """,
        (user_id,),
    )
    existing = cursor.fetchone()
    base = existing["expires_at"] if existing else datetime.now(timezone.utc)
    if base.tzinfo is None:
        base = base.replace(tzinfo=timezone.utc)
    expires_at = base + timedelta(days=plan_cfg["duration_days"])
    carry_over_consults = (
        max(0, int(existing.get("consultations_allowance") or 0) - int(existing.get("consultations_used") or 0))
        if existing else 0
    )
    total_consults_allowance = plan_cfg["consultations"] + carry_over_consults

    cursor.execute(
        """
        UPDATE subscriptions
        SET status = 'expired'
        WHERE user_id = %s AND status = 'active'
        """,
        (user_id,),
    )
    cursor.execute(
        """
        INSERT INTO subscriptions (
            user_id, plan, razorpay_order_id, razorpay_payment_id,
            status, credits_granted, consultations_allowance,
            consultations_used, started_at, expires_at
        )
        VALUES (%s, %s, %s, %s, 'active', %s, %s, 0, NOW(), %s)
        """,
        (
            user_id, plan, order_id, payment_id,
            plan_cfg["credits"], total_consults_allowance, expires_at,
        ),
    )

    cursor.execute(
        """
        INSERT INTO credit_ledger (user_id, delta, reason, reference_type, reference_id)
        VALUES (%s, %s, 'subscription', 'payment', %s)
        """,
        (user_id, plan_cfg["credits"], payment_ref_id),
    )

    # Receipt number for this payment (same scheme will serve legal consults later)
    receipt_no = f"DRI-{datetime.now(timezone.utc).year}-{payment_ref_id:05d}"
    cursor.execute(
        "UPDATE payments SET receipt_no = %s WHERE id = %s AND receipt_no IS NULL",
        (receipt_no, payment_ref_id),
    )
    return plan_cfg, expires_at, receipt_no


def _wants_consult_email(prefs) -> bool:
    if not isinstance(prefs, dict):
        return True
    val = prefs.get("notify_consultations")
    return True if val is None else bool(val)


def _activate_consultation_payment(cursor, payment_row: dict) -> Optional[dict]:
    """A paid 'consultation' payment flips its awaiting_payment consultation to
    'requested'. Must run inside the caller's transaction. Returns context for
    notification emails, or None if no matching consultation exists."""
    cursor.execute(
        """
        UPDATE consultations
        SET status = 'requested'
        WHERE payment_id = %s AND status = 'awaiting_payment'
        RETURNING id, user_id, advisor_id, assessment_id, query, scheduled_at,
                  timezone, time_slot, fee_amount
        """,
        (payment_row["id"],),
    )
    consult = cursor.fetchone()
    if not consult:
        # The client may have cancelled while the checkout was still open.
        # Refund the payment instead of activating a cancelled consultation.
        cursor.execute(
            "SELECT razorpay_payment_id FROM payments WHERE id = %s",
            (payment_row["id"],),
        )
        pay = cursor.fetchone() or {}
        cursor.execute(
            """
            SELECT id, user_id, assessment_id FROM consultations
            WHERE payment_id = %s AND status = 'cancelled'
            ORDER BY id DESC LIMIT 1
            """,
            (payment_row["id"],),
        )
        cancelled = cursor.fetchone()
        if cancelled and pay.get("razorpay_payment_id"):
            if _razorpay_refund(pay["razorpay_payment_id"]):
                cursor.execute(
                    "UPDATE payments SET status = 'refunded' WHERE id = %s",
                    (payment_row["id"],),
                )
                cursor.execute(
                    "SELECT full_name, email, notification_prefs FROM users WHERE user_id = %s",
                    (cancelled["user_id"],),
                )
                client = cursor.fetchone() or {}
                assessment_name = "General query"
                if cancelled.get("assessment_id"):
                    cursor.execute(
                        "SELECT name FROM assessments WHERE id = %s",
                        (cancelled["assessment_id"],),
                    )
                    a_row = cursor.fetchone()
                    if a_row:
                        assessment_name = a_row["name"]
                return {
                    "consultation_id": cancelled["id"],
                    "refunded": True,
                    "client_email": client.get("email") or "",
                    "client_name": client.get("full_name") or "",
                    "notify_client": _wants_consult_email(client.get("notification_prefs")),
                    "assessment_name": assessment_name,
                    "amount": float(payment_row.get("amount") or 0),
                }
        return None

    receipt_no = f"DRI-{datetime.now(timezone.utc).year}-{payment_row['id']:05d}"
    cursor.execute(
        "UPDATE payments SET receipt_no = %s WHERE id = %s AND receipt_no IS NULL",
        (receipt_no, payment_row["id"]),
    )

    cursor.execute(
        """
        SELECT u.full_name, u.email, u.notification_prefs FROM users u WHERE u.user_id = %s
        """,
        (consult["user_id"],),
    )
    client = cursor.fetchone() or {}
    advisor = {}
    if consult.get("advisor_id"):
        cursor.execute(
            "SELECT full_name, email FROM users WHERE user_id = %s",
            (consult["advisor_id"],),
        )
        advisor = cursor.fetchone() or {}
    assessment_name = "General query"
    if consult.get("assessment_id"):
        cursor.execute(
            "SELECT name FROM assessments WHERE id = %s",
            (consult["assessment_id"],),
        )
        a_row = cursor.fetchone()
        if a_row:
            assessment_name = a_row["name"]

    sched = consult.get("scheduled_at")
    return {
        "consultation_id": consult["id"],
        "client_email": client.get("email") or "",
        "client_name": client.get("full_name") or "",
        "notify_client": _wants_consult_email(client.get("notification_prefs")),
        "advisor_email": advisor.get("email") or "",
        "advisor_name": advisor.get("full_name") or "",
        "assessment_name": assessment_name,
        "query": consult.get("query") or "",
        "scheduled_at": sched.strftime("%d %b %Y") if sched else "",
        "time_slot": consult.get("time_slot") or "",
        "receipt_no": receipt_no,
    }


def _activate_reschedule_payment(cursor, payment_row: dict) -> Optional[dict]:
    """A paid 'consultation_reschedule' payment applies the pending reschedule.
    Must run inside the caller's transaction. Returns email context or None."""
    cursor.execute(
        """
        SELECT id, user_id, advisor_id, assessment_id, slot_id,
               pending_slot_id, pending_scheduled_at, pending_time_slot,
               pending_timezone, reschedule_count
        FROM consultations
        WHERE reschedule_fee_payment_id = %s
          AND status = 'scheduled'
          AND reschedule_requested_by = 'user'
        ORDER BY id DESC LIMIT 1
        """,
        (payment_row["id"],),
    )
    consult = cursor.fetchone()
    if not consult:
        return None

    new_slot_id = consult.get("pending_slot_id")
    new_dt = consult.get("pending_scheduled_at")
    new_slot_label = consult.get("pending_time_slot") or ""
    new_tz = consult.get("pending_timezone") or "Asia/Kolkata"

    # Release the old slot, occupy the new one. If the pending slot was taken
    # in the meantime, refund the reschedule fee instead.
    if new_slot_id:
        cursor.execute(
            "SELECT status FROM advisor_slots WHERE id = %s FOR UPDATE",
            (new_slot_id,),
        )
        slot_state = cursor.fetchone()
        if not slot_state or slot_state["status"] != "available":
            cursor.execute(
                "SELECT razorpay_payment_id FROM payments WHERE id = %s",
                (payment_row["id"],),
            )
            pay = cursor.fetchone() or {}
            refunded = False
            if pay.get("razorpay_payment_id"):
                refunded = _razorpay_refund(pay["razorpay_payment_id"])
            if refunded:
                cursor.execute(
                    "UPDATE payments SET status = 'refunded' WHERE id = %s",
                    (payment_row["id"],),
                )
            cursor.execute(
                """
                UPDATE consultations
                SET pending_slot_id = NULL, pending_scheduled_at = NULL,
                    pending_time_slot = NULL, pending_timezone = NULL,
                    reschedule_requested_by = NULL,
                    reschedule_fee_payment_id = NULL
                WHERE id = %s
                """,
                (consult["id"],),
            )
            cursor.execute(
                "SELECT full_name, email, notification_prefs FROM users WHERE user_id = %s",
                (consult["user_id"],),
            )
            client = cursor.fetchone() or {}
            return {
                "consultation_id": consult["id"],
                "refunded": refunded,
                "slot_taken": True,
                "client_email": client.get("email") or "",
                "client_name": client.get("full_name") or "",
                "notify_client": _wants_consult_email(client.get("notification_prefs")),
                "assessment_name": "General query",
                "amount": float(payment_row.get("amount") or 0),
            }

    if consult.get("slot_id"):
        cursor.execute(
            "UPDATE advisor_slots SET status='available', consultation_id=NULL WHERE id=%s AND consultation_id=%s",
            (consult["slot_id"], consult["id"]),
        )
    if new_slot_id:
        cursor.execute(
            "UPDATE advisor_slots SET status='booked', consultation_id=%s WHERE id=%s",
            (consult["id"], new_slot_id),
        )

    cursor.execute(
        """
        UPDATE consultations
        SET scheduled_at = COALESCE(%s, scheduled_at),
            time_slot = COALESCE(%s, time_slot),
            timezone = COALESCE(%s, timezone),
            slot_id = COALESCE(%s, slot_id),
            reschedule_count = reschedule_count + 1,
            pending_slot_id = NULL, pending_scheduled_at = NULL,
            pending_time_slot = NULL, pending_timezone = NULL,
            reschedule_requested_by = NULL,
            responded_at = COALESCE(responded_at, NOW())
        WHERE id = %s
        """,
        (new_dt, new_slot_label or None, new_tz, new_slot_id, consult["id"]),
    )

    receipt_no = f"DRI-{datetime.now(timezone.utc).year}-{payment_row['id']:05d}"
    cursor.execute(
        "UPDATE payments SET receipt_no = %s WHERE id = %s AND receipt_no IS NULL",
        (receipt_no, payment_row["id"]),
    )

    cursor.execute(
        "SELECT full_name, email, notification_prefs FROM users WHERE user_id = %s",
        (consult["user_id"],),
    )
    client = cursor.fetchone() or {}
    advisor = {}
    if consult.get("advisor_id"):
        cursor.execute(
            "SELECT full_name, email FROM users WHERE user_id = %s",
            (consult["advisor_id"],),
        )
        advisor = cursor.fetchone() or {}
    assessment_name = "General query"
    if consult.get("assessment_id"):
        cursor.execute(
            "SELECT name FROM assessments WHERE id = %s",
            (consult["assessment_id"],),
        )
        a_row = cursor.fetchone()
        if a_row:
            assessment_name = a_row["name"]

    sched_str = new_dt.strftime("%d %b %Y, %H:%M UTC") if new_dt else ""
    return {
        "consultation_id": consult["id"],
        "client_email": client.get("email") or "",
        "client_name": client.get("full_name") or "",
        "notify_client": _wants_consult_email(client.get("notification_prefs")),
        "advisor_name": advisor.get("full_name") or "",
        "assessment_name": assessment_name,
        "scheduled_at": sched_str,
        "time_slot": new_slot_label,
        "receipt_no": receipt_no,
    }


def _dispatch_reschedule_refund_email(ctx: dict) -> None:
    """Reschedule fee refunded because the requested slot was taken."""
    if not ctx.get("notify_client", True):
        return
    def _work():
        try:
            from app.email_service import send_consultation_update_email
            send_consultation_update_email(
                ctx["client_email"], ctx["client_name"], ctx.get("assessment_name") or "General query",
                "scheduled",
                advisor_response=(
                    f"The slot you paid to reschedule to was taken before payment cleared. "
                    f"₹{ctx.get('amount') or 0:,.2f} has been refunded to your original payment method. "
                    "Your consultation remains at its original time — please reschedule again."
                ),
            )
        except Exception as exc:
            logger.warning("Reschedule-refund email failed: %s", exc)

    threading.Thread(target=_work, daemon=True).start()


def _dispatch_reschedule_paid_email(ctx: dict) -> None:
    if not ctx.get("notify_client", True):
        return
    def _work():
        try:
            from app.email_service import send_consultation_update_email
            send_consultation_update_email(
                ctx["client_email"], ctx["client_name"], ctx["assessment_name"],
                "scheduled",
                advisor_name=ctx["advisor_name"],
                scheduled_at=ctx["scheduled_at"],
                time_slot=ctx["time_slot"],
                advisor_response=(
                    "Your paid reschedule is confirmed — the consultation has been "
                    "moved to the new time shown above."
                ),
            )
        except Exception as exc:
            logger.warning("Reschedule-paid email failed: %s", exc)

    threading.Thread(target=_work, daemon=True).start()


def _dispatch_consultation_refund_email(ctx: dict) -> None:
    """Tell the user their late consultation payment was auto-refunded."""
    if not ctx.get("notify_client", True):
        return
    def _work():
        try:
            from app.email_service import send_consultation_update_email
            send_consultation_update_email(
                ctx["client_email"], ctx["client_name"], ctx["assessment_name"],
                "cancelled",
                advisor_response=(
                    f"Your payment of ₹{ctx.get('amount') or 0:,.2f} arrived after the "
                    "consultation was cancelled, so it has been refunded to your original "
                    "payment method. No consultation was booked."
                ),
            )
        except Exception as exc:
            logger.warning("Consultation-refund email failed: %s", exc)

    threading.Thread(target=_work, daemon=True).start()


def _dispatch_consultation_paid_emails(ctx: dict) -> None:
    """User confirmation + advisor alert after a paid consultation is confirmed."""
    def _work():
        try:
            from app.email_service import (
                send_consultation_advisor_email,
                send_consultation_requested_email,
            )
            if ctx.get("notify_client", True):
                send_consultation_requested_email(
                    ctx["client_email"], ctx["client_name"], ctx["assessment_name"],
                    ctx["advisor_name"], scheduled_at=ctx["scheduled_at"],
                    time_slot=ctx["time_slot"],
                )
            send_consultation_advisor_email(
                ctx["advisor_email"], ctx["advisor_name"],
                ctx["client_name"] or "A DRISHTI client",
                ctx["assessment_name"], ctx["query"],
            )
        except Exception as exc:
            logger.warning("Consultation-paid emails failed: %s", exc)

    threading.Thread(target=_work, daemon=True).start()


def _plan_credits(plan: Optional[str]) -> int:
    return PLANS.get((plan or "premium").lower(), PLANS["premium"])["credits"]


def _dispatch_payment_failed_email(order_id: str) -> None:
    """Email the order owner that their payment attempt failed. Never blocks the webhook."""
    def _work():
        try:
            with get_connection() as connection:
                with connection.cursor(row_factory=dict_row) as cursor:
                    cursor.execute(
                        """
                        SELECT p.plan, p.amount, u.email, u.full_name
                        FROM payments p
                        JOIN users u ON u.user_id = p.user_id
                        WHERE p.razorpay_order_id = %s
                        ORDER BY p.created_at DESC
                        LIMIT 1
                        """,
                        (order_id,),
                    )
                    row = cursor.fetchone()
            if row and row.get("email"):
                send_payment_failed_email(
                    row["email"],
                    row.get("full_name") or "",
                    plan_name=row.get("plan") or "",
                    amount_inr=float(row.get("amount") or 0),
                )
        except Exception as exc:
            logger.warning("Payment-failed email dispatch failed for order %s: %s", order_id, exc)

    threading.Thread(target=_work, daemon=True).start()


def _receipt_dict(row: dict) -> dict:
    kind = row.get("kind") or "subscription"
    plan = (row.get("plan") or "").lower() or None
    created = row.get("created_at")
    plan_cfg = PLANS.get(plan or "", {})
    return {
        "id": row["id"],
        "receipt_no": row.get("receipt_no"),
        "kind": kind,
        "plan": plan,
        "plan_name": (
            "Legal Consultation" if kind == "consultation"
            else "Reschedule Fee" if kind == "consultation_reschedule"
            else (plan.title() if plan else None)
        ),
        "amount": row.get("amount"),
        "currency": "INR",
        "status": row.get("status"),
        "credits": plan_cfg.get("credits"),
        "consultations": plan_cfg.get("consultations"),
        "payment_method": row.get("payment_method"),
        "payment_method_info": row.get("payment_method_info"),
        "razorpay_order_id": row.get("razorpay_order_id"),
        "razorpay_payment_id": row.get("razorpay_payment_id"),
        "payer_email": row.get("payer_email"),
        "payer_phone": row.get("payer_phone"),
        "created_at": created.isoformat() if created else None,
        "paid_at": created.isoformat() if created and row.get("status") == "paid" else None,
    }


def _dispatch_receipt_email(user_id: int, payment_id: int) -> None:
    """Send the receipt email in a background thread — never blocks payment flow."""
    def _work():
        try:
            with get_connection() as connection:
                with connection.cursor(row_factory=dict_row) as cursor:
                    cursor.execute("SELECT * FROM payments WHERE id = %s", (payment_id,))
                    payment = cursor.fetchone()
                    cursor.execute(
                        "SELECT full_name, email FROM users WHERE user_id = %s",
                        (user_id,),
                    )
                    user = cursor.fetchone() or {}
            if payment and user.get("email"):
                send_payment_receipt_email(
                    user["email"],
                    user.get("full_name") or "",
                    _receipt_dict(payment),
                )
        except Exception as exc:
            logger.warning("Receipt email dispatch failed for payment %s: %s", payment_id, exc)

    threading.Thread(target=_work, daemon=True).start()


@router.post("/webhook")
async def razorpay_webhook(request: Request):
    """Razorpay server-to-server callback. Verifies X-Razorpay-Signature with the
    webhook secret, then fulfils the order even if the user closed the checkout tab.
    Configure in Razorpay Dashboard -> Webhooks with events payment.captured & order.paid."""
    webhook_secret = (os.getenv("RAZORPAY_WEBHOOK_SECRET") or "").strip()
    if not webhook_secret:
        raise HTTPException(status_code=503, detail="Payment webhook is not configured.")

    body = await request.body()
    signature = request.headers.get("x-razorpay-signature", "")
    expected = hmac.new(webhook_secret.encode(), body, hashlib.sha256).hexdigest()
    if not hmac.compare_digest(expected, signature):
        raise HTTPException(status_code=400, detail="Invalid webhook signature.")

    try:
        event = json.loads(body)
    except (ValueError, TypeError):
        raise HTTPException(status_code=400, detail="Invalid webhook payload.")

    event_type = event.get("event") or ""
    payload = event.get("payload") or {}

    order_id = None
    payment_id = None
    webhook_method = None
    webhook_method_info = None
    payer_email = None
    payer_phone = None
    if event_type == "payment.captured":
        entity = (payload.get("payment") or {}).get("entity") or {}
        order_id = entity.get("order_id")
        payment_id = entity.get("id")
        webhook_method, webhook_method_info = _method_fields(entity)
        payer_email = entity.get("email") or None
        payer_phone = _payer_phone(entity.get("contact"))
    elif event_type == "order.paid":
        order_entity = (payload.get("order") or {}).get("entity") or {}
        payment_entity = (payload.get("payment") or {}).get("entity") or {}
        order_id = order_entity.get("id") or payment_entity.get("order_id")
        payment_id = payment_entity.get("id")
        webhook_method, webhook_method_info = _method_fields(payment_entity)
        payer_email = payment_entity.get("email") or None
        payer_phone = _payer_phone(payment_entity.get("contact"))
    elif event_type == "payment.failed":
        entity = (payload.get("payment") or {}).get("entity") or {}
        order_id = entity.get("order_id")

    if not order_id:
        return {"status": "ignored", "event": event_type}

    if event_type == "payment.failed":
        # Notify the user; leave the order pending so a retry can still succeed.
        _dispatch_payment_failed_email(order_id)
        return {"status": "notified", "event": event_type}

    with get_connection() as connection:
        with connection.cursor(row_factory=dict_row) as cursor:
            if not webhook_method and payment_id:
                entity = _fetch_payment_entity(payment_id)
                if entity:
                    webhook_method, webhook_method_info = _method_fields(entity)
                    payer_email = payer_email or entity.get("email")
                    payer_phone = payer_phone or _payer_phone(entity.get("contact"))

            cursor.execute(
                """
                UPDATE payments
                SET status = 'paid',
                    razorpay_payment_id = COALESCE(%s, razorpay_payment_id),
                    payment_method = COALESCE(%s, payment_method),
                    payment_method_info = COALESCE(%s, payment_method_info),
                    payer_email = COALESCE(%s, payer_email),
                    payer_phone = COALESCE(%s, payer_phone)
                WHERE razorpay_order_id = %s
                  AND status IN ('pending', 'failed')
                RETURNING id, user_id, plan, kind, amount
                """,
                (payment_id, webhook_method, webhook_method_info, payer_email, payer_phone, order_id),
            )
            updated = cursor.fetchone()
            if not updated:
                # Already fulfilled (e.g. via /verify) — acknowledge, don't double-grant
                return {"status": "already_processed", "order_id": order_id}

            fulfilled_user_id = int(updated["user_id"])
            fulfilled_payment_id = updated["id"]
            kind = updated.get("kind") or "subscription"
            consult_ctx = None
            reschedule_ctx = None
            receipt_no = None
            if kind == "consultation":
                consult_ctx = _activate_consultation_payment(cursor, updated)
            elif kind == "consultation_reschedule":
                reschedule_ctx = _activate_reschedule_payment(cursor, updated)
            else:
                _, _, receipt_no = _activate_subscription(
                    cursor,
                    user_id=fulfilled_user_id,
                    plan=updated.get("plan"),
                    order_id=order_id,
                    payment_id=payment_id or "",
                    payment_ref_id=updated["id"],
                )

    refunded = bool(
        (consult_ctx and consult_ctx.get("refunded"))
        or (reschedule_ctx and (reschedule_ctx.get("refunded") or reschedule_ctx.get("slot_taken")))
    )
    if not refunded:
        _dispatch_receipt_email(fulfilled_user_id, fulfilled_payment_id)
    if consult_ctx:
        if consult_ctx.get("refunded"):
            _dispatch_consultation_refund_email(consult_ctx)
        else:
            _dispatch_consultation_paid_emails(consult_ctx)
    if reschedule_ctx:
        if reschedule_ctx.get("refunded") or reschedule_ctx.get("slot_taken"):
            _dispatch_reschedule_refund_email(reschedule_ctx)
        else:
            _dispatch_reschedule_paid_email(reschedule_ctx)
    return {
        "status": "fulfilled",
        "order_id": order_id,
        "receipt_no": receipt_no,
        "kind": updated.get("kind") or "subscription",
        "refunded": refunded,
    }


class ReportFailureRequest(BaseModel):
    order_id: str


@router.post("/report-failure")
def report_payment_failure(
    data: ReportFailureRequest,
    payload: dict = Depends(get_current_payload),
):
    """Frontend fallback: browser saw payment.failed, ask us to email the user.
    The Razorpay webhook covers the same event when configured; this keeps
    failure emails working without one (e.g. localhost/dev)."""
    user_id = int(payload.get("sub"))
    with get_connection() as connection:
        with connection.cursor() as cursor:
            cursor.execute(
                """
                SELECT 1 FROM payments
                WHERE razorpay_order_id = %s AND user_id = %s
                """,
                (data.order_id, user_id),
            )
            if not cursor.fetchone():
                raise HTTPException(status_code=404, detail="Order not found")
            # Mark the attempt failed so it shows in payment history. Verify and
            # the webhook still accept 'failed' orders, so a retry on the same
            # order can still flip it to paid.
            cursor.execute(
                "UPDATE payments SET status = 'failed' WHERE razorpay_order_id = %s AND status = 'pending'",
                (data.order_id,),
            )
    _dispatch_payment_failed_email(data.order_id)
    return {"status": "notified"}


@router.get("/history")
def payment_history(payload: dict = Depends(get_current_payload)):
    """All payments made by the current user (subscriptions now, legal consults later)."""
    user_id = int(payload.get("sub"))
    with get_connection() as connection:
        with connection.cursor(row_factory=dict_row) as cursor:
            cursor.execute(
                """
                SELECT * FROM payments
                WHERE user_id = %s
                ORDER BY created_at DESC
                """,
                (user_id,),
            )
            rows = cursor.fetchall()
    return {"payments": [_receipt_dict(r) for r in rows]}


@router.get("/payer-details")
def payer_details(payload: dict = Depends(get_current_payload)):
    """Latest paid payment's payer email/phone — used to offer saving them to the profile."""
    user_id = int(payload.get("sub"))
    with get_connection() as connection:
        with connection.cursor(row_factory=dict_row) as cursor:
            cursor.execute(
                """
                SELECT id, payer_email, payer_phone, created_at
                FROM payments
                WHERE user_id = %s
                  AND status = 'paid'
                  AND (payer_email IS NOT NULL OR payer_phone IS NOT NULL)
                ORDER BY created_at DESC
                LIMIT 1
                """,
                (user_id,),
            )
            row = cursor.fetchone()
            cursor.execute("SELECT phone FROM users WHERE user_id = %s", (user_id,))
            user = cursor.fetchone() or {}
    if not row:
        return {"payer_email": None, "payer_phone": None, "profile_phone": user.get("phone")}
    created = row.get("created_at")
    return {
        "payment_id": row["id"],
        "payer_email": row.get("payer_email"),
        "payer_phone": row.get("payer_phone"),
        "paid_at": created.isoformat() if created else None,
        "profile_phone": user.get("phone"),
    }


class UsePayerPhoneRequest(BaseModel):
    payment_id: Optional[int] = None


@router.post("/use-payer-phone")
def use_payer_phone(
    data: UsePayerPhoneRequest,
    payload: dict = Depends(get_current_payload),
):
    """Save the phone used at checkout onto the user's profile (explicit user opt-in)."""
    user_id = int(payload.get("sub"))
    with get_connection() as connection:
        with connection.cursor(row_factory=dict_row) as cursor:
            if data.payment_id:
                cursor.execute(
                    """
                    SELECT payer_phone FROM payments
                    WHERE id = %s AND user_id = %s AND status = 'paid'
                    """,
                    (data.payment_id, user_id),
                )
            else:
                cursor.execute(
                    """
                    SELECT payer_phone FROM payments
                    WHERE user_id = %s AND status = 'paid' AND payer_phone IS NOT NULL
                    ORDER BY created_at DESC
                    LIMIT 1
                    """,
                    (user_id,),
                )
            row = cursor.fetchone()
            phone = _payer_phone((row or {}).get("payer_phone"))
            if not phone:
                raise HTTPException(status_code=404, detail="No valid payment phone found")
            cursor.execute(
                "UPDATE users SET phone = %s WHERE user_id = %s RETURNING phone",
                (phone, user_id),
            )
            updated = cursor.fetchone()
    return {"phone": updated["phone"] if updated else phone}


@router.get("/{payment_id}/receipt")
def payment_receipt(
    payment_id: int,
    payload: dict = Depends(get_current_payload),
):
    """Receipt detail for a single payment — used by the on-screen receipt view."""
    user_id = int(payload.get("sub"))
    role = payload.get("role")
    with get_connection() as connection:
        with connection.cursor(row_factory=dict_row) as cursor:
            if role == "admin":
                cursor.execute("SELECT * FROM payments WHERE id = %s", (payment_id,))
            else:
                cursor.execute(
                    "SELECT * FROM payments WHERE id = %s AND user_id = %s",
                    (payment_id, user_id),
                )
            row = cursor.fetchone()
    if not row:
        raise HTTPException(status_code=404, detail="Payment not found")
    return _receipt_dict(row)


@router.post("/cancel-subscription")
def cancel_subscription(payload: dict = Depends(get_current_payload)):
    """Cancel the signed-in user's currently active subscription."""
    user_id = int(payload.get("sub"))
    with get_connection() as connection:
        with connection.cursor(row_factory=dict_row) as cursor:
            cursor.execute(
                """
                UPDATE subscriptions
                SET status = 'cancelled'
                WHERE user_id = %s
                  AND status = 'active'
                  AND expires_at > NOW()
                RETURNING id, plan, status, expires_at
                """,
                (user_id,),
            )
            cancelled = cursor.fetchone()

    if not cancelled:
        raise HTTPException(
            status_code=404,
            detail="No active subscription found to cancel.",
        )

    return {
        "message": f"Your {cancelled['plan'].capitalize()} subscription has been cancelled.",
        "subscription": {
            "id": cancelled["id"],
            "plan": cancelled["plan"],
            "status": cancelled["status"],
            "expires_at": cancelled["expires_at"].isoformat() if cancelled.get("expires_at") else None,
        },
    }


# ---------------------------------------------------------------------------
# Subscription expiry reminders
# ---------------------------------------------------------------------------

REMINDER_DAYS_BEFORE = 3


def _send_expiry_reminders() -> None:
    """Email users whose active subscription expires within REMINDER_DAYS_BEFORE days."""
    with get_connection() as connection:
        with connection.cursor(row_factory=dict_row) as cursor:
            cursor.execute(
                """
                SELECT s.id, s.plan, s.expires_at, u.email, u.full_name
                FROM subscriptions s
                JOIN users u ON u.user_id = s.user_id
                WHERE s.status = 'active'
                  AND s.expires_at > NOW()
                  AND s.expires_at <= NOW() + (%s || ' days')::interval
                  AND s.expiry_reminder_sent_at IS NULL
                """,
                (REMINDER_DAYS_BEFORE,),
            )
            rows = cursor.fetchall()
            for row in rows:
                expires_at = row.get("expires_at")
                days_left = max(1, (expires_at.date() - datetime.now(timezone.utc).date()).days) if expires_at else REMINDER_DAYS_BEFORE
                sent = send_subscription_reminder_email(
                    row["email"],
                    row.get("full_name") or "",
                    plan_name=row.get("plan") or "",
                    expires_at=expires_at.strftime("%d %b %Y") if expires_at else "",
                    days_left=days_left,
                )
                if sent:
                    cursor.execute(
                        "UPDATE subscriptions SET expiry_reminder_sent_at = NOW() WHERE id = %s",
                        (row["id"],),
                    )


def _expiry_reminder_loop() -> None:
    # First sweep shortly after boot, then hourly.
    time.sleep(120)
    while True:
        try:
            _send_expiry_reminders()
        except Exception as exc:
            logger.warning("Expiry reminder sweep failed: %s", exc)
        time.sleep(3600)


def start_expiry_reminder_loop() -> None:
    threading.Thread(target=_expiry_reminder_loop, daemon=True).start()
