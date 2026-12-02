from portfolio_tracker.passwords import hash_password, verify_password


def test_hash_verifies_and_is_salted() -> None:
    h = hash_password("correct horse")
    assert verify_password("correct horse", h)
    assert not verify_password("Correct horse", h)
    assert "correct horse" not in h
    assert hash_password("correct horse") != h  # random salt: same password, different hash
