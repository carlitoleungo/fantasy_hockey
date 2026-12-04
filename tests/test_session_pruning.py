"""Startup pruning of sessions past the cookie lifetime and expired OAuth nonces."""

import time

from db.connection import SESSION_MAX_AGE_SECONDS, prune_expired
from tests.helpers import insert_session, make_db


def test_prune_deletes_sessions_older_than_the_cookie_and_expired_states():
    conn = make_db()
    now = time.time()
    insert_session(conn, "fresh")
    insert_session(conn, "old")
    conn.execute("UPDATE user_sessions SET created_at = ? WHERE session_id = 'old'",
                 (now - SESSION_MAX_AGE_SECONDS - 60,))
    conn.execute("INSERT INTO oauth_states VALUES ('live', ?)", (now + 300,))
    conn.execute("INSERT INTO oauth_states VALUES ('dead', ?)", (now - 1,))
    conn.commit()

    assert prune_expired(conn, now) == (1, 1)
    assert [r[0] for r in conn.execute("SELECT session_id FROM user_sessions")] == ["fresh"]
    assert [r[0] for r in conn.execute("SELECT state FROM oauth_states")] == ["live"]
