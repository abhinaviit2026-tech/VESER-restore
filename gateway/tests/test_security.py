from app.core.security import (
    api_key_last4,
    api_key_prefix,
    create_access_token,
    decode_token,
    generate_api_key,
    hash_api_key,
    hash_password,
    verify_api_key,
    verify_password,
)


def test_api_key_format_and_hash_roundtrip():
    token = generate_api_key()
    assert token.startswith("vsp_")
    h = hash_api_key(token)
    assert h != token  # never store plaintext
    assert verify_api_key(token, h)
    assert not verify_api_key("vsp_wrong", h)
    assert api_key_prefix(token) == token[:12]
    assert api_key_last4(token) == token[-4:]


def test_password_hash_is_argon2_and_verifies():
    h = hash_password("supersecret123")
    assert h.startswith("$argon2")
    assert verify_password("supersecret123", h)
    assert not verify_password("nope", h)


def test_jwt_roundtrip():
    tok = create_access_token("user-123", extra={"admin": True})
    payload = decode_token(tok)
    assert payload["sub"] == "user-123"
    assert payload["admin"] is True
