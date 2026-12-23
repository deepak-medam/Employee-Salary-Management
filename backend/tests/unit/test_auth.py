import hashlib
from types import SimpleNamespace

import pytest

from app.auth import ROLE, csrf_token, digest, origin_check, user_view
from app.core import DomainError


def request(origin=None, scheme="http", netloc="127.0.0.1:8000"):
    headers = {"origin": origin} if origin else {}
    return SimpleNamespace(headers=headers, url=SimpleNamespace(scheme=scheme, netloc=netloc))


def test_digest_is_sha256_hex():
    assert digest("token") == hashlib.sha256(b"token").hexdigest()


def test_csrf_token_is_derived_but_distinct_from_the_session_digest():
    assert csrf_token("session") == csrf_token("session")
    assert csrf_token("session") not in (digest("session"), csrf_token("other"))


def test_user_view_carries_role():
    assert user_view("u1", "hr@example.test", "csrf") == {
        "id": "u1",
        "email": "hr@example.test",
        "role": ROLE,
        "csrf_token": "csrf",
    }


@pytest.mark.parametrize("origin", [None, "http://127.0.0.1:8000"])
def test_same_origin_or_no_origin_is_allowed(origin):
    origin_check(request(origin))


@pytest.mark.parametrize("origin", ["http://evil.test", "https://127.0.0.1:8000", "http://127.0.0.1:9999"])
def test_cross_origin_requests_are_rejected(origin):
    with pytest.raises(DomainError) as info:
        origin_check(request(origin))
    assert (info.value.code, info.value.status) == ("INVALID_ORIGIN", 403)
