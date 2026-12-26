"""Read-only learner answers: balance, progress, licence and documents."""

from datetime import date, datetime

from shared.channels.context import RequestContext
from shared.channels.events import Reply
from shared.client.errors import ApiClientError
from shared.client.schemas import BillingSummary, ProgressSummary
from shared.tools.catalogue import format_inr
from shared.tools.learner import (
    get_balance,
    licence_status,
    my_invoices,
    pending_documents,
    progress,
)
from shared.tools.lessons import IST, format_ist, upcoming_lessons
from telegram_bot.turn import LEARNER_MENU_CHOICES, Turn

_DOCUMENT_NAMES = {"identity": "ID proof", "address": "Address proof", "photo": "Photos"}


def _balance_text(summary: BillingSummary) -> str:
    lines = [
        "Fee summary:",
        f"• Total: {format_inr(summary.charged_paise)}",
        f"• Paid: {format_inr(summary.paid_paise)}",
        f"• Due: {format_inr(summary.due_paise)}",
    ]
    bills = [c.data for c in summary.charges if c.data.amount_paise]
    if bills:
        lines.append("\nBills:")
        for bill in bills[:8]:
            parts = []
            if bill.government_paise:
                parts.append(f"government fee {format_inr(bill.government_paise)}")
            if bill.gst_paise:
                parts.append(f"GST {format_inr(bill.gst_paise)}")
            detail = f" (includes {', '.join(parts)})" if parts else ""
            lines.append(f"• {bill.description}: {format_inr(bill.amount_paise)}{detail}")
    if summary.payments:
        lines.append("\nPayments:")
        for payment in summary.payments[:5]:
            when = (
                f"{payment.created_at.astimezone(IST):%d %b %Y}: " if payment.created_at else ""
            )
            method = f" ({payment.data.method})" if payment.data.method else ""
            lines.append(f"• {when}{format_inr(payment.data.amount_paise)}{method}")
    return "\n".join(lines)


def _progress_text(summary: ProgressSummary) -> str:
    lines = [
        f"Progress: {summary.completed_lessons}/{summary.total_lessons} lessons completed.",
        f"Booked: {summary.reserved_lessons}. Left to book: {summary.remaining_unreserved}.",
    ]
    for lesson in summary.recent_lessons:
        feedback = lesson.feedback
        parts = [f"{lesson.starts_at.astimezone(IST):%d %b}"]
        if feedback.skill:
            parts.append(f"{feedback.skill} {feedback.level}/5")
        if feedback.notes:
            parts.append(feedback.notes)
        if len(parts) > 1:
            lines.append("• " + " - ".join(parts))
    if summary.latest_practice is None:
        lines.append("Practice test: not taken yet. You can take it in the web portal.")
    else:
        verdict = "ready for the test" if summary.test_ready else "keep practising"
        score = summary.latest_practice
        lines.append(f"Practice test: {score.score}/{score.total}, {verdict}.")
    return "\n".join(lines)


async def _licence_text(turn: Turn, context: RequestContext) -> str:
    status = await licence_status(turn.client, context)
    if not status.items:
        return "No licence record yet. Please ask reception."
    case = status.items[0].data
    lines = [f"Licence stage: {case.stage.replace('_', ' ')}"]
    for label, value in (
        ("Issued", case.issued_on),
        ("Test eligible from", case.eligible_on),
        ("Expires", case.expires_on),
    ):
        if value:
            lines.append(f"• {label}: {date.fromisoformat(value):%d %b %Y}")
    if case.expires_on and case.stage != "passed":
        days = (date.fromisoformat(case.expires_on) - datetime.now(IST).date()).days
        if days < 0:
            lines.append("Your learner's licence has expired. Please contact the office.")
        elif days <= 30:
            lines.append(f"It expires in {days} days.")
    if case.stage == "booked":
        tests = [b for b in await upcoming_lessons(turn.client, context) if b.kind == "test"]
        for test in tests[:1]:
            car = f" in {test.vehicle_label}" if test.vehicle_label else ""
            lines.append(f"Driving test: {format_ist(test.starts_at)}{car}")
    return "\n".join(lines)


async def answer(turn: Turn, context: RequestContext, command: str) -> Reply:
    if command == "/balance":
        text = _balance_text(await get_balance(turn.client, context))
        try:
            invoices = (await my_invoices(turn.client, context)).items
        except ApiClientError:
            invoices = []  # The balance is still worth showing.
        if invoices:
            text += f"\n\nGST invoices: {len(invoices)}. Open them in the web portal."
    elif command == "/progress":
        text = _progress_text(await progress(turn.client, context))
    elif command == "/licence":
        text = await _licence_text(turn, context)
    else:
        missing = await pending_documents(turn.client, context)
        text = (
            "Please bring these to the office:\n"
            + "\n".join(f"• {_DOCUMENT_NAMES.get(kind, kind)}" for kind in missing)
            if missing
            else "All your documents have been received."
        )
    return Reply(text=text, choices=LEARNER_MENU_CHOICES)
