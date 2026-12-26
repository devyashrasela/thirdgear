"""A parent account can follow several children, and only those."""

from app.models import Entry, Learner, User
from tests.integration.test_core_journey import login_headers
from tests.integration.test_gap_fixes import PASSWORD, account, add, school  # noqa: F401


def parent_world(school):  # noqa: F811
    db, client, rows = school
    db.delete = lambda row: db.tables[type(row)].pop(row.id)
    first = rows["learner"]
    second = add(db, Learner(name="Kabir", phone="+919800000003"))
    stranger = add(db, Learner(name="Other", phone="+919800000004"))
    parent = account(db, "parent", learner_id=first.id)
    headers = login_headers(client, parent.email, PASSWORD)
    return db, client, rows, parent, headers, first, second, stranger


def progress(client, headers, learner):
    return client.get(f"/api/v1/learners/{learner.id}/progress", headers=headers).status_code


def children(client, headers):
    return [c["name"] for c in client.get("/api/v1/me/children", headers=headers).json()["items"]]


def test_parent_reads_linked_children_only_and_loses_access_on_unlink(school):  # noqa: F811
    db, client, rows, parent, headers, first, second, stranger = parent_world(school)
    base = f"/api/v1/learners/{second.id}/parents"
    assert progress(client, headers, second) == 403

    assert client.put(f"{base}/{parent.id}", headers=rows["desk"]).status_code == 200
    assert client.put(f"{base}/{parent.id}", headers=rows["desk"]).status_code == 200
    assert [p["id"] for p in client.get(base, headers=rows["desk"]).json()["items"]] == [parent.id]
    assert children(client, headers) == ["Asha", "Kabir"]
    assert progress(client, headers, first) == progress(client, headers, second) == 200
    assert progress(client, headers, stranger) == 403

    # Unlinking the first child keeps the other one.
    url = f"/api/v1/learners/{first.id}/parents/{parent.id}"
    assert client.delete(url, headers=rows["desk"]).status_code == 200
    assert progress(client, headers, first) == 403
    assert progress(client, headers, second) == 200
    assert parent.learner_id == second.id
    assert client.get("/api/v1/me/progress", headers=headers).status_code == 200

    assert client.delete(f"{base}/{parent.id}", headers=rows["desk"]).status_code == 200
    assert progress(client, headers, second) == 403
    assert children(client, headers) == []
    assert client.get("/api/v1/me/progress", headers=headers).status_code == 403
    assert not [e for e in db.tables[Entry].values() if e.kind == "parent_link"]


def test_parents_and_learners_cannot_manage_links(school):  # noqa: F811
    db, client, rows, parent, headers, first, second, _ = parent_world(school)
    url = f"/api/v1/learners/{second.id}/parents"
    assert client.put(f"{url}/{parent.id}", headers=headers).status_code == 403
    assert client.delete(f"{url}/{parent.id}", headers=headers).status_code == 403
    assert client.get(url, headers=headers).status_code == 403
    for path in ("billing", "licence", "enrollments", "profile"):
        assert client.get(f"/api/v1/me/{path}", headers=headers).status_code == 403
    not_parent = account(db, "learner", learner_id=first.id)
    refused = client.put(f"{url}/{not_parent.id}", headers=rows["desk"])
    assert refused.json()["error"]["code"] == "NOT_A_PARENT"


def test_changing_the_role_forgets_extra_children(school):  # noqa: F811
    db, client, rows, parent, headers, first, second, _ = parent_world(school)
    client.put(f"/api/v1/learners/{second.id}/parents/{parent.id}", headers=rows["desk"])
    owner = account(db, "owner")
    owner_headers = login_headers(client, owner.email, PASSWORD)
    url = f"/api/v1/users/{parent.id}"
    client.patch(url, json={"role": "receptionist"}, headers=owner_headers)
    client.patch(url, json={"role": "parent", "learner_id": first.id}, headers=owner_headers)
    assert progress(client, headers, second) == 403
    assert db.get(User, parent.id).learner_id == first.id
