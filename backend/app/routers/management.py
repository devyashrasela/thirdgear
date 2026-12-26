from datetime import datetime, timedelta, timezone
from hashlib import sha256
from secrets import randbelow, token_urlsafe
from uuid import uuid4

from fastapi import APIRouter, BackgroundTasks, Header, Request, Response
from sqlalchemy import select, text

from app.core_deps import DbSession
from app.models import (
    Booking,
    Code,
    Course,
    Enquiry,
    Enrollment,
    Entry,
    Instructor,
    Learner,
    Link,
    Revoked,
    User,
    now,
    public,
)
from app.modules.enrollment import signing
from app.modules.finance.gst import included_gst
from app.modules.licences.cases import booked_test_outside, current_case
from app.modules.licences.rules import compute_licence_dates, merge_licence
from app.modules.scheduling import credit_summary, reserve_trial, run_idempotent
from app.modules.scheduling.auto import book_learner, email_queued
from app.modules.scheduling.preferences import save_preferences
from app.modules.scheduling.rules import IST
from app.modules.scheduling.service import (
    course_prices,
    extra_lesson_paise,
    set_extra_lesson_paise,
)
from app.parents import (
    child_ids,
    drop_links,
    link_child,
    parents_of,
    unlink_child,
)
from app.scheduling import ACTIVE
from app.schemas import (
    Account,
    AssistanceRequest,
    CourseCreate,
    CourseUpdate,
    EnquiryUpdate,
    EnrolRequest,
    Exchange,
    Follow,
    Lead,
    LearnerAccount,
    LearnerCreate,
    LearnerUpdate,
    LinkRequest,
    LinkSignature,
    Login,
    ParentGrant,
    Signature,
    SigningToken,
    TrialReserve,
    UserUpdate,
)
from app.security import (
    SESSION_LIFETIME,
    Current,
    actor,
    authenticate,
    channel,
    get,
    issue,
    office,
    passwords,
    require,
)

router = APIRouter(tags=["School"])
# Government licence and test fees included inside a course fee (demo figure).
GOVERNMENT_FEE_PAISE = {"Car + Licence": 100_000}
SESSION_COOKIE = "thirdgear_session"
SESSION_COOKIE_PATH = "/api/v1/auth"
# Marks the enquiry row behind a direct enrolment, so it is not counted as a lead.
DIRECT_SOURCE = "direct"
TELEGRAM_CODE_LIFETIME = timedelta(minutes=5)
VOICE_CODE_LIFETIMES = {
    "1h": timedelta(hours=1),
    "1d": timedelta(days=1),
    "7d": timedelta(days=7),
    "30d": timedelta(days=30),
    "90d": timedelta(days=90),
    "1y": timedelta(days=365),
}
# Stands in for "never expires", so the column needs no migration. Kept a year
# short of datetime.max so a database time zone conversion cannot overflow it.
NEVER_EXPIRES = datetime(9999, 1, 1, tzinfo=timezone.utc)
# Phone codes are long-lived and caller identity can vary, so failures are also
# capped across all callers.
VOICE_FAILURES_PER_HOUR = 30


def link_instructor(db, user_id: str, instructor_id: str | None) -> None:
    """Point one instructor profile at this login, releasing any other."""
    profile = None
    if instructor_id:
        profile = get(db, Instructor, instructor_id, True)
        require(
            profile.user_id in (None, user_id),
            409,
            "INSTRUCTOR_LINKED",
            "That instructor already has a login.",
        )
    for other in db.scalars(select(Instructor).where(Instructor.user_id == user_id)):
        other.user_id = None
    if profile:
        profile.user_id = user_id


def save(db, row):
    db.add(row)
    db.commit()
    return public(row)


@router.get("/school")
def school():
    return {
        "name": "FirstGear Driving School",
        "city": "Pune",
        "hours": "06:00–20:00 IST",
        "platform": "ThirdGear",
    }


@router.post("/auth/login")
def login(body: Login, request: Request, response: Response, db: DbSession):
    user = db.scalar(select(User).where(User.email == body.email.strip().lower()))
    require(
        user and user.active and passwords.verify(body.password, user.password_hash),
        401,
        "INVALID_LOGIN",
        "Check your email and password.",
    )
    session_id = str(uuid4())
    token = issue(request, user, sid=session_id)
    settings = request.app.state.settings
    response.set_cookie(
        SESSION_COOKIE,
        issue(request, user, SESSION_LIFETIME, sid=session_id, use="session"),
        max_age=int(SESSION_LIFETIME.total_seconds()),
        path=SESSION_COOKIE_PATH,
        httponly=True,
        secure=settings.app_env != "development" or settings.web_origin.scheme == "https",
        samesite="strict",
    )
    response.headers["Cache-Control"] = "no-store"
    return {"access_token": token, "token_type": "bearer", "user": public(user)}


@router.get("/auth/session", operation_id="getBrowserSession")
def browser_session(request: Request, response: Response, db: DbSession):
    cookie = request.cookies.get(SESSION_COOKIE)
    require(cookie, 401, "UNAUTHENTICATED", "Please sign in again.")
    user = authenticate(request, db, cookie, session=True)
    token = issue(request, user, sid=request.state.claims["sid"])
    response.headers["Cache-Control"] = "no-store"
    return {"access_token": token, "token_type": "bearer", "user": public(user)}


@router.get("/auth/me")
def me(user: Current):
    return public(user)


@router.post("/auth/logout")
def logout(request: Request, response: Response, user: Current, db: DbSession):
    claims = request.state.claims
    db.add(Revoked(token_id=claims.get("sid") or claims["jti"]))
    db.commit()
    response.delete_cookie(SESSION_COOKIE, path=SESSION_COOKIE_PATH)
    return {"status": "signed_out"}


@router.get("/users")
def users(user: Current, db: DbSession):
    require(user.role == "owner")
    return {"items": [public(x) for x in db.scalars(select(User).order_by(User.email))]}


@router.post("/users", status_code=201)
def new_user(body: Account, user: Current, db: DbSession):
    require(user.role == "owner")
    email = body.email.lower()
    require(
        not db.scalar(select(User).where(User.email == email)),
        409,
        "EMAIL_EXISTS",
        "This email already has an account.",
    )
    learner_id = None
    if body.role in ("parent", "learner"):
        require(
            body.learner_id,
            422,
            "INVALID_INPUT",
            "Select a learner profile.",
        )
        get(db, Learner, body.learner_id)
        learner_id = body.learner_id
    account = User(
        email=email,
        name=body.name,
        role=body.role,
        learner_id=learner_id,
        password_hash=passwords.hash(body.password),
    )
    if body.role == "instructor" and body.instructor_id:
        # The login must exist before a profile can reference it.
        db.add(account)
        db.flush()
        link_instructor(db, account.id, body.instructor_id)
    return save(db, account)


@router.patch("/users/{user_id}")
def update_user(user_id: str, body: UserUpdate, user: Current, db: DbSession):
    require(user.role == "owner")
    active_owners = []
    if body.role is not None or body.active is not None:
        owners = db.scalars(
            select(User)
            .where(User.role == "owner")
            .order_by(User.id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        active_owners = [owner for owner in owners if owner.active]
    target = get(db, User, user_id, True)
    removes_owner = body.active is False or body.role not in (None, "owner")
    require(
        not (target.role == "owner" and target.active and removes_owner)
        or any(owner.id != target.id for owner in active_owners),
        409,
        "LAST_OWNER",
        "Keep at least one active owner.",
    )
    if body.name is not None:
        target.name = body.name
    if body.role is not None or body.learner_id is not None:
        role = body.role or target.role
        learner_id = None
        if role in ("parent", "learner"):
            learner_id = body.learner_id or target.learner_id
            require(learner_id, 422, "INVALID_INPUT", "Select a learner profile.")
            get(db, Learner, learner_id)
        if role != "parent":
            drop_links(db, target.id)
        target.role = role
        target.learner_id = learner_id
    if target.role != "instructor":
        if body.role is not None:
            link_instructor(db, target.id, None)
    elif body.instructor_id:
        link_instructor(db, target.id, body.instructor_id)
    if body.active is not None:
        target.active = body.active
    return save(db, target)


@router.get("/courses", operation_id="listCourses")
def courses(db: DbSession):
    found = list(db.scalars(select(Course).order_by(Course.created_at)))
    prices = course_prices(db)
    rows = [course_view(db, x, prices) for x in found]
    return {"items": rows, "total": len(rows), "page": 1, "page_size": 20}


@router.get("/courses/{course_id}")
def course(course_id: str, db: DbSession):
    return course_view(db, get(db, Course, course_id))


def course_view(db, row: Course, prices=None) -> dict:
    return {**public(row), "extra_lesson_paise": extra_lesson_paise(db, row, prices)}


@router.post("/courses", status_code=201)
def create_course(body: CourseCreate, user: Current, db: DbSession):
    require(user.role == "owner")
    government_fee(body.name, body.fee_paise)
    require(
        not db.scalar(select(Course).where(Course.name == body.name)),
        409,
        "COURSE_EXISTS",
        "A course with this name already exists.",
    )
    row = Course(**body.model_dump(exclude={"extra_lesson_paise"}))
    db.add(row)
    db.flush()
    if body.extra_lesson_paise:
        set_extra_lesson_paise(db, row, body.extra_lesson_paise, author=user.id)
    db.commit()
    return course_view(db, row)


@router.patch("/courses/{course_id}")
def update_course(course_id: str, body: CourseUpdate, user: Current, db: DbSession):
    require(user.role == "owner")
    row = get(db, Course, course_id, True)
    changes = body.model_dump(exclude_unset=True)
    if "name" in changes or "fee_paise" in changes:
        government_fee(changes.get("name", row.name), changes.get("fee_paise", row.fee_paise))
    if "extra_lesson_paise" in changes:
        set_extra_lesson_paise(db, row, changes.pop("extra_lesson_paise"), author=user.id)
    for field, value in changes.items():
        if field == "name" and value != row.name:
            require(
                not db.scalar(select(Course).where(Course.name == value)),
                409,
                "COURSE_EXISTS",
                "A course with this name already exists.",
            )
        setattr(row, field, value)
    db.commit()
    return course_view(db, row)


@router.get("/enquiries")
def enquiries(db: DbSession, user: Current):
    office(user)
    rows = db.execute(
        select(Enquiry, Learner, Course)
        .join(Learner, Enquiry.learner_id == Learner.id)
        .join(Course, Enquiry.course_id == Course.id)
        .where(Enquiry.source != DIRECT_SOURCE)
        .order_by(Enquiry.created_at.desc())
    )
    return {
        "items": [
            {**public(e), "name": learner.name, "phone": learner.phone, "course": c.name}
            for e, learner, c in rows
        ]
    }


@router.post("/enquiries", status_code=201)
def lead(
    body: Lead,
    request: Request,
    db: DbSession,
    idempotency_key: str = Header(),
    authorization: str = Header(default=""),
    x_agent_key: str = Header(default=""),
):
    if x_agent_key:
        source = channel(request, x_agent_key)
        author = source
    else:
        user = actor(request, db, authorization)
        office(user)
        source = body.source
        author = user.id

    def work():
        get(db, Course, body.course_id)
        issued = body.learner_licence_issued_on
        require(
            not issued or issued <= now().astimezone(IST).date(),
            422,
            "INVALID_DATE",
            "The licence issue date cannot be in the future.",
        )
        # Two intakes for one new caller at the same moment must not create two learners.
        db.execute(
            text("select pg_advisory_xact_lock(hashtextextended(:s,0))"),
            {"s": "intake:" + body.phone},
        )
        # A returning caller keeps one record; family members share phones, so match the name too.
        person = next(
            (
                p
                for p in db.scalars(select(Learner).where(Learner.phone == body.phone))
                if p.name.strip().lower() == body.name.lower()
            ),
            None,
        )
        if person:
            person.pickup = body.pickup or person.pickup
            person.licence_holder = person.licence_holder or body.licence_holder
        else:
            person = Learner(
                name=body.name,
                phone=body.phone,
                pickup=body.pickup,
                licence_holder=body.licence_holder,
            )
            db.add(person)
        db.flush()
        if body.preferences:
            save_preferences(db, person.id, body.preferences, author=author)
        licence_note = None
        if body.learner_licence_issued_on:
            dates = compute_licence_dates(body.learner_licence_issued_on)
            case = current_case(db, person.id)
            if case is None:
                db.add(
                    Entry(
                        kind="licence",
                        learner_id=person.id,
                        author=author,
                        data=merge_licence(None, dates),
                    )
                )
            else:
                # Only a newer licence replaces dates already on file; the office
                # corrects mistakes through POST /licences.
                issued_on = str(dates["issued_on"])
                merged = merge_licence(case.data, dates)
                if issued_on > case.data.get("expires_on", "") and not booked_test_outside(
                    db, case, merged
                ):
                    case.data = merged
                elif issued_on != case.data.get("issued_on"):
                    licence_note = (
                        f"Licence issue date {issued_on} was not saved: the file says "
                        f"{case.data.get('issued_on')}. Check it on Licences."
                    )
        row = Enquiry(
            learner_id=person.id,
            course_id=body.course_id,
            source=source,
            notes="\n".join(part for part in (body.notes, licence_note) if part),
        )
        db.add(row)
        db.flush()
        result = {"id": row.id, "stage": row.stage, "learner_id": person.id}
        return {**result, "licence_note": licence_note} if licence_note else result

    return run_idempotent(
        db,
        actor_id=author,
        key=idempotency_key,
        payload=["lead", body.model_dump()],
        work=work,
    )


@router.post("/assistance", status_code=201)
def assistance(
    body: AssistanceRequest,
    request: Request,
    db: DbSession,
    idempotency_key: str = Header(),
    authorization: str = Header(default=""),
    x_agent_key: str = Header(default=""),
):
    if x_agent_key:
        source = channel(request, x_agent_key)
        author = source
    else:
        user = actor(request, db, authorization)
        office(user)
        source = body.source
        author = user.id

    def work():
        row = Entry(
            kind="assistance",
            author=author,
            data={
                "contact": body.contact,
                "reason": body.reason,
                "source": source,
            },
        )
        db.add(row)
        db.flush()
        return {"id": row.id, "status": "queued"}

    return run_idempotent(
        db,
        actor_id=author,
        key=idempotency_key,
        payload=["assistance", body.model_dump()],
        work=work,
    )


@router.get("/assistance", operation_id="listAssistance")
def callbacks(db: DbSession, user: Current):
    office(user)
    rows = db.scalars(
        select(Entry).where(Entry.kind == "assistance").order_by(Entry.created_at.desc())
    )
    return {"items": [public(x) for x in rows]}


@router.get("/enquiries/{enquiry_id}")
def enquiry_detail(enquiry_id: str, db: DbSession, user: Current):
    office(user)
    row = get(db, Enquiry, enquiry_id)
    learner = get(db, Learner, row.learner_id)
    course_row = get(db, Course, row.course_id)
    return {
        **public(row),
        "name": learner.name,
        "phone": learner.phone,
        "course": course_row.name,
        "pickup": learner.pickup,
    }


@router.patch("/enquiries/{enquiry_id}")
def update_enquiry(
    enquiry_id: str, body: EnquiryUpdate, db: DbSession, user: Current
):
    office(user)
    row = get(db, Enquiry, enquiry_id, True)
    changes = body.model_dump(exclude_unset=True)
    for field in ("stage", "notes"):
        require(changes.get(field, "") is not None, 422, "INVALID_INPUT", f"{field} cannot be empty.")
    stage = changes.get("stage", row.stage)
    if stage != row.stage:
        require(
            row.stage != "converted",
            409,
            "ENQUIRY_CONVERTED",
            "This enquiry has already become an enrollment.",
        )
        require(stage != "converted", 409, "INVALID_STAGE", "Use Convert to enrol this learner.")
    for field, value in changes.items():
        setattr(row, field, value)
    return save(db, row)


@router.post("/enquiries/{enquiry_id}/follow-ups")
def follow(enquiry_id: str, body: Follow, db: DbSession, user: Current):
    office(user)
    row = get(db, Enquiry, enquiry_id, True)
    # Keep what was captured earlier; each follow-up adds a line.
    row.notes = f"{row.notes}\n{body.notes}" if row.notes else body.notes
    row.follow_up = body.due
    if row.stage == "new":
        row.stage = "contacted"
    return save(db, row)


@router.post("/enquiries/{enquiry_id}/trial", status_code=201)
def trial(
    enquiry_id: str,
    body: TrialReserve,
    db: DbSession,
    user: Current,
    idempotency_key: str = Header(),
):
    office(user)

    def work():
        row = get(db, Enquiry, enquiry_id, True)
        require(
            row.stage not in ("converted", "lost"),
            409,
            "INVALID_STAGE",
            "Only active enquiries can book a trial.",
        )
        taken = db.scalar(
            select(Booking)
            .where(
                Booking.learner_id == row.learner_id,
                Booking.kind == "trial",
                Booking.status.in_((*ACTIVE, "complete")),
            )
            .limit(1)
        )
        require(taken is None, 409, "TRIAL_EXISTS", "This learner already has a trial lesson.")
        course_row = get(db, Course, row.course_id)
        booking = reserve_trial(
            db,
            learner_id=row.learner_id,
            course=course_row,
            slot_id=body.slot_id,
            pickup_requested=body.pickup_requested,
        )
        row.stage = "trial"
        db.flush()
        return {
            "enquiry_id": row.id,
            "stage": row.stage,
            "booking_id": booking.id,
            "starts_at": booking.starts_at,
            "ends_at": booking.ends_at,
            "status": booking.status,
        }

    return run_idempotent(
        db,
        actor_id=user.id,
        key=idempotency_key,
        payload=["trial", enquiry_id, body.model_dump()],
        work=work,
    )


@router.post("/enquiries/{enquiry_id}/convert")
def convert(
    enquiry_id: str,
    request: Request,
    db: DbSession,
    user: Current,
    background: BackgroundTasks,
):
    office(user)
    row = get(db, Enquiry, enquiry_id, True)
    existing = db.scalar(select(Enrollment).where(Enrollment.enquiry_id == row.id))
    if existing:
        return public(existing)
    require(row.stage != "lost", 409, "INVALID_STAGE", "Reopen this enquiry before converting it.")
    saved = save(db, enrol(db, user, row, request.app.state.settings.gst_rate_percent))
    schedule = book_learner(db, saved["learner_id"])
    background.add_task(email_queued, request.app)
    return {**saved, "schedule": schedule}


def government_fee(course_name: str, fee_paise: int) -> int:
    government = GOVERNMENT_FEE_PAISE.get(course_name, 0)
    require(
        fee_paise >= government,
        422,
        "COURSE_FEE_TOO_LOW",
        "The fee must cover the government charge.",
    )
    return government


def enrol(db, user, row, gst_rate_percent: int) -> Enrollment:
    """Turn an enquiry into an enrollment and raise its course bill, without committing."""
    course_row = get(db, Course, row.course_id)
    # Lock the learner first, so this bill queues behind payments and charges.
    get(db, Learner, row.learner_id, True)
    require(
        course_row.name != "Refresher" or get(db, Learner, row.learner_id).licence_holder,
        422,
        "LICENCE_REQUIRED",
        "A refresher learner needs an existing licence.",
    )
    government = government_fee(course_row.name, course_row.fee_paise)
    en = Enrollment(
        enquiry_id=row.id,
        learner_id=row.learner_id,
        course_id=course_row.id,
        credits=course_row.lessons,
    )
    db.add(en)
    db.flush()
    row.stage = "converted"
    _, cgst, sgst = included_gst(course_row.fee_paise - government, gst_rate_percent)
    db.add(
        Entry(
            kind="charge",
            learner_id=en.learner_id,
            author=user.id,
            data={
                "amount_paise": course_row.fee_paise,
                "government_paise": government,
                "gst_paise": cgst + sgst,
                "gst_rate_percent": gst_rate_percent,
                "description": course_row.name,
                "course_id": course_row.id,
                "enrollment_id": en.id,
            },
        )
    )
    return en


@router.post("/learners/{learner_id}/enrol", status_code=201)
def enrol_learner(
    learner_id: str,
    body: EnrolRequest,
    request: Request,
    user: Current,
    db: DbSession,
    background: BackgroundTasks,
):
    """Enrol someone already on file, for a walk-in or a next course."""
    office(user)
    get(db, Learner, learner_id, True)
    get(db, Course, body.course_id)
    running = db.scalars(
        select(Enrollment).where(
            Enrollment.learner_id == learner_id, Enrollment.course_id == body.course_id
        )
    )
    require(
        not any(credit_summary(db, e)["remaining_unreserved"] > 0 for e in running),
        409,
        "ALREADY_ENROLLED",
        "This learner still has lessons left on that course.",
    )
    # An open enquiry for this course is a real conversion. Otherwise the
    # enrolment still needs a row to hang from, which reports leave out.
    row = next(
        (
            e
            for e in db.scalars(
                select(Enquiry).where(
                    Enquiry.learner_id == learner_id, Enquiry.course_id == body.course_id
                )
            )
            if e.stage not in ("converted", "lost")
        ),
        None,
    )
    if row is None:
        row = Enquiry(learner_id=learner_id, course_id=body.course_id, source=DIRECT_SOURCE)
        db.add(row)
        db.flush()
    saved = save(db, enrol(db, user, row, request.app.state.settings.gst_rate_percent))
    schedule = book_learner(db, saved["learner_id"])
    background.add_task(email_queued, request.app)
    return {**saved, "schedule": schedule}


@router.post("/learners/{learner_id}/account", status_code=201)
def learner_login(learner_id: str, body: LearnerAccount, user: Current, db: DbSession):
    """Reception gives a learner their own sign-in."""
    office(user)
    learner = get(db, Learner, learner_id, True)
    email = body.email.strip().lower()
    require(
        not db.scalar(select(User).where(User.email == email)),
        409,
        "EMAIL_EXISTS",
        "This email already has an account.",
    )
    require(
        not db.scalar(
            select(User).where(User.learner_id == learner_id, User.role == "learner")
        ),
        409,
        "ACCOUNT_EXISTS",
        "This learner already has a sign-in.",
    )
    return save(
        db,
        User(
            email=email,
            name=learner.name,
            role="learner",
            learner_id=learner_id,
            password_hash=passwords.hash(body.password),
        ),
    )


@router.get("/learners")
def learners(db: DbSession, user: Current):
    rows = select(Learner).order_by(Learner.name)
    # Instructors cover each other's lessons, so they may look up anyone, by name only.
    if user.role == "instructor":
        return {"items": [{"id": x.id, "name": x.name} for x in db.scalars(rows)]}
    office(user)
    return {"items": [public(x) for x in db.scalars(rows)]}


@router.post("/learners", status_code=201)
def create_learner(body: LearnerCreate, db: DbSession, user: Current):
    office(user)
    return save(db, Learner(**body.model_dump()))


@router.get("/learners/{learner_id}")
def learner_detail(learner_id: str, db: DbSession, user: Current):
    if user.role == "instructor":
        return instructor_view(db, get(db, Learner, learner_id))
    office(user)
    login = select(User).where(User.learner_id == learner_id, User.role == "learner")
    return {
        **public(get(db, Learner, learner_id)),
        "has_login": any(u.active for u in db.scalars(login)),
    }


def instructor_view(db, learner: Learner):
    """Name and course progress only: no contact, document or money fields."""
    done = [
        b.enrollment_id
        for b in db.scalars(
            select(Booking).where(
                Booking.learner_id == learner.id,
                Booking.status == "complete",
                Booking.kind == "lesson",
            )
        )
    ]
    return {
        "id": learner.id,
        "name": learner.name,
        "courses": [
            {
                "id": e.id,
                "course": get(db, Course, e.course_id).name,
                "lessons": e.credits,
                "completed": done.count(e.id),
            }
            for e in db.scalars(
                select(Enrollment).where(Enrollment.learner_id == learner.id)
            )
        ],
    }


@router.patch("/learners/{learner_id}")
def update_learner(
    learner_id: str, body: LearnerUpdate, db: DbSession, user: Current
):
    office(user)
    row = get(db, Learner, learner_id, True)
    for field, value in body.model_dump(exclude_unset=True).items():
        setattr(row, field, value)
    return save(db, row)


@router.post("/learners/{learner_id}/parents", status_code=201)
def grant_parent(
    learner_id: str,
    body: ParentGrant,
    db: DbSession,
    user: Current,
):
    office(user)
    get(db, Learner, learner_id)
    email = body.email.lower()
    existing = db.scalar(select(User).where(User.email == email))
    if existing is not None:
        require(
            existing.role == "parent",
            409,
            "EMAIL_EXISTS",
            "This email already belongs to a non-parent account.",
        )
        existing = get(db, User, existing.id, True)
        if not child_ids(db, existing):
            existing.name = body.name
        existing.active = True
        link_child(db, existing, learner_id, user.id)
        return save(db, existing)
    return save(
        db,
        User(
            email=email,
            name=body.name,
            role="parent",
            learner_id=learner_id,
            password_hash=passwords.hash(body.password),
        ),
    )


def parent_summary(parent: User) -> dict:
    return {
        "id": parent.id,
        "name": parent.name,
        "email": parent.email,
        "active": parent.active,
    }


@router.get("/learners/{learner_id}/parents")
def learner_parents(learner_id: str, db: DbSession, user: Current):
    office(user)
    get(db, Learner, learner_id)
    linked, others = parents_of(db, learner_id)
    return {
        "items": [parent_summary(x) for x in linked],
        "available": [parent_summary(x) for x in others if x.active],
    }


def parent_account(db, user_id: str) -> User:
    parent = get(db, User, user_id, True)
    require(parent.role == "parent", 409, "NOT_A_PARENT", "That is not a parent account.")
    return parent


@router.put("/learners/{learner_id}/parents/{user_id}")
def link_parent(learner_id: str, user_id: str, db: DbSession, user: Current):
    office(user)
    get(db, Learner, learner_id)
    parent = parent_account(db, user_id)
    link_child(db, parent, learner_id, user.id)
    db.commit()
    return parent_summary(parent)


@router.delete("/learners/{learner_id}/parents/{user_id}")
def unlink_parent(learner_id: str, user_id: str, db: DbSession, user: Current):
    office(user)
    parent = parent_account(db, user_id)
    unlink_child(db, parent, learner_id)
    db.commit()
    return parent_summary(parent)


@router.get("/me/children")
def my_children(db: DbSession, user: Current):
    require(user.role == "parent")
    found = (db.get(Learner, i) for i in child_ids(db, user))
    return {"items": [{"id": x.id, "name": x.name} for x in found if x]}


@router.get("/me/profile")
def profile(db: DbSession, user: Current):
    require(user.role == "learner" and user.learner_id)
    return public(get(db, Learner, user.learner_id))


@router.get("/enrollments")
@router.get("/me/enrollments")
def enrollments(db: DbSession, user: Current):
    q = select(Enrollment)
    if user.role == "learner":
        require(user.learner_id)
        q = q.where(Enrollment.learner_id == user.learner_id)
    else:
        office(user)
    found = list(db.scalars(q.order_by(Enrollment.created_at, Enrollment.id)))
    items = []
    if not found:
        return {"items": items}
    # Each read once for the whole list. Loading courses and learners up front lets a
    # read session answer the `get` calls below from memory.
    lessons = list(db.scalars(select(Booking).where(Booking.kind == "lesson")))
    prices = course_prices(db)
    list(db.scalars(select(Course)))
    if user.role != "learner":
        list(db.scalars(select(Learner)))
    for e in found:
        summary = credit_summary(db, e, lessons)
        course_row = get(db, Course, e.course_id)
        items.append(
            {
                **public(e),
                "course": course_row.name,
                "extra_lesson_paise": extra_lesson_paise(db, course_row, prices),
                "name": get(db, Learner, e.learner_id).name,
                "remaining": summary["remaining_unreserved"],
                "credit_summary": summary,
            }
        )
    return {"items": items}


@router.get("/enrollments/{identifier}")
def enrollment_detail(identifier: str, db: DbSession, user: Current):
    en = get(db, Enrollment, identifier)
    if user.role == "learner":
        require(en.learner_id == user.learner_id)
    else:
        office(user)
    summary = credit_summary(db, en)
    course_row = get(db, Course, en.course_id)
    return {
        **public(en),
        "course": course_row.name,
        "extra_lesson_paise": extra_lesson_paise(db, course_row),
        "name": get(db, Learner, en.learner_id).name,
        "remaining": summary["remaining_unreserved"],
        "credit_summary": summary,
    }


@router.get("/enrollments/{identifier}/balance")
def enrollment_balance(identifier: str, db: DbSession, user: Current):
    from app.routers.records import enrollment_account

    en = get(db, Enrollment, identifier)
    if user.role == "learner":
        require(en.learner_id == user.learner_id)
    else:
        office(user)
    return {"enrollment_id": en.id, "learner_id": en.learner_id, **enrollment_account(db, en)}


@router.post("/enrollments/{identifier}/acknowledge")
def sign(identifier: str, db: DbSession, user: Current, body: Signature):
    en = get(db, Enrollment, identifier, True)
    require(user.role == "learner" and en.learner_id == user.learner_id)
    signing.sign(
        db,
        en,
        name=body.name,
        image=body.signature,
        version=body.version,
        author=user.id,
        via="account",
    )
    return save(db, en)


@router.get("/enrollments/{identifier}/form")
def enrollment_form(identifier: str, db: DbSession, user: Current):
    """The form to sign, or the signed copy to view and print."""
    en = get(db, Enrollment, identifier)
    if user.role == "learner":
        require(en.learner_id == user.learner_id)
    else:
        office(user)
    form = signing.agreement(db, en)
    entry = signing.signature_entry(db, en.id) if en.signed_at else None
    if en.signed_at:
        # Show what was agreed to, not today's wording. Older signatures kept none.
        data = entry.data if entry else {}
        form.update(terms=data.get("terms"), course=data.get("course") or form["course"])
    else:
        data = {}
    return {
        **form,
        "enrollment_id": en.id,
        "learner_id": en.learner_id,
        "phone": get(db, Learner, en.learner_id).phone,
        "signed_at": en.signed_at,
        "signed_name": data.get("signed_name"),
        "signature": data.get("image"),
        "via": data.get("via"),
    }


@router.post("/enrollments/{identifier}/signing-link")
def signing_link(identifier: str, request: Request, db: DbSession, user: Current):
    office(user)
    en = get(db, Enrollment, identifier)
    require(not en.signed_at, 409, "ALREADY_SIGNED", "This form is already signed.")
    learner = get(db, Learner, en.learner_id)
    return {**signing.issue_link(request, en, user.id), "phone": learner.phone}


# Public: the signed link is the only credential. The token travels in the body so it
# stays out of server logs.
@router.post("/signing/view")
def signing_view(body: SigningToken, request: Request, db: DbSession):
    link = signing.read_link(request, body.token)
    en = get(db, Enrollment, link["sub"])
    form = signing.agreement(db, en)
    if en.signed_at:
        return {"signed_at": en.signed_at, "course": form["course"]}
    return {**form, "signed_at": None}


@router.post("/signing/sign")
def signing_sign(body: LinkSignature, request: Request, db: DbSession):
    link = signing.read_link(request, body.token)
    en = get(db, Enrollment, link["sub"], True)
    signing.sign(
        db,
        en,
        name=body.name,
        image=body.signature,
        version=body.version,
        author=link["by"],
        via="link",
    )
    save(db, en)
    return {"signed_at": en.signed_at}


@router.put("/learners/{identifier}/documents/{kind}")
def document(identifier: str, kind: str, db: DbSession, user: Current):
    office(user)
    require(kind in ("identity", "address", "photo"))
    learner = get(db, Learner, identifier, True)
    learner.documents = {**learner.documents, kind: now().isoformat()}
    return save(db, learner)


@router.get("/me/documents")
def documents(db: DbSession, user: Current):
    return profile(db, user)["documents"]


def shown_expiry(expires: datetime) -> datetime | None:
    return None if expires >= NEVER_EXPIRES else expires


def new_voice_code(db) -> str:
    """Pick a 6-digit code that no unexpired code is using."""
    for _ in range(20):
        code = str(100000 + randbelow(900000))
        digest = sha256(code.encode()).hexdigest()
        clash = db.scalar(select(Code).where(Code.digest == digest))
        if not clash:
            return code
        if not db.scalar(
            select(Code).where(Code.digest == digest, Code.expires > now())
        ):
            db.delete(clash)
            db.flush()
            return code
    require(False, 503, "CODE_UNAVAILABLE", "Could not create a code. Try again.")


def drop_voice_access(db, user_id: str) -> None:
    """Delete a learner's phone codes and end the calls verified with them."""
    for table in (Code, Link):
        for row in db.scalars(
            select(table).where(table.channel == "voice", table.user_id == user_id)
        ):
            db.delete(row)
    db.flush()


@router.post("/me/link-codes")
def link_code(body: LinkRequest, db: DbSession, user: Current):
    require(user.role == "learner")
    issued = now()
    if body.channel == "voice":
        # One active phone code per learner, even with parallel requests.
        get(db, User, user.id, True)
        drop_voice_access(db, user.id)
        code = new_voice_code(db)
        lifetime = VOICE_CODE_LIFETIMES.get(body.validity)
    else:
        code = token_urlsafe(24)
        lifetime = TELEGRAM_CODE_LIFETIME
    expires = issued + lifetime if lifetime else NEVER_EXPIRES
    db.add(
        Code(
            channel=body.channel,
            user_id=user.id,
            digest=sha256(code.encode()).hexdigest(),
            expires=expires,
        )
    )
    db.commit()
    return {
        "code": code,
        "expires_at": shown_expiry(expires),
        "expires_in": int(lifetime.total_seconds()) if lifetime else None,
    }


@router.post("/agent/link")
@router.post("/agent/session")
def exchange(
    body: Exchange,
    request: Request,
    db: DbSession,
    x_agent_key: str = Header(),
):
    ch = channel(request, x_agent_key)
    if body.code:
        voice = ch == "voice"
        # Serialize attempts, including parallel DTMF deliveries. Phone attempts
        # share one lock so the channel-wide cap cannot be raced past.
        db.execute(
            text("select pg_advisory_xact_lock(hashtextextended(:s,0))"),
            {"s": ch if voice else ch + body.external},
        )
        failure = "voice_auth_attempt" if voice else "auth_attempt"
        attempts = db.scalars(
            select(Entry).where(
                Entry.kind == failure,
                Entry.author == ch + body.external,
                Entry.created_at > now() - timedelta(minutes=5),
            )
        ).all()
        require(len(attempts) < 3, 429, "RATE_LIMITED", "Try again in five minutes.")
        if voice:
            recent = db.scalars(
                select(Entry).where(
                    Entry.kind == failure,
                    Entry.created_at > now() - timedelta(hours=1),
                )
            ).all()
            require(
                len(recent) < VOICE_FAILURES_PER_HOUR,
                429,
                "RATE_LIMITED",
                "Phone verification is paused. Try again in an hour.",
            )
        code = db.scalar(
            select(Code)
            .where(
                Code.digest == sha256(body.code.encode()).hexdigest(),
                Code.channel == ch,
                Code.expires > now(),
            )
            .with_for_update()
        )
        if not code:
            db.add(Entry(kind=failure, author=ch + body.external, data={}))
            db.commit()
            require(False, 401, "INVALID_CODE", "Code expired or incorrect.")
        user = get(db, User, code.user_id)
        require(user.active and user.role == "learner")
        # Phone codes stay usable until they expire or the learner revokes them.
        if not voice:
            db.delete(code)
        link = db.scalar(
            select(Link).where(Link.channel == ch, Link.external == body.external)
        )
        if link:
            db.delete(link)
            db.flush()
        link = Link(channel=ch, external=body.external, user_id=user.id)
        db.add(link)
        db.commit()
    else:
        require(ch == "telegram")
        link = db.scalar(
            select(Link).where(Link.channel == ch, Link.external == body.external)
        )
        require(link, 401, "LINK_REQUIRED", "Link your account from the learner portal.")
        user = get(db, User, link.user_id)
    require(user.active and user.role == "learner")
    return {"access_token": issue(request, user, link=link.id, channel=ch)}


@router.get("/me/channels")
def list_channels(user: Current, db: DbSession):
    require(user.role == "learner")
    links = db.scalars(select(Link).where(Link.user_id == user.id))
    voice_code = db.scalar(
        select(Code).where(
            Code.channel == "voice", Code.user_id == user.id, Code.expires > now()
        )
    )
    return {
        "items": [
            {
                "id": link.id,
                "channel": link.channel,
                "external": link.external,
                "created_at": link.created_at,
            }
            for link in links
        ],
        # Only the digest is stored, so the code itself can never be shown again.
        "voice_code": {
            "created_at": voice_code.created_at,
            "expires_at": shown_expiry(voice_code.expires),
        }
        if voice_code
        else None,
    }


@router.delete("/me/channels/{ch}")
def unlink(ch: str, user: Current, db: DbSession):
    if ch == "voice":
        require(user.role == "learner")
        drop_voice_access(db, user.id)
    else:
        for link in db.scalars(
            select(Link).where(Link.channel == ch, Link.user_id == user.id)
        ):
            db.delete(link)
    db.commit()
    return {"status": "unlinked"}


@router.delete("/agent/link")
def agent_unlink(
    external: str,
    request: Request,
    db: DbSession,
    x_agent_key: str = Header(),
):
    ch = channel(request, x_agent_key)
    for link in db.scalars(
        select(Link).where(Link.channel == ch, Link.external == external)
    ):
        db.delete(link)
    db.commit()
    return {"status": "unlinked"}
