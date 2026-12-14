from app.security.passwords import hash_password, password_problem, verify_password


def test_hash_is_not_the_password_and_verifies():
    hashed = hash_password("Correct-Horse-2026")
    assert "Correct-Horse-2026" not in hashed
    assert verify_password("Correct-Horse-2026", hashed)
    assert not verify_password("correct-horse-2026", hashed)


def test_password_rules():
    assert password_problem("Good-Password-1") is None
    assert password_problem("short") is not None
    assert password_problem("x" * 65) is not None
    assert password_problem(" Leading-space-pw") is not None
    assert password_problem("é" * 40) is not None  # 80 bytes: more than bcrypt reads
