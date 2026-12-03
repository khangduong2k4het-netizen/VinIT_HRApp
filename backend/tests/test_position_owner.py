"""Position owner (the HR Recruiter who runs a position) and the JD flag HR Lead sets for them."""

import os
from pathlib import Path
from uuid import uuid4

import pytest
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

pytestmark = pytest.mark.skipif(
    not os.environ.get("TEST_DATABASE_URL"),
    reason="Set TEST_DATABASE_URL to a disposable local migrated *_test database",
)

if os.environ.get("TEST_DATABASE_URL"):
    from app.db.database import engine
    from test_phase1_integration import client, create_test_department, headers, seed  # noqa: F401

MIGRATION = Path(__file__).resolve().parents[2] / "supabase" / "migrations" / "00042_position_owner_and_jd_flag.sql"


def _user(name: str, *roles: str) -> str:
    user = str(uuid4())
    with engine.begin() as conn:
        conn.execute(
            text("INSERT INTO auth.users(id, email) VALUES (:id, :email)"), {"id": user, "email": f"{user}@example.org"}
        )
        conn.execute(
            text("INSERT INTO app_private.user_profiles(user_id, display_name) VALUES (:id, :name)"),
            {"id": user, "name": name},
        )
        for role in roles:
            conn.execute(
                text("INSERT INTO app_private.user_role_assignments(user_id, role_code) VALUES (:id, :r)"),
                {"id": user, "r": role},
            )
    return user


@pytest.fixture
def team(seed):
    """seed + an HR Lead, a second recruiter, and seed['hr'] owning seed['pos']."""
    with engine.begin() as conn:
        conn.execute(
            text(
                "UPDATE app_private.positions SET status = 'OPEN', owner_user_id = :hr, owner_assigned_at = NOW() WHERE position_id = :p"
            ),
            {"hr": seed["hr"], "p": seed["pos"]},
        )
    return {**seed, "lead": _user("Lead", "HR_LEAD"), "rec2": _user("Recruiter Two", "HR_RECRUITER")}


def _position(client, team, user, position=None):
    response = client.get(f"/v1/positions/{position or team['pos']}", headers=headers(user))
    assert response.status_code == 200, response.text
    return response.json()


def _latest_jd(position_id):
    with engine.connect() as conn:
        return str(
            conn.execute(
                text("""SELECT jd_version_id FROM app_private.jd_versions WHERE position_id = :p
            ORDER BY version_number DESC LIMIT 1"""),
                {"p": position_id},
            ).scalar_one()
        )


def _save_jd(client, team, user, content, note=None):
    body = {"content_text": content, "expected_jd_version_id": _latest_jd(team["pos"])}
    if note is not None:
        body["note_to_owner"] = note
    return client.post(f"/v1/positions/{team['pos']}/jd-versions", headers=headers(user), json=body)


def _queue_types(client, user):
    response = client.get("/v1/dashboard/work-queue", headers=headers(user))
    assert response.status_code == 200, response.text
    return {(item["type"], item["priority"]) for item in response.json()["items"] if item["type"].startswith("JD_")}


def _audit(position_id):
    with engine.connect() as conn:
        return conn.execute(
            text("""SELECT action_type, metadata::text FROM app_private.audit_events
            WHERE position_id = :p ORDER BY created_at, event_id"""),
            {"p": position_id},
        ).all()


def _assignment_active(position, user) -> bool:
    with engine.connect() as conn:
        return (
            conn.execute(
                text("""SELECT 1 FROM app_private.position_assignments WHERE position_id = :p AND user_id = :u
            AND position_role = 'HR_RECRUITER' AND revoked_at IS NULL"""),
                {"p": position, "u": user},
            ).first()
            is not None
        )


# ---- owner -----------------------------------------------------------------------------------------


def test_owner_when_a_position_is_created(client, team):
    payload = {
        "department_id": create_test_department(),
        "title": "Data Engineer",
        "jd_content": "Synthetic JD",
        "hiring_manager_user_id": team["hm"],
    }
    # A recruiter owns what they create and cannot hand it to someone else.
    assert (
        client.post(
            "/v1/positions", headers=headers(team["hr"]), json={**payload, "owner_user_id": team["rec2"]}
        ).status_code
        == 403
    )
    own = client.post("/v1/positions", headers=headers(team["hr"]), json=payload)
    assert own.status_code == 201, own.text
    assert own.json()["owner_user_id"] == team["hr"]
    # HR Lead must pick an active recruiter, other than the Hiring Manager.
    lead = headers(team["lead"])
    assert client.post("/v1/positions", headers=lead, json=payload).status_code == 400
    assert (
        client.post("/v1/positions", headers=lead, json={**payload, "owner_user_id": team["other"]}).status_code == 400
    )
    assert client.post("/v1/positions", headers=lead, json={**payload, "owner_user_id": team["hm"]}).status_code == 400
    assert (
        client.post("/v1/positions", headers=lead, json={**payload, "owner_user_id": team["lead"]}).status_code == 400
    )
    handed = client.post("/v1/positions", headers=lead, json={**payload, "owner_user_id": team["rec2"]})
    assert handed.status_code == 201, handed.text
    position = handed.json()["position_id"]
    assert _assignment_active(position, team["rec2"]) and not _assignment_active(position, team["lead"])
    shown = _position(client, team, team["rec2"], position)
    assert (shown["owner_user_id"], shown["owner_name"], shown["owner_email"]) == (
        team["rec2"],
        "Recruiter Two",
        f"{team['rec2']}@example.org",
    )
    assert shown["owner_assigned_by_name"] == "Lead"

    # The recruiter picker lists recruiters only.
    # Search by name: the shared test database holds more recruiters than one page (50) of the directory.
    def picker(name):
        return {
            u["user_id"]
            for u in client.get("/v1/users", headers=lead, params={"role": "HR_RECRUITER", "search": name}).json()
        }

    tag = team["rec2"][:8]
    with engine.begin() as conn:
        conn.execute(
            text("UPDATE app_private.user_profiles SET display_name = :name WHERE user_id = :id"),
            {"name": f"Recruiter Two {tag}", "id": team["rec2"]},
        )
        hm_name = conn.execute(
            text("SELECT display_name FROM app_private.user_profiles WHERE user_id = :id"), {"id": team["hm"]}
        ).scalar_one()
    assert team["rec2"] in picker(f"Recruiter Two {tag}")
    assert team["hm"] not in picker(hm_name)


def test_list_filters_by_owner_and_flag(client, team):
    lead = headers(team["lead"])
    ids = lambda params: {p["position_id"] for p in client.get("/v1/positions", headers=lead, params=params).json()}
    assert ids({"owner_id": team["hr"]}) == {team["pos"]}
    assert ids({"owner_id": "none"}) == {team["pos2"]}
    assert ids({"jd_flag": "any"}) == set()
    assert client.get("/v1/positions", headers=lead, params={"owner_id": "not-a-uuid"}).status_code == 400
    assert client.get("/v1/positions", headers=lead, params={"jd_flag": "BOGUS"}).status_code == 422
    assert {
        p["position_id"]
        for p in client.get("/v1/positions", headers=headers(team["hr"]), params={"owner_id": "me"}).json()
    } == {team["pos"]}
    assert (
        client.post(
            f"/v1/positions/{team['pos']}/jd-flag/request", headers=lead, json={"message": "Thêm yêu cầu SQL"}
        ).status_code
        == 200
    )
    assert ids({"jd_flag": "CHANGE_REQUESTED"}) == {team["pos"]} and ids({"jd_flag": "EDITED_BY_LEAD"}) == set()


def test_hr_lead_hands_a_position_to_another_recruiter(client, team):
    url = f"/v1/positions/{team['pos']}/owner"
    lead = headers(team["lead"])
    # Only HR Lead / Admin; the owner must be an active recruiter who is not the position's HM.
    assert client.put(url, headers=headers(team["hr"]), json={"owner_user_id": team["rec2"]}).status_code == 403
    assert client.put(url, headers=lead, json={"owner_user_id": team["hm"]}).status_code == 400
    assert client.put(url, headers=lead, json={"owner_user_id": team["hr"]}).status_code == 400  # already the owner
    assert (
        client.post(
            f"/v1/positions/{team['pos']}/jd-flag/request", headers=lead, json={"message": "Bổ sung yêu cầu"}
        ).status_code
        == 200
    )
    moved = client.put(url, headers=lead, json={"owner_user_id": team["rec2"]})
    assert moved.status_code == 200, moved.text
    assert moved.json() == {"previous_owner_user_id": team["hr"], "owner_user_id": team["rec2"]}
    assert not _assignment_active(team["pos"], team["hr"]) and _assignment_active(team["pos"], team["rec2"])
    assert client.get(f"/v1/positions/{team['pos']}", headers=headers(team["hr"])).status_code == 403
    # The flag stays with the position: the new owner sees it.
    assert _position(client, team, team["rec2"])["jd_flag"] == "CHANGE_REQUESTED"
    assert ("JD_CHANGE_REQUESTED", "HIGH") in _queue_types(client, team["rec2"])
    # Handing it back while keeping the previous owner as a supporting recruiter.
    back = client.put(url, headers=lead, json={"owner_user_id": team["hr"], "keep_previous": True})
    assert back.status_code == 200
    assert _assignment_active(team["pos"], team["hr"]) and _assignment_active(team["pos"], team["rec2"])
    assert _queue_types(client, team["rec2"]) == set()  # JD flag work goes to the owner only
    actions = [row[0] for row in _audit(team["pos"])]
    assert actions.count("CHANGE_POSITION_OWNER") == 2


# ---- JD flag -----------------------------------------------------------------------------------------


def test_hr_lead_edit_flags_the_jd_until_the_owner_has_seen_it(client, team):
    lead, owner = team["lead"], team["hr"]
    saved = _save_jd(client, team, lead, "JD v2 by the lead", note="Đã thêm yêu cầu tiếng Anh")
    assert saved.status_code == 201, saved.text
    assert saved.json()["jd_flag"] == "EDITED_BY_LEAD"
    shown = _position(client, team, owner)
    assert (shown["jd_flag"], shown["jd_flag_note"], shown["jd_flag_by_name"], shown["jd_flag_version_number"]) == (
        "EDITED_BY_LEAD",
        "Đã thêm yêu cầu tiếng Anh",
        "Lead",
        2,
    )
    assert _queue_types(client, owner) == {("JD_EDITED_BY_LEAD", "MEDIUM")}
    assert _queue_types(client, team["hm"]) == set() and _queue_types(client, team["lead"]) == set()
    # The owner editing again keeps the flag: they still have to mark the Lead's change as seen.
    assert _save_jd(client, team, owner, "JD v3 by the owner").json()["jd_flag"] == "EDITED_BY_LEAD"
    # Only the owner marks it seen.
    ack = f"/v1/positions/{team['pos']}/jd-flag/acknowledge"
    assert client.post(ack, headers=headers(team["hm"])).status_code == 403
    assert client.post(ack, headers=headers(team["hr2"])).status_code == 403
    assert client.post(ack, headers=headers(owner)).status_code == 200
    assert _position(client, team, owner)["jd_flag"] is None
    assert client.post(ack, headers=headers(owner)).status_code == 409
    assert _queue_types(client, owner) == set()
    # The owner's own edits never raise a flag.
    assert _save_jd(client, team, owner, "JD v4 by the owner", note="ignored").json()["jd_flag"] is None
    actions = [row[0] for row in _audit(team["pos"])]
    assert "JD_EDITED_BY_LEAD" in actions and "JD_FLAG_ACKNOWLEDGED" in actions


def test_change_request_is_resolved_by_a_new_jd_version(client, team):
    lead, owner = headers(team["lead"]), team["hr"]
    url = f"/v1/positions/{team['pos']}/jd-flag/request"
    # Only HR Lead / Admin ask; the message is required; a position needs an owner.
    assert client.post(url, headers=headers(owner), json={"message": "x"}).status_code == 403
    assert client.post(url, headers=headers(team["hm"]), json={"message": "x"}).status_code == 403
    assert client.post(url, headers=lead, json={"message": "   "}).status_code == 400
    assert client.post(url, headers=lead, json={"message": ""}).status_code == 422
    assert (
        client.post(f"/v1/positions/{team['pos2']}/jd-flag/request", headers=lead, json={"message": "x"}).status_code
        == 400
    )
    assert client.post(url, headers=lead, json={"message": "Bổ sung kinh nghiệm Kubernetes"}).status_code == 200
    shown = _position(client, team, owner)
    assert (shown["jd_flag"], shown["jd_flag_note"], shown["jd_flag_version_number"]) == (
        "CHANGE_REQUESTED",
        "Bổ sung kinh nghiệm Kubernetes",
        None,
    )
    assert _queue_types(client, owner) == {("JD_CHANGE_REQUESTED", "HIGH")}
    # "Seen" does not clear a request: the JD has to change.
    assert client.post(f"/v1/positions/{team['pos']}/jd-flag/acknowledge", headers=headers(owner)).status_code == 409
    saved = _save_jd(client, team, owner, "JD v2 with Kubernetes")
    assert saved.status_code == 201 and saved.json()["jd_flag"] is None
    assert _position(client, team, owner)["jd_flag"] is None
    assert "JD_FLAG_RESOLVED" in [row[0] for row in _audit(team["pos"])]


def test_lead_editing_a_requested_jd_and_removing_the_flag(client, team):
    lead = headers(team["lead"])
    assert (
        client.post(
            f"/v1/positions/{team['pos']}/jd-flag/request", headers=lead, json={"message": "Sửa mục lương"}
        ).status_code
        == 200
    )
    # HR Lead does it themselves: the request becomes "edited by HR Lead".
    assert _save_jd(client, team, team["lead"], "JD v2 by the lead").json()["jd_flag"] == "EDITED_BY_LEAD"
    flag = f"/v1/positions/{team['pos']}/jd-flag"
    assert client.delete(flag, headers=headers(team["hr"])).status_code == 403
    assert client.delete(flag, headers=lead).status_code == 200
    assert _position(client, team, team["hr"])["jd_flag"] is None
    assert client.delete(flag, headers=lead).status_code == 409
    flag_actions = [row[0] for row in _audit(team["pos"]) if row[0].startswith("JD_")]
    assert flag_actions == ["JD_CHANGE_REQUESTED", "JD_EDITED_BY_LEAD", "JD_FLAG_CLEARED"]


def test_flag_audit_and_queue_carry_no_candidate_data(client, team):
    lead = headers(team["lead"])
    _save_jd(client, team, team["lead"], "JD v2", note="Xem lại phần kỹ năng")
    client.post(f"/v1/positions/{team['pos']}/jd-flag/request", headers=lead, json={"message": "Thêm SQL"})
    for _, metadata in _audit(team["pos"]):
        assert "Candidate" not in (metadata or "")
    items = client.get("/v1/dashboard/work-queue", headers=headers(team["hr"])).json()["items"]
    jd_items = [item for item in items if item["type"].startswith("JD_")]
    assert jd_items and all(
        item["target"] == {"pathname": f"/positions/{team['pos']}", "search": "tab=jd"} for item in jd_items
    )
    assert all("Candidate" not in str(item) for item in jd_items)


# ---- access matrix -------------------------------------------------------------------------------------


def test_a_recruiter_cannot_reach_another_recruiters_position(client, team):
    """hr owns pos; hr2 runs pos2. Neither reaches the other's position, applications or flags."""
    other_pos, other_app = team["pos2"], team["app2"]
    hr = headers(team["hr"])
    for path in (
        f"/v1/positions/{other_pos}",
        f"/v1/positions/{other_pos}/workspace",
        f"/v1/positions/{other_pos}/jd-versions",
        f"/v1/positions/{other_pos}/status-events",
        f"/v1/criteria/position/{other_pos}/versions",
        f"/v1/applications/{other_app}",
    ):
        assert client.get(path, headers=hr).status_code == 403, path
    assert client.get("/v1/applications", headers=hr, params={"position_id": other_pos}).status_code == 403
    assert client.post(f"/v1/positions/{other_pos}/jd-flag/acknowledge", headers=hr).status_code == 403
    assert (
        client.post(f"/v1/positions/{other_pos}/jd-flag/request", headers=hr, json={"message": "x"}).status_code == 403
    )
    assert client.delete(f"/v1/positions/{other_pos}/jd-flag", headers=hr).status_code == 403
    assert (
        client.put(f"/v1/positions/{other_pos}/owner", headers=hr, json={"owner_user_id": team["hr"]}).status_code
        == 403
    )
    assert {p["position_id"] for p in client.get("/v1/positions", headers=hr).json()} == {team["pos"]}
    assert {i["position_id"] for i in client.get("/v1/dashboard/work-queue", headers=hr).json()["items"]} <= {
        team["pos"]
    }


# ---- migration -------------------------------------------------------------------------------------------


def test_migration_backfills_owners_and_can_run_again(team):
    with engine.begin() as conn:
        conn.execute(
            text("UPDATE app_private.positions SET owner_user_id = NULL WHERE position_id IN (:a, :b)"),
            {"a": team["pos"], "b": team["pos2"]},
        )
    sql = MIGRATION.read_text(encoding="utf-8")
    for _ in range(2):
        with engine.begin() as conn:
            conn.exec_driver_sql(sql)
    with engine.connect() as conn:
        owners = dict(
            conn.execute(text("SELECT position_id::text, owner_user_id::text FROM app_private.positions")).all()
        )
    assert owners[team["pos"]] == team["hr"] and owners[team["pos2"]] == team["hr2"]


@pytest.mark.parametrize(
    "assignment",
    [
        "jd_flag = 'SOMETHING'",
        "jd_flag = 'EDITED_BY_LEAD'",  # a flag needs its time
        "jd_flag_note = 'orphan note'",  # no flag, no fields
        "jd_flag = 'CHANGE_REQUESTED', jd_flag_at = NOW(), jd_flag_note = repeat('x', 2001)",
    ],
)
def test_flag_constraints(team, assignment):
    with pytest.raises(IntegrityError):
        with engine.begin() as conn:
            conn.execute(
                text(f"UPDATE app_private.positions SET {assignment} WHERE position_id = :p"), {"p": team["pos"]}
            )
