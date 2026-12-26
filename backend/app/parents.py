"""Which learners a parent account may follow.

`User.learner_id` holds the first child. Further children are `parent_link` entries,
so no schema change is needed.
"""

from sqlalchemy import select

from app.models import Entry, User

LINK_KIND = "parent_link"


def links(db, user_id: str | None = None) -> list[Entry]:
    rows = db.scalars(select(Entry).where(Entry.kind == LINK_KIND).order_by(Entry.created_at))
    return [row for row in rows if user_id is None or row.data["user_id"] == user_id]


def child_ids(db, parent: User) -> list[str]:
    """The learners a parent may read, first child first. Empty for other roles."""
    if parent.role != "parent":
        return []
    ids = [parent.learner_id, *(row.learner_id for row in links(db, parent.id))]
    return list(dict.fromkeys(i for i in ids if i))


def parents_of(db, learner_id: str) -> tuple[list[User], list[User]]:
    """Parent accounts split into those following this learner and the rest."""
    extra = {row.data["user_id"] for row in links(db) if row.learner_id == learner_id}
    linked, others = [], []
    for user in db.scalars(select(User).where(User.role == "parent").order_by(User.email)):
        (linked if user.learner_id == learner_id or user.id in extra else others).append(user)
    return linked, others


def link_child(db, parent: User, learner_id: str, author: str) -> None:
    if learner_id in child_ids(db, parent):
        return
    if parent.learner_id is None:
        parent.learner_id = learner_id
    else:
        db.add(
            Entry(
                kind=LINK_KIND,
                learner_id=learner_id,
                author=author,
                data={"user_id": parent.id},
            )
        )


def unlink_child(db, parent: User, learner_id: str) -> None:
    rows = links(db, parent.id)
    for row in [r for r in rows if r.learner_id == learner_id]:
        db.delete(row)
        rows.remove(row)
    if parent.learner_id == learner_id:
        # Another child takes the first place, so sign-in still lands somewhere.
        parent.learner_id = rows[0].learner_id if rows else None
        if rows:
            db.delete(rows[0])


def drop_links(db, user_id: str) -> None:
    """Forget extra children, so a later change back to parent does not revive them."""
    for row in links(db, user_id):
        db.delete(row)
