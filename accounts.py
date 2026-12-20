"""Accounts mode (X2 part 1): who is calling, proven by a Firebase ID token.

Accounts mode is on only when FIREBASE_PROJECT_ID is set and the app is not
in a demo mode (--demo, --demo-slow, --public-demo). Otherwise the app runs in
Viewing-as mode, exactly as before: the X-Viewer-Id picker, open reads.

A verifier is one function, token -> {"uid", "email", "name"}, raising
InvalidToken for anything it won't accept. The app only ever calls that
function, so tests hand create_app a fake one. The real one wraps
firebase-admin, imported here only when accounts mode starts, so plain runs
and the container never load it.
"""

import time

PROJECT_VAR = "FIREBASE_PROJECT_ID"
EMULATOR_VAR = "FIREBASE_AUTH_EMULATOR_HOST"   # read by firebase-admin itself


class InvalidToken(Exception):
    """Missing, malformed, expired or from another project."""


class VerifierUnavailable(Exception):
    """The verifier couldn't fetch Google's public certificates: not the
    caller's fault, so the app answers 503, not 401."""


def project_from_env(env, demo):
    """The Firebase project id if accounts mode should be on, else None."""
    project = (env.get(PROJECT_VAR) or "").strip()
    if not project or demo:
        return None
    return project


def bearer_token(header):
    """The token from an `Authorization: Bearer <token>` header, or None."""
    scheme, _, token = (header or "").partition(" ")
    token = token.strip()
    if scheme.lower() != "bearer" or not token or " " in token:
        return None
    return token


def checked_claims(claims, now=None):
    """The three fields the app uses, from verified claims. The expiry is
    checked here too: firebase-admin skips every time check for emulator
    tokens, and checking again in production costs nothing."""
    now = time.time() if now is None else now
    exp = claims.get("exp")
    if not isinstance(exp, (int, float)) or isinstance(exp, bool) or exp <= now:
        raise InvalidToken("expired")
    uid = claims.get("uid") or claims.get("sub")
    if not isinstance(uid, str) or not uid:
        raise InvalidToken("no uid")
    return {"uid": uid, "email": claims.get("email"), "name": claims.get("name")}


def firebase_verifier(project_id):
    """The real verifier: firebase-admin's verify_id_token for this project.

    In production it checks the RS256 signature against Google's public
    certificates (fetched over HTTPS and cached), the audience and issuer
    (this project), and the expiry. With FIREBASE_AUTH_EMULATOR_HOST set, it
    accepts the emulator's unsigned tokens, checking audience and issuer only;
    checked_claims adds the expiry. No service account is needed to verify
    ID tokens, so the app is given a credential that holds no key at all.
    Revocation is not checked (that needs a service account and a network call
    per request): a revoked token works until it expires, at most an hour.
    """
    try:
        import firebase_admin
    except ImportError:
        raise SystemExit("Accounts mode needs firebase-admin: "
                         "pip install -r requirements-accounts.txt")
    import google.auth.credentials
    from firebase_admin import auth, credentials

    class NoKey(credentials.Base):
        def get_credential(self):
            return google.auth.credentials.AnonymousCredentials()

    app = firebase_admin.initialize_app(NoKey(), options={"projectId": project_id},
                                        name=f"tabby-{project_id}-{id(NoKey)}")

    def verify(token):
        try:
            claims = auth.verify_id_token(token, app=app)
        except auth.CertificateFetchError:
            raise VerifierUnavailable() from None
        except (ValueError, auth.InvalidIdTokenError, auth.ExpiredIdTokenError) as error:
            raise InvalidToken(type(error).__name__) from None
        return checked_claims(claims)

    return verify
