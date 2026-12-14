import re

from app.security.codes import ALPHABET, code_matches, hash_code, new_code


def test_code_format_has_no_confusing_characters():
    for _ in range(50):
        code = new_code()
        assert re.fullmatch(r"[A-Z2-9]{4}-[A-Z2-9]{4}", code)
        assert not set(code.replace("-", "")) - set(ALPHABET)


def test_code_matches_however_it_is_typed():
    code = new_code()
    stored = hash_code(code)
    assert code not in stored
    assert code_matches(code.lower().replace("-", " "), stored)
    assert not code_matches("AAAA-AAAA" if code != "AAAA-AAAA" else "BBBB-BBBB", stored)
