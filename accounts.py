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

import ipaddress
import time

PROJECT_VAR = "FIREBASE_PROJECT_ID"
EMULATOR_VAR = "FIREBASE_AUTH_EMULATOR_HOST"   # read by firebase-admin itself
API_KEY_VAR = "FIREBASE_API_KEY"               # X2 part 2: the browser's web config
AUTH_DOMAIN_VAR = "FIREBASE_AUTH_DOMAIN"
EMULATOR_API_KEY = "emulator-api-key"          # the Auth emulator accepts any key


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


def web_config(env, project_id):
    """What the browser needs to start Firebase Auth (X2 part 2), for
    /api/config. None of it is secret (every Firebase web app ships it to the
    browser), but none of it is committed either: it comes from the
    environment. With the Auth emulator, the key and domain may be left out,
    since the emulator accepts anything. Raises ValueError naming what's
    missing."""
    emulator = (env.get(EMULATOR_VAR) or "").strip()
    api_key = (env.get(API_KEY_VAR) or "").strip()
    domain = (env.get(AUTH_DOMAIN_VAR) or "").strip()
    if emulator:
        api_key = api_key or EMULATOR_API_KEY
        domain = domain or f"{project_id}.firebaseapp.com"
    missing = [name for name, value in ((API_KEY_VAR, api_key), (AUTH_DOMAIN_VAR, domain))
               if not value]
    if missing:
        raise ValueError(f"Accounts mode needs {' and '.join(missing)} (from the Firebase"
                         " console's web app config) so the browser can sign in")
    out = {"firebase": {"apiKey": api_key, "authDomain": domain, "projectId": project_id}}
    if emulator:
        out["auth_emulator"] = f"http://{emulator}"
    return out


def is_loopback(host):
    """True for an address only this machine can reach: localhost, 127.x, ::1."""
    if host.strip().lower() == "localhost":
        return True
    try:
        return ipaddress.ip_address(host.strip().strip("[]")).is_loopback
    except ValueError:
        return False


def emulator_refusal(env, host):
    """Why accounts mode must not start, or None. With the emulator variable
    set, firebase-admin accepts unsigned tokens, so anyone who can reach the
    app could sign in as anyone: only a loopback address is safe."""
    if not (env.get(EMULATOR_VAR) or "").strip() or is_loopback(host):
        return None
    return (f"{EMULATOR_VAR} is set, so the app accepts unsigned emulator tokens; it must"
            f" listen on 127.0.0.1, localhost or ::1, not {host}. Unset {EMULATOR_VAR}"
            " on a real server.")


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
