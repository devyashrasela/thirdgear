import os

import pytest
from pydantic import ValidationError
from sqlalchemy import create_engine
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.settings import Settings
from app.models import Entry
from app.modules.resources.schemas import InstructorUpdate
from app.schemas import CourseUpdate, LearnerUpdate


@pytest.mark.parametrize(
    ("schema", "fields", "clearable"),
    [
        (
            CourseUpdate,
            (
                "name",
                "fee_paise",
                "lesson_minutes",
                "lessons",
                "vehicle_class",
                "description",
            ),
            "extra_lesson_paise",
        ),
        (LearnerUpdate, ("name", "phone", "pickup", "licence_holder"), None),
        (InstructorUpdate, ("name", "qualification", "gender", "shifts"), "user_id"),
    ],
)
def test_patch_rejects_explicit_null_for_required_columns(schema, fields, clearable):
    assert schema().model_dump(exclude_unset=True) == {}
    for field in fields:
        with pytest.raises(ValidationError) as error:
            schema.model_validate({field: None})
        assert error.value.errors()[0]["loc"] == (field,)
    if clearable:
        assert schema.model_validate({clearable: None}).model_dump(
            exclude_unset=True
        ) == {clearable: None}


def test_plain_neon_urls_select_psycopg_without_dropping_tls():
    url = "postgresql://example.test/school?sslmode=require"
    settings = Settings(database_url=url, direct_database_url=url)
    assert (
        settings.database_url.get_secret_value()
        == "postgresql+psycopg://example.test/school?sslmode=require"
    )
    assert settings.direct_database_url == settings.database_url
    with pytest.raises(ValidationError):
        Settings(database_url="postgresql://example.test/school")


@pytest.mark.skipif(
    not os.getenv("TEST_DATABASE_URL"), reason="Requires migrated disposable Neon"
)
def test_payment_constraint_accepts_refunds_and_preserves_receipt_checks():
    engine = create_engine(os.environ["TEST_DATABASE_URL"], hide_parameters=True)
    try:
        with Session(engine) as db:
            for amount, government, refund in [
                (500, 100, False),
                (-500, -100, True),
                (-500, 0, True),
            ]:
                db.add(
                    Entry(
                        kind="payment",
                        author="test",
                        data={
                            "amount_paise": amount,
                            "government_paise": government,
                            "refund": refund,
                        },
                    )
                )
                db.flush()
            for amount, government, refund in [
                (-500, 0, False),
                (500, 0, True),
                (-500, -501, True),
                (-500, 1, True),
                (0, 0, True),
            ]:
                with pytest.raises(IntegrityError), db.begin_nested():
                    db.add(
                        Entry(
                            kind="payment",
                            author="test",
                            data={
                                "amount_paise": amount,
                                "government_paise": government,
                                "refund": refund,
                            },
                        )
                    )
                    db.flush()
            db.rollback()
    finally:
        engine.dispose()
