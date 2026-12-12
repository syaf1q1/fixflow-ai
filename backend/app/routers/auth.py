"""Staff and contractor login for the website (FR-20, NFR-02)."""

from fastapi import APIRouter, HTTPException

router = APIRouter(prefix="/auth", tags=["auth"])


@router.post("/login")
def login() -> None:
    # TODO (Day 1):
    #   - look up the user by email (parameterised SQL)
    #   - if locked_until is in the future -> 423
    #   - check the password with app.security.passwords.verify_password
    #   - on failure: failed_logins += 1; after 5 -> lock for 15 minutes
    #   - on success: reset failed_logins, return a JWT (PyJWT) with user id and role
    #   - write an audit_log row either way (never log the password)
    raise HTTPException(status_code=501, detail="Not built yet")


@router.post("/verify-email")
def verify_email() -> None:
    # TODO (Day 1): check the one-time email token, mark email_verified = true.
    raise HTTPException(status_code=501, detail="Not built yet")
