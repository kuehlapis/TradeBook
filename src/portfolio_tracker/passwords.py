"""Password hashing with stdlib scrypt: slow on purpose, salted per user, constant-time compare."""

import hashlib
import hmac
import secrets

# scrypt cost: ~50 ms and 16 MB per hash, so guessing millions of passwords from a leaked DB is expensive.
N, R, P = 2**14, 8, 1


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    digest = hashlib.scrypt(password.encode(), salt=salt, n=N, r=R, p=P)
    return f"scrypt${N}${R}${P}${salt.hex()}${digest.hex()}"


def verify_password(password: str, stored: str) -> bool:
    _, n, r, p, salt, digest = stored.split("$")
    candidate = hashlib.scrypt(password.encode(), salt=bytes.fromhex(salt), n=int(n), r=int(r), p=int(p))
    return hmac.compare_digest(candidate, bytes.fromhex(digest))  # constant time: no timing leak


# Hash of a random password, checked when the email is unknown so both cases take the same time.
DUMMY_HASH = hash_password(secrets.token_urlsafe())
