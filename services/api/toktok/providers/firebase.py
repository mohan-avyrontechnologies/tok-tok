"""Firebase Cloud Messaging: the half of delivery that reaches a closed app.

Everything else in this product reaches a person through a socket, which
exists only while the app is open. This module is what happens when it is
not — the phone is in a pocket, the app was swiped away three hours ago, and
a message arrives anyway.

Two decisions are worth stating.

**HTTP v1, not the legacy endpoint.** The ``fcm.googleapis.com/fcm/send`` API
that most tutorials still show was turned off in 2024. v1 costs one thing: a
bare API key is no longer enough, so the service account below has to mint an
OAuth access token before it can send anything. That token is cached — a token
exchange per notification would double the latency of every send and spend
quota for nothing.

**One request per token.** v1 removed the batch endpoint, and multicast went
with it. Sending to a person's three devices is three requests, issued
concurrently over one connection pool. At the scale of "the devices belonging
to one user" that is the whole story; a product fanning out to a million
subscribers would need topics, which is a different problem and not this one.

Nothing outside ``providers/`` knows Firebase exists. The worker asks the
registry for a ``PushProvider`` and calls ``send``.
"""

from __future__ import annotations

import asyncio
import base64
import binascii
import datetime as dt
import json
from pathlib import Path
from typing import Any

import httpx
import jwt

from toktok.config import Settings
from toktok.core.errors import ProviderError
from toktok.logging import get_logger
from toktok.providers.interfaces import PushResult

log = get_logger(__name__)

# Where a service account trades a signed assertion for an access token.
_TOKEN_URL = "https://oauth2.googleapis.com/token"
_JWT_GRANT = "urn:ietf:params:oauth:grant-type:jwt-bearer"
# The only scope FCM needs. Narrower than `cloud-platform`, which the same key
# would also be accepted for — a leaked token should be able to send
# notifications and nothing else.
_SCOPE = "https://www.googleapis.com/auth/firebase.messaging"

# Google issues hour-long tokens. Renewing a minute early means no request
# ever races an expiry it read a moment ago.
_TOKEN_TTL_SECONDS = 3600
_RENEW_MARGIN_SECONDS = 60

# Error codes FCM returns for a token that will never work again: the app was
# uninstalled, the token was regenerated, or it belongs to another sender.
# Everything else — UNAVAILABLE, INTERNAL, QUOTA_EXCEEDED — is this minute's
# problem, and the token stays.
#: Codes that mean *this token* will never accept another message.
#:
#: `UNREGISTERED` is an uninstalled app or a token Firebase has replaced.
#: `SENDER_ID_MISMATCH` is a token minted for a different Firebase project.
#: Both are properties of the registration, and the only repair is for the
#: phone to register again — so the row is deleted.
_DEAD_TOKEN_CODES = frozenset({"UNREGISTERED", "SENDER_ID_MISMATCH"})

#: Codes that mean *this message* was wrong, which is our fault and not the
#: device's.
#:
#: `INVALID_ARGUMENT` used to be in the set above, and that was a category
#: error with teeth. It says "the payload you sent is malformed"; treating it
#: as "this phone is gone" turns any bug in an envelope into the silent,
#: permanent destruction of somebody's push registration.
#:
#: Which is exactly what happened. The data-only envelope was missing its
#: `message` wrapper, so every speak push came back `INVALID_ARGUMENT`, and
#: every one of them deleted the device row. One announced message would
#: arrive; the next had no device to send to and was silent with nothing
#: anywhere saying why. Opening the app re-registered the token and bought
#: exactly one more.
#:
#: So these are logged at error — somebody has to fix the payload — and the
#: token is left alone.
_OUR_BUG_CODES = frozenset({"INVALID_ARGUMENT", "THIRD_PARTY_AUTH_ERROR"})


def load_credentials(raw: str) -> dict[str, Any]:
    """Read a service account key from whatever form it arrived in.

    The same file gets supplied three ways, and all three are worth accepting
    rather than being a deployment note nobody reads:

    - the JSON itself, which is what the Firebase console downloads;
    - a path to it, which is what a mounted secret looks like;
    - base64 of the JSON, which is how people get around hosting dashboards
      that mangle the newlines inside ``private_key`` — and those newlines are
      load-bearing, because a PEM body with its line breaks eaten will not
      parse, and the error says nothing about where it came from.

    Raises ``ProviderError`` naming the setting: every caller is starting up,
    and the useful outcome is a container that refuses to boot with a sentence
    explaining what to fix.
    """
    text = raw.strip()
    if not text:
        raise ProviderError("TOKTOK_FIREBASE_CREDENTIALS is empty.")

    if not text.startswith("{"):
        # A path is the likelier reading of a short one-line value; base64 of
        # a service account key is always a couple of kilobytes.
        path = Path(text)
        if len(text) < 512 and path.is_file():
            text = path.read_text(encoding="utf-8")
        else:
            try:
                text = base64.b64decode(text, validate=True).decode("utf-8")
            except (binascii.Error, UnicodeDecodeError, ValueError) as exc:
                raise ProviderError(
                    "TOKTOK_FIREBASE_CREDENTIALS is neither JSON, a readable file path, "
                    "nor base64. Use the service account key the Firebase console "
                    "downloaded, or the path to it."
                ) from exc

    try:
        parsed = json.loads(text)
    except ValueError as exc:
        raise ProviderError(
            "TOKTOK_FIREBASE_CREDENTIALS is not valid JSON. If it was pasted into a "
            "dashboard field, the newlines inside private_key were probably eaten — "
            "base64 the whole file instead."
        ) from exc

    if not isinstance(parsed, dict):
        raise ProviderError("TOKTOK_FIREBASE_CREDENTIALS must be a service account object.")

    missing = [key for key in ("client_email", "private_key", "project_id") if not parsed.get(key)]
    if missing:
        raise ProviderError(
            f"TOKTOK_FIREBASE_CREDENTIALS is missing {', '.join(missing)}. That is the "
            "service account key from Project settings -> Service accounts, not the "
            "google-services.json the app is built with."
        )
    return parsed


class FirebasePushProvider:
    """Notifications for a device that is not listening."""

    name = "firebase"

    def __init__(self, settings: Settings) -> None:
        if not settings.firebase_credentials:
            # At construction, so a deployment that selects this driver with
            # no key fails while starting up and names the setting — rather
            # than accepting reminders and dropping them one at a time.
            raise ProviderError(
                "TOKTOK_FIREBASE_CREDENTIALS is not set, but TOKTOK_PUSH_DRIVER is 'firebase'."
            )
        credentials = load_credentials(settings.firebase_credentials)
        self._client_email = str(credentials["client_email"])
        self._private_key = str(credentials["private_key"])
        # The override exists for a service account with access to more than
        # one project; normally the key names its own.
        self._project_id = settings.firebase_project_id or str(credentials["project_id"])
        self._timeout = settings.firebase_timeout_seconds

        self._token: str | None = None
        self._token_expires_at = 0.0
        # Single-flight. Without it the first push after a restart performs one
        # token exchange per device, and they race to overwrite the cache.
        self._token_lock = asyncio.Lock()

    @property
    def project_id(self) -> str:
        return self._project_id

    async def send(
        self,
        *,
        tokens: list[str],
        title: str,
        body: str,
        data: dict[str, str] | None = None,
        channel: str | None = None,
        tag: str | None = None,
        sticky: bool = False,
        data_only: bool = False,
        ttl_seconds: int | None = None,
    ) -> PushResult:
        """Deliver to each token, and report which ones are dead.

        Never raises for a single device: one uninstalled phone must not stop
        the notification reaching the other two, so per-token failures are
        recorded and the batch continues. Only a failure to authenticate at
        all escapes, because that is a misconfiguration rather than a delivery
        problem and silently swallowing it would mean push quietly never works.
        """
        if not tokens:
            return PushResult(delivered=[], invalid_tokens=[])

        access_token = await self._access_token()
        url = f"https://fcm.googleapis.com/v1/projects/{self._project_id}/messages:send"
        headers = {
            "Authorization": f"Bearer {access_token}",
            "Content-Type": "application/json; charset=UTF-8",
        }

        async with httpx.AsyncClient(timeout=self._timeout) as client:
            outcomes = await asyncio.gather(
                *(
                    self._send_one(
                        client,
                        url=url,
                        headers=headers,
                        token=token,
                        title=title,
                        body=body,
                        data=data,
                        channel=channel,
                        tag=tag,
                        sticky=sticky,
                        data_only=data_only,
                        ttl_seconds=ttl_seconds,
                    )
                    for token in tokens
                )
            )

        delivered = [token for token, dead in outcomes if dead is False]
        invalid = [token for token, dead in outcomes if dead is True]
        log.info(
            "firebase.sent",
            requested=len(tokens),
            delivered=len(delivered),
            invalid=len(invalid),
        )
        return PushResult(delivered=delivered, invalid_tokens=invalid)

    async def _send_one(
        self,
        client: httpx.AsyncClient,
        *,
        url: str,
        headers: dict[str, str],
        token: str,
        title: str,
        body: str,
        data: dict[str, str] | None,
        channel: str | None,
        tag: str | None,
        sticky: bool,
        data_only: bool,
        ttl_seconds: int | None = None,
    ) -> tuple[str, bool | None]:
        """One device. Returns the token, and whether it is permanently dead.

        ``None`` means "failed, but try again next time" — a timeout, a 503, a
        rate limit. Only ``True`` prunes the row.
        """
        try:
            response = await client.post(
                url,
                headers=headers,
                json=self._envelope(
                    token, title, body, data, channel, tag, sticky, data_only, ttl_seconds
                ),
            )
        except httpx.HTTPError as exc:
            # Transport, not the token. The device stays registered.
            log.warning("firebase.unreachable", error=type(exc).__name__)
            return token, None

        if response.status_code == 200:
            return token, False

        code = self._error_code(response)
        if code in _DEAD_TOKEN_CODES:
            log.info("firebase.token_dead", code=code)
            return token, True

        if code in _OUR_BUG_CODES:
            # Our payload, not their phone. At error level because nothing
            # about this fixes itself and every send will fail the same way
            # until somebody changes the envelope — which is precisely what
            # went unnoticed while this was being read as a dead token.
            log.error(
                "firebase.payload_rejected",
                status=response.status_code,
                code=code,
                data_only=data_only,
            )
            return token, None

        # Logged without the body: FCM echoes the request back in some error
        # shapes, and the request contains a registration token.
        log.warning("firebase.rejected", status=response.status_code, code=code)
        return token, None

    def _envelope(
        self,
        token: str,
        title: str,
        body: str,
        data: dict[str, str] | None,
        channel: str | None,
        tag: str | None,
        sticky: bool,
        data_only: bool,
        ttl_seconds: int | None = None,
    ) -> dict[str, Any]:
        """The v1 message body.

        A ``notification`` message rather than data-only, on purpose. Data-only
        hands the drawing of it to the app, and an app that has been killed has
        no code running to draw anything — which is the exact case this module
        exists for. The platform renders it; the app reads ``data`` only if the
        person taps.

        ``data_only`` inverts that, for the one caller that wants the opposite
        trade. Firebase calls an app's own messaging service for a
        notification message **only while the app is in the foreground**;
        backgrounded or killed, the tray draws it and no app code runs. A
        data-only message is always handed to that service instead, at any app
        state, and draws nothing by itself.

        That is the only way to get native code running on a phone with no app
        alive, which is what reading an announcement aloud needs. It is not a
        general-purpose option: anything meant to be *seen* must stay a
        notification message, because the app may not be there to draw it.
        """
        if data_only:
            # No `notification` key at all — its mere presence is what makes
            # Firebase route this to the tray instead of to the app.
            android: dict[str, Any] = {
                # Without `high`, Doze defers a data message until the phone
                # next wakes its radio, which for something meant to be heard
                # now is a miss. It is also what briefly allowlists the app
                # to start a foreground service.
                #
                # Asking for it is not the same as getting it. Firebase
                # reduces an app's high-priority quota when its high-priority
                # messages do not result in a user-visible notification, and
                # a data-only message draws nothing by definition — so this
                # one is demoted over time by design, and no caller should
                # depend on it arriving.
                "priority": "high",
            }
            if ttl_seconds is not None:
                # Firebase wants a duration string. Seconds with an `s` is
                # the documented form.
                android["ttl"] = f"{ttl_seconds}s"
            # Wrapped in `message`, like every other call, and that wrapping
            # is the whole of this bug.
            #
            # This branch returned the message *unenveloped* —
            # `{"token": ..., "data": ..., "android": ...}` — and the v1 API
            # requires `{"message": {...}}`. So every speak push ever sent
            # was answered with `INVALID_ARGUMENT`: not one of them reached a
            # phone. Three days went into why the native speaker "never ran"
            # on Samsung, and the answer was that it was never asked.
            #
            # See `send` for the second half of the damage: that error code
            # was in the dead-token set, so each failure also deleted the
            # device row, and the *next* message had nowhere to go at all.
            return {"message": {"token": token, "data": data or {}, "android": android}}

        notification: dict[str, Any] = {"sound": "default"}
        # Android 8 and later take sound, vibration and whether a notification
        # may interrupt from the channel rather than from this payload. Naming
        # one the app created is what makes a reminder audible; an unknown name
        # falls back to a silent default, which looks exactly like a bug.
        if channel:
            notification["channel_id"] = channel
        # Two notifications sharing a tag replace each other instead of
        # stacking. That is what keeps a reminder to one entry when the phone
        # has also scheduled it locally, and a busy conversation to one line.
        if tag:
            notification["tag"] = tag
        if sticky:
            # Stays in the shade until it is acted on. For a reminder a swipe
            # is easy to do half-asleep and indistinguishable afterwards from
            # never having been reminded, so Done and Snooze become the only
            # ways out.
            notification["sticky"] = True

        message: dict[str, Any] = {
            "token": token,
            "notification": {"title": title, "body": body},
            "android": {
                # The difference between arriving now and arriving when the
                # phone next decides to wake its radio. Doze defers normal
                # priority for minutes, which for a reminder is a miss.
                "priority": "high",
                "notification": notification,
            },
            "apns": {
                "headers": {"apns-priority": "10"},
                "payload": {"aps": {"sound": "default", **({"thread-id": tag} if tag else {})}},
            },
        }
        if data:
            # FCM requires every data value to be a string and rejects the
            # whole message otherwise.
            message["data"] = {key: str(value) for key, value in data.items()}
        return {"message": message}

    @staticmethod
    def _error_code(response: httpx.Response) -> str:
        """FCM's own error name, out of the ``details`` array it hides it in."""
        try:
            payload = response.json()
        except ValueError:
            return "UNPARSEABLE"
        error = payload.get("error") if isinstance(payload, dict) else None
        if not isinstance(error, dict):
            return "UNKNOWN"
        for detail in error.get("details") or []:
            if isinstance(detail, dict) and detail.get("errorCode"):
                return str(detail["errorCode"])
        # Quota errors, and the older shapes, carry only the canonical status.
        return str(error.get("status") or "UNKNOWN")

    async def _access_token(self) -> str:
        """A bearer token for FCM, minted from the service account key.

        Cached until shortly before it expires, so a burst of sends after a
        restart performs one exchange rather than one each.
        """
        now = dt.datetime.now(dt.UTC).timestamp()
        if self._token and now < self._token_expires_at:
            return self._token

        async with self._token_lock:
            # Another caller may have refreshed it while this one waited.
            now = dt.datetime.now(dt.UTC).timestamp()
            if self._token and now < self._token_expires_at:
                return self._token

            assertion = self._assertion(int(now))
            try:
                async with httpx.AsyncClient(timeout=self._timeout) as client:
                    response = await client.post(
                        _TOKEN_URL,
                        data={"grant_type": _JWT_GRANT, "assertion": assertion},
                    )
            except httpx.HTTPError as exc:
                raise ProviderError("Could not reach Google to authenticate push.") from exc

            if response.status_code != 200:
                # The body names the cause — clock skew, a disabled account, a
                # revoked key — and carries no secret of ours.
                log.warning(
                    "firebase.auth_rejected",
                    status=response.status_code,
                    detail=response.text[:200],
                )
                raise ProviderError("Firebase rejected the service account credentials.")

            try:
                payload = response.json()
            except ValueError as exc:
                raise ProviderError("Google returned something unreadable for a token.") from exc

            token = payload.get("access_token") if isinstance(payload, dict) else None
            if not token:
                raise ProviderError("Firebase returned no access token.")

            expires_in = int(payload.get("expires_in") or _TOKEN_TTL_SECONDS)
            self._token = str(token)
            self._token_expires_at = now + max(expires_in - _RENEW_MARGIN_SECONDS, 30)
            return self._token

    def _assertion(self, issued_at: int) -> str:
        """The signed claim that we are this service account.

        RS256 with the account's private key — the one thing here that needs
        ``cryptography``, which is why the dependency is ``pyjwt[crypto]``.
        """
        try:
            return jwt.encode(
                {
                    "iss": self._client_email,
                    "scope": _SCOPE,
                    "aud": _TOKEN_URL,
                    "iat": issued_at,
                    "exp": issued_at + _TOKEN_TTL_SECONDS,
                },
                self._private_key,
                algorithm="RS256",
            )
        except Exception as exc:
            # Almost always a private key whose newlines were lost in transit.
            raise ProviderError(
                "The Firebase private key could not be used to sign. Check that the "
                "newlines inside private_key survived — base64 the whole key file if "
                "the host mangles them."
            ) from exc
