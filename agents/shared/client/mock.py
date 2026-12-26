"""Mock HTTPX transport backed by contracts/examples fixtures."""

import hashlib
import json
from pathlib import Path
from typing import Any

import httpx


def _load_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def _error_response(
    status_code: int,
    code: str,
    message: str,
    request_id: str = "req_mock",
) -> httpx.Response:
    return httpx.Response(
        status_code=status_code,
        json={
            "error": {
                "code": code,
                "message": message,
                "fields": {},
                "request_id": request_id,
            }
        },
    )


class FixtureMockTransport(httpx.AsyncBaseTransport):
    """Serve synthetic contract fixtures over httpx.AsyncClient for development checks."""

    def __init__(
        self,
        contracts_dir: Path,
        *,
        unavailable_slot_ids: set[str] | None = None,
        track_booked_slots: bool = True,
    ) -> None:
        self._contracts_dir = contracts_dir
        self._unavailable_slot_ids = set(unavailable_slot_ids or set())
        self._track_booked_slots = track_booked_slots
        self._booked_slot_ids: set[str] = set()
        self._idempotency_store: dict[str, tuple[str, dict[str, Any]]] = {}
        self._telegram_links: dict[str, str] = {}
        self._valid_link_codes: dict[str, str] = {
            "123456": "11111111-1111-5111-8111-111111111111",
        }
        self._valid_voice_codes: dict[tuple[str, str], str] = {
            ("+919876543210", "654321"): "11111111-1111-5111-8111-111111111111",
        }
        self._issued_tokens: dict[str, str] = {}
        self._enquiry_counter = 0
        self._notifications: list[dict[str, Any]] = [
            {
                "id": "44444444-4444-5444-8444-444444444444",
                "external_user_id": "777",
                "dedupe_key": "reminder:59ab839f:1",
                "message": "Reminder: Your driving lesson is tomorrow at 07:00 IST.",
            }
        ]
        self._acked_notifications: dict[str, dict[str, Any]] = {}

        self._health_success = _load_json(contracts_dir / "getHealth" / "success.json")
        self._courses_success = _load_json(contracts_dir / "listCourses" / "success.json")
        self._availability_success = _load_json(contracts_dir / "getAvailability" / "success.json")
        self._booking_success = _load_json(contracts_dir / "createBooking" / "success.json")
        self._booking_conflict = _load_json(contracts_dir / "createBooking" / "conflict.json")
        self._bookings: dict[str, dict[str, Any]] = {
            self._booking_success["id"]: {
                **self._booking_success,
                "cancellation_credit_cost": 0,
            }
        }

    def mark_slot_unavailable(self, slot_id: str) -> None:
        """Mark a slot ID as taken so subsequent booking attempts return 409."""
        self._unavailable_slot_ids.add(slot_id)

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path.rstrip("/")
        if path.startswith("/api/v1"):
            path = path[len("/api/v1") :] or "/"

        if request.method == "GET" and path == "/health":
            return httpx.Response(200, json=self._health_success)

        if request.method == "GET" and path == "/school":
            return httpx.Response(
                200,
                json={
                    "name": "ThirdGear Driving School",
                    "timezone": "Asia/Kolkata",
                    "phone": "+918012345678",
                    "address": "Indiranagar, Bengaluru",
                },
            )

        if request.method == "GET" and path == "/courses":
            return httpx.Response(200, json=self._courses_success)

        if request.method == "GET" and path.startswith("/courses/"):
            course_id = path.removeprefix("/courses/")
            for item in self._courses_success["items"]:
                if item["id"] == course_id:
                    return httpx.Response(200, json=item)
            return _error_response(404, "NOT_FOUND", f"Course {course_id} not found.")

        if request.method == "GET" and path == "/availability":
            if not request.headers.get("authorization"):
                return _error_response(401, "TOKEN_EXPIRED", "Missing bearer token.")
            slots = [
                slot
                for slot in self._availability_success["slots"]
                if slot["slot_id"] not in self._unavailable_slot_ids
                and slot["slot_id"] not in self._booked_slot_ids
            ]
            return httpx.Response(200, json={"slots": slots})

        if request.method == "POST" and path == "/bookings":
            return self._handle_create_booking(request)

        if request.method == "GET" and path == "/bookings":
            return self._handle_list_bookings(request)

        if request.method == "GET" and path.startswith("/bookings/"):
            return self._handle_get_booking(request, path.removeprefix("/bookings/"))

        if request.method == "POST" and path.startswith("/bookings/") and path.endswith("/reschedule"):
            booking_id = path.removeprefix("/bookings/").removesuffix("/reschedule")
            return self._handle_reschedule_booking(request, booking_id)

        if request.method == "POST" and path.startswith("/bookings/") and path.endswith("/cancel"):
            booking_id = path.removeprefix("/bookings/").removesuffix("/cancel")
            return self._handle_cancel_booking(request, booking_id)

        if request.method == "POST" and path == "/enquiries":
            return self._handle_create_enquiry(request)

        if request.method == "POST" and path == "/assistance":
            return self._handle_assistance(request)

        if request.method == "POST" and path == "/agent/link":
            return self._handle_agent_link(request)

        if request.method == "DELETE" and path == "/agent/link":
            return self._handle_agent_unlink(request)

        if request.method == "POST" and path == "/agent/session":
            return self._handle_agent_session(request)

        if request.method == "POST" and path == "/agent/notifications/claim":
            return self._handle_claim_notifications(request)

        if (
            request.method == "POST"
            and path.startswith("/agent/notifications/")
            and path.endswith("/ack")
        ):
            notif_id = path.removeprefix("/agent/notifications/").removesuffix("/ack")
            return self._handle_ack_notification(request, notif_id)

        if request.method == "GET" and path == "/me/billing":
            return self._handle_me_billing(request)

        if request.method == "GET" and path == "/me/profile":
            return self._handle_me_profile(request)

        if request.method == "GET" and path == "/me/enrollments":
            return self._handle_me_enrollments(request)

        if request.method == "GET" and path == "/me/progress":
            return self._handle_me_progress(request)

        if request.method == "GET" and path == "/me/licence":
            return self._handle_me_licence(request)

        if request.method == "GET" and path == "/me/documents":
            return self._handle_me_documents(request)

        return _error_response(404, "NOT_FOUND", f"No mock route for {request.method} {path}")

    def _handle_create_booking(self, request: httpx.Request) -> httpx.Response:
        if not request.headers.get("authorization"):
            return _error_response(401, "TOKEN_EXPIRED", "Missing bearer token.")

        idempotency_key = request.headers.get("idempotency-key")
        if not idempotency_key:
            return _error_response(422, "INVALID_INPUT", "Idempotency-Key header is required.")

        raw_body = request.content.decode("utf-8") if request.content else "{}"
        try:
            body = json.loads(raw_body)
        except ValueError:
            return _error_response(422, "INVALID_INPUT", "Request body must be valid JSON.")

        payload_hash = hashlib.sha256(
            json.dumps(body, sort_keys=True).encode("utf-8")
        ).hexdigest()

        if idempotency_key in self._idempotency_store:
            saved_hash, saved_response = self._idempotency_store[idempotency_key]
            if saved_hash != payload_hash:
                return _error_response(
                    409,
                    "KEY_REUSED",
                    "Idempotency-Key was already used with a different payload.",
                )
            return httpx.Response(201, json=saved_response)

        slot_id = body.get("slot_id")
        known_slot_ids = {s["slot_id"] for s in self._availability_success["slots"]}
        if (
            not slot_id
            or slot_id in self._unavailable_slot_ids
            or slot_id in self._booked_slot_ids
            or slot_id not in known_slot_ids
        ):
            return httpx.Response(409, json=self._booking_conflict)

        if self._track_booked_slots:
            self._booked_slot_ids.add(slot_id)
        self._idempotency_store[idempotency_key] = (payload_hash, self._booking_success)
        return httpx.Response(201, json=self._booking_success)

    def _parse_json_body(self, request: httpx.Request) -> dict[str, Any] | None:
        raw_body = request.content.decode("utf-8") if request.content else "{}"
        try:
            data = json.loads(raw_body)
            return data if isinstance(data, dict) else None
        except ValueError:
            return None

    def _handle_create_enquiry(self, request: httpx.Request) -> httpx.Response:
        idempotency_key = request.headers.get("idempotency-key")
        if not idempotency_key:
            return _error_response(422, "INVALID_INPUT", "Idempotency-Key header is required.")

        body = self._parse_json_body(request)
        if body is None or not body.get("consent_given"):
            return _error_response(422, "INVALID_INPUT", "Explicit consent is required.")

        payload_hash = hashlib.sha256(
            json.dumps(body, sort_keys=True).encode("utf-8")
        ).hexdigest()
        scoped_key = f"enquiries:{idempotency_key}"
        if scoped_key in self._idempotency_store:
            saved_hash, saved_response = self._idempotency_store[scoped_key]
            if saved_hash != payload_hash:
                return _error_response(409, "KEY_REUSED", "Idempotency-Key reused.")
            return httpx.Response(201, json=saved_response)

        self._enquiry_counter += 1
        response_data = {
            "id": f"22222222-2222-5222-8222-{self._enquiry_counter:012d}",
            "reference": f"ENQ-{self._enquiry_counter:04d}",
            "status": "new",
        }
        self._idempotency_store[scoped_key] = (payload_hash, response_data)
        return httpx.Response(201, json=response_data)

    def _handle_assistance(self, request: httpx.Request) -> httpx.Response:
        idempotency_key = request.headers.get("idempotency-key")
        if not idempotency_key:
            return _error_response(422, "INVALID_INPUT", "Idempotency-Key header is required.")

        body = self._parse_json_body(request)
        if body is None or not body.get("consent_given"):
            return _error_response(422, "INVALID_INPUT", "Callback consent is required.")

        response_data = {
            "id": "33333333-3333-5333-8333-333333333333",
            "reference": "AST-0001",
            "status": "open",
        }
        return httpx.Response(201, json=response_data)

    def _handle_agent_link(self, request: httpx.Request) -> httpx.Response:
        if not request.headers.get("x-agent-key"):
            return _error_response(403, "FORBIDDEN", "Missing X-Agent-Key.")
        body = self._parse_json_body(request)
        if body is None:
            return _error_response(422, "INVALID_INPUT", "Invalid JSON body.")
        code = str(body.get("code") or "")
        ext_id = str(body.get("external_user_id") or "")
        actor_id = self._valid_link_codes.get(code)
        if not actor_id or not ext_id:
            return _error_response(401, "INVALID_LINK_CODE", "Link code is invalid or expired.")
        self._telegram_links[ext_id] = actor_id
        return httpx.Response(200, json={"linked": True, "channel": "telegram"})

    def _handle_agent_unlink(self, request: httpx.Request) -> httpx.Response:
        if not request.headers.get("x-agent-key"):
            return _error_response(403, "FORBIDDEN", "Missing X-Agent-Key.")
        body = self._parse_json_body(request)
        if body is None:
            return _error_response(422, "INVALID_INPUT", "Invalid JSON body.")
        ext_id = str(body.get("external_user_id") or "")
        self._telegram_links.pop(ext_id, None)
        return httpx.Response(200, json={"linked": False, "channel": "telegram"})

    def _handle_agent_session(self, request: httpx.Request) -> httpx.Response:
        if not request.headers.get("x-agent-key"):
            return _error_response(403, "FORBIDDEN", "Missing X-Agent-Key.")
        body = self._parse_json_body(request)
        if body is None:
            return _error_response(422, "INVALID_INPUT", "Invalid JSON body.")

        channel = body.get("channel")
        if channel == "telegram":
            ext_id = str(body.get("external_user_id") or "")
            actor_id = self._telegram_links.get(ext_id)
            if not actor_id:
                return _error_response(401, "UNLINKED_ACCOUNT", "Telegram account is not linked.")
        elif channel == "voice":
            phone = str(body.get("phone") or "")
            code = str(body.get("code") or "")
            actor_id = self._valid_voice_codes.get((phone, code))
            if not actor_id:
                return _error_response(401, "INVALID_VERIFICATION", "Phone or code is invalid.")
        else:
            return _error_response(422, "INVALID_INPUT", "Unsupported channel.")

        token = f"scoped-tok-{channel}-{actor_id[:8]}"
        self._issued_tokens[token] = actor_id
        return httpx.Response(
            200,
            json={
                "access_token": token,
                "actor_id": actor_id,
                "expires_in_seconds": 900,
            },
        )

    def _handle_me_billing(self, request: httpx.Request) -> httpx.Response:
        auth = request.headers.get("authorization") or ""
        if not auth.startswith("Bearer "):
            return _error_response(401, "TOKEN_EXPIRED", "Authentication required.")
        token = auth.removeprefix("Bearer ").strip()
        if token not in self._issued_tokens:
            return _error_response(401, "TOKEN_EXPIRED", "Invalid or expired session token.")
        enrollment_id = request.url.params.get(
            "enrollment_id", "20dc240a-ab59-47b7-87ef-c1a61507a811"
        )
        return httpx.Response(
            200,
            json={
                "enrollment_id": enrollment_id,
                "total_paise": 750000,
                "paid_paise": 500000,
                "due_paise": 250000,
            },
        )

    def _require_bearer(self, request: httpx.Request) -> str | httpx.Response:
        auth = request.headers.get("authorization") or ""
        if not auth.startswith("Bearer "):
            return _error_response(401, "TOKEN_EXPIRED", "Authentication required.")
        token = auth.removeprefix("Bearer ").strip()
        if token not in self._issued_tokens:
            return _error_response(401, "TOKEN_EXPIRED", "Invalid or expired session token.")
        return self._issued_tokens[token]

    def _handle_list_bookings(self, request: httpx.Request) -> httpx.Response:
        auth = self._require_bearer(request)
        if isinstance(auth, httpx.Response):
            return auth
        items = list(self._bookings.values())
        return httpx.Response(
            200,
            json={"items": items, "total": len(items), "page": 1, "page_size": 20},
        )

    def _handle_get_booking(self, request: httpx.Request, booking_id: str) -> httpx.Response:
        auth = self._require_bearer(request)
        if isinstance(auth, httpx.Response):
            return auth
        booking = self._bookings.get(booking_id)
        if not booking:
            return _error_response(404, "NOT_FOUND", f"Booking {booking_id} not found.")
        return httpx.Response(200, json=booking)

    def _handle_reschedule_booking(
        self, request: httpx.Request, booking_id: str
    ) -> httpx.Response:
        auth = self._require_bearer(request)
        if isinstance(auth, httpx.Response):
            return auth
        if not request.headers.get("idempotency-key"):
            return _error_response(422, "INVALID_INPUT", "Idempotency-Key header is required.")
        booking = self._bookings.get(booking_id)
        if not booking:
            return _error_response(404, "NOT_FOUND", f"Booking {booking_id} not found.")
        body = self._parse_json_body(request) or {}
        if body.get("expected_version") != booking["version"]:
            return _error_response(409, "STALE_VERSION", "Booking was updated; refresh first.")
        slot_id = body.get("slot_id")
        known_slot_ids = {s["slot_id"] for s in self._availability_success["slots"]}
        if not slot_id or slot_id in self._unavailable_slot_ids or slot_id not in known_slot_ids:
            return httpx.Response(409, json=self._booking_conflict)
        updated = {**booking, "version": booking["version"] + 1}
        self._bookings[booking_id] = updated
        return httpx.Response(200, json=updated)

    def _handle_cancel_booking(self, request: httpx.Request, booking_id: str) -> httpx.Response:
        auth = self._require_bearer(request)
        if isinstance(auth, httpx.Response):
            return auth
        if not request.headers.get("idempotency-key"):
            return _error_response(422, "INVALID_INPUT", "Idempotency-Key header is required.")
        booking = self._bookings.get(booking_id)
        if not booking:
            return _error_response(404, "NOT_FOUND", f"Booking {booking_id} not found.")
        body = self._parse_json_body(request) or {}
        if body.get("expected_version") != booking["version"]:
            return _error_response(409, "STALE_VERSION", "Booking was updated; refresh first.")
        if body.get("accepted_credit_cost") != booking.get("cancellation_credit_cost", 0):
            return _error_response(
                409,
                "CONFIRMATION_CHANGED",
                "Cancellation credit cost changed; confirm again.",
            )
        updated = {**booking, "status": "cancelled", "version": booking["version"] + 1}
        self._bookings[booking_id] = updated
        return httpx.Response(200, json=updated)

    def _handle_claim_notifications(self, request: httpx.Request) -> httpx.Response:
        if not request.headers.get("x-agent-key"):
            return _error_response(403, "FORBIDDEN", "Missing X-Agent-Key.")
        items = [n for n in self._notifications if n["id"] not in self._acked_notifications]
        return httpx.Response(200, json={"items": items})

    def _handle_ack_notification(self, request: httpx.Request, notif_id: str) -> httpx.Response:
        if not request.headers.get("x-agent-key"):
            return _error_response(403, "FORBIDDEN", "Missing X-Agent-Key.")
        body = self._parse_json_body(request) or {}
        self._acked_notifications[notif_id] = body
        return httpx.Response(200, json={"acknowledged": True})

    def _handle_me_profile(self, request: httpx.Request) -> httpx.Response:
        auth = self._require_bearer(request)
        if isinstance(auth, httpx.Response):
            return auth
        return httpx.Response(
            200,
            json={"id": auth, "name": "Asha Learner", "phone": "+919876543210"},
        )

    def _handle_me_enrollments(self, request: httpx.Request) -> httpx.Response:
        auth = self._require_bearer(request)
        if isinstance(auth, httpx.Response):
            return auth
        return httpx.Response(
            200,
            json={
                "items": [
                    {
                        "id": "20dc240a-ab59-47b7-87ef-c1a61507a811",
                        "course_name": "Car Learner",
                        "status": "active",
                        "remaining_unreserved": 7,
                    }
                ]
            },
        )

    def _handle_me_progress(self, request: httpx.Request) -> httpx.Response:
        auth = self._require_bearer(request)
        if isinstance(auth, httpx.Response):
            return auth
        return httpx.Response(
            200,
            json={
                "completed_lessons": 8,
                "total_lessons": 20,
                "latest_note": "Good clutch control on slopes.",
            },
        )

    def _handle_me_licence(self, request: httpx.Request) -> httpx.Response:
        auth = self._require_bearer(request)
        if isinstance(auth, httpx.Response):
            return auth
        return httpx.Response(
            200,
            json={
                "stage": "llr_active",
                "llr_number": "KA03-LLR-2026-001",
                "llr_expires_at": "2027-06-01",
                "dl_test_date": None,
            },
        )

    def _handle_me_documents(self, request: httpx.Request) -> httpx.Response:
        auth = self._require_bearer(request)
        if isinstance(auth, httpx.Response):
            return auth
        return httpx.Response(
            200,
            json={
                "items": [
                    {"kind": "aadhaar", "status": "verified"},
                    {"kind": "address_proof", "status": "pending"},
                ]
            },
        )
