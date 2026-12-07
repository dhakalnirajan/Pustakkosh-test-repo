from app.security import hash_password,verify_password,create_access_token
import jwt
from app.config import settings

def test_password_hash_round_trip():
    hashed=hash_password("correct horse battery staple")
    assert hashed!="correct horse battery staple"
    assert verify_password("correct horse battery staple",hashed)
    assert not verify_password("wrong password",hashed)

def test_access_token_has_type_and_subject():
    token=create_access_token("42", tenant_id=7, session_id="persisted-session-jti")
    payload=jwt.decode(token,settings.secret_key,algorithms=["HS256"])
    assert payload["sub"]=="42" and payload["type"]=="access"
    assert payload["tenant_id"] == 7 and payload["sid"] == "persisted-session-jti"
