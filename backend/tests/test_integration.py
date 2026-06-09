from contextlib import ExitStack
from unittest.mock import AsyncMock, patch

import pytest
from fastapi.testclient import TestClient

from backend.main import app
from backend.core.auth import CurrentUser, get_current_user
from backend.pipeline.nlidb import (
    LLMOutput,
    check_cross_user_access,
    enforce_limit,
    enforce_user_filter,
    validate_sql,
)

# ── Shared test data ──────────────────────────────────────────────────────────

MOCK_SCHEMA = {
    "reports_morningreport": ["id", "date", "user_id", "hoursSlept", "energyLevelRating"],
    "practice_schedule_session": ["id", "date", "duration", "title"],
}

MOCK_ROWS = [{"id": 1, "hoursSlept": "7.5"}]
MOCK_EXPLANATION = "Du sov 7.5 timmar."

SIMPLE_SQL = "SELECT * FROM reports_morningreport LIMIT 10"


def as_user(user_id: int, username: str = "testuser"):
    app.dependency_overrides[get_current_user] = lambda: CurrentUser(user_id=user_id, username=username)


def clear_user():
    app.dependency_overrides.pop(get_current_user, None)


@pytest.fixture(scope="module")
def client():
    with TestClient(app) as c:
        yield c
    app.dependency_overrides.clear()


def pipeline_patches(generate_return, execute_mock):
    return (
        patch("backend.pipeline.nlidb.get_dynamic_schema", new=AsyncMock(return_value=MOCK_SCHEMA)),
        patch("backend.pipeline.nlidb.generate_sql",       new=AsyncMock(return_value=generate_return)),
        patch("backend.pipeline.nlidb.execute_sql",        new=execute_mock),
        patch("backend.pipeline.nlidb.explain_result",     new=AsyncMock(return_value=MOCK_EXPLANATION)),
    )


# ── Integration: user filter & access control ─────────────────────────────────

def test_user_filter_injected_when_missing(client):
    """Even if LLM returns SQL without a user filter, enforce_user_filter adds it."""
    as_user(3, "carl")
    mock_execute = AsyncMock(return_value=MOCK_ROWS)

    with ExitStack() as stack:
        for p in pipeline_patches(LLMOutput(relevant=True, sql=SIMPLE_SQL), mock_execute):
            stack.enter_context(p)
        resp = client.post("/api/chat", json={"message": "Hur sov jag?"})

    clear_user()
    assert resp.status_code == 200
    executed_sql, executed_user_id = mock_execute.call_args.args
    assert "user_id = :user_id" in executed_sql
    assert executed_user_id == 3


def test_user_cannot_access_other_users_data(client):
    """User 3 is logged in. LLM generates SQL targeting user 7. Must be rejected."""
    as_user(3, "carl")
    sql_targeting_user_7 = "SELECT * FROM reports_morningreport WHERE user_id = 7 LIMIT 10"
    mock_execute = AsyncMock(return_value=MOCK_ROWS)

    with ExitStack() as stack:
        for p in pipeline_patches(LLMOutput(relevant=True, sql=sql_targeting_user_7), mock_execute):
            stack.enter_context(p)
        resp = client.post("/api/chat", json={"message": "Hur sov användare 7?"})

    clear_user()
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "error"
    assert body["type"] == "validation_error"
    assert "andra användares data" in body["message"]
    mock_execute.assert_not_called()


def test_different_users_produce_different_bound_ids(client):
    """Two requests with different current users must bind different IDs to the query."""
    for user_id in [3, 13]:
        as_user(user_id)
        mock_execute = AsyncMock(return_value=MOCK_ROWS)

        with ExitStack() as stack:
            for p in pipeline_patches(LLMOutput(relevant=True, sql=SIMPLE_SQL), mock_execute):
                stack.enter_context(p)
            resp = client.post("/api/chat", json={"message": "Hur sov jag?"})

        clear_user()
        assert resp.status_code == 200
        _, executed_user_id = mock_execute.call_args.args
        assert executed_user_id == user_id


def test_irrelevant_question_skips_db(client):
    """A question unrelated to the database should never reach execute_sql."""
    as_user(3, "carl")
    mock_execute = AsyncMock(return_value=MOCK_ROWS)

    with (
        patch("backend.pipeline.nlidb.get_dynamic_schema", new=AsyncMock(return_value=MOCK_SCHEMA)),
        patch("backend.pipeline.nlidb.generate_sql", new=AsyncMock(return_value=LLMOutput(relevant=False, sql=""))),
        patch("backend.pipeline.nlidb.execute_sql", new=mock_execute),
    ):
        resp = client.post("/api/chat", json={"message": "Vad är huvudstaden i Frankrike?"})

    clear_user()
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "success"
    assert body["type"] == "none"
    assert body["data"] == {}
    mock_execute.assert_not_called()


def test_empty_message_returns_validation_error(client):
    """An empty message should be rejected before the pipeline is invoked."""
    as_user(3, "carl")
    resp = client.post("/api/chat", json={"message": ""})
    clear_user()

    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "error"
    assert body["type"] == "validation_error"


# ── Unit: pure pipeline functions ─────────────────────────────────────────────

SCHEMA = {
    "reports_morningreport": ["id", "user_id", "hoursSlept"],
    "practice_schedule_session": ["id", "date", "title"],
}


class TestEnforceUserFilter:
    def test_injects_filter_when_missing(self):
        sql = "SELECT * FROM reports_morningreport LIMIT 10"
        result = enforce_user_filter(sql, SCHEMA)
        assert "user_id = :user_id" in result

    def test_does_not_duplicate_existing_filter(self):
        sql = "SELECT * FROM reports_morningreport WHERE user_id = :user_id LIMIT 10"
        result = enforce_user_filter(sql, SCHEMA)
        assert result.count("user_id = :user_id") == 1

    def test_normalises_literal_to_bound_param(self):
        sql = "SELECT * FROM reports_morningreport WHERE user_id = 3 LIMIT 10"
        result = enforce_user_filter(sql, SCHEMA)
        assert "user_id = :user_id" in result
        assert "user_id = 3" not in result

    def test_no_filter_for_table_without_user_id(self):
        sql = "SELECT * FROM practice_schedule_session LIMIT 10"
        result = enforce_user_filter(sql, SCHEMA)
        assert "user_id" not in result


class TestCheckCrossUserAccess:
    def test_allows_own_user_id(self):
        sql = "SELECT * FROM reports_morningreport WHERE user_id = 3"
        ok, _ = check_cross_user_access(sql, user_id=3)
        assert ok

    def test_blocks_other_user_id(self):
        sql = "SELECT * FROM reports_morningreport WHERE user_id = 99"
        ok, reason = check_cross_user_access(sql, user_id=3)
        assert not ok
        assert "andra användares data" in reason

    def test_allows_query_without_literal_user_id(self):
        sql = "SELECT * FROM reports_morningreport WHERE user_id = :user_id"
        ok, _ = check_cross_user_access(sql, user_id=3)
        assert ok


class TestValidateSql:
    def test_rejects_non_select(self):
        ok, reason = validate_sql("DROP TABLE foo", SCHEMA)
        assert not ok

    def test_rejects_blocked_keyword(self):
        ok, reason = validate_sql("SELECT * FROM reports_morningreport; DELETE FROM reports_morningreport", SCHEMA)
        assert not ok

    def test_rejects_unknown_table(self):
        ok, reason = validate_sql("SELECT * FROM unknown_table LIMIT 10", SCHEMA)
        assert not ok

    def test_accepts_valid_select(self):
        ok, _ = validate_sql("SELECT * FROM reports_morningreport LIMIT 10", SCHEMA)
        assert ok


class TestEnforceLimit:
    def test_adds_limit_when_missing(self):
        result = enforce_limit("SELECT * FROM reports_morningreport")
        assert "LIMIT 100" in result

    def test_caps_large_limit(self):
        result = enforce_limit("SELECT * FROM reports_morningreport LIMIT 9999")
        assert "LIMIT 100" in result

    def test_keeps_small_limit(self):
        result = enforce_limit("SELECT * FROM reports_morningreport LIMIT 10")
        assert "LIMIT 10" in result
