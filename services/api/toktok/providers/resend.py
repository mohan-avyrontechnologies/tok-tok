"""Email over HTTPS, because the host will not let us open port 587.

Same one message to one person as `providers/smtp.py` sends — a link for
somebody who cannot sign in — carried over Resend's REST API instead of a
relay.

## Why this exists when SMTP already did

Render's free instances block outbound SMTP. Ports 25, 465 and 587 are closed
and there is no setting that opens them; it is deliberate, and it is how
nearly every free host treats mail. The symptom on this stack was not an
error anybody would have recognised either: the adapter's connect would hang
until `smtp_timeout_seconds` and raise, and
`POST /v1/auth/password/forgot` answers 202 whether or not it managed to send
— deliberately, so it cannot be used to enumerate accounts. So a locked-out
person was told a link was on its way, every time, for ever.

Port 443 is open everywhere. That is the whole argument: this is not a better
protocol than SMTP, it is the one the network permits.

The SMTP adapter is kept rather than replaced. It is the right thing on a
host that allows it, it is what the local Mailpit container speaks, and
`TOKTOK_MAIL_DRIVER` picks between them — so moving off Render is a
configuration change rather than a rewrite.

## What it refuses to do

**It does not retry.** Resend has already accepted or rejected the message,
and a second identical POST risks a second email. The caller that needs the
attempt to have happened is told it failed.

**It does not log the body.** The body is a reset link, which *is* a
credential for the length of its life. Only the recipient, the subject and
Resend's own message id are recorded — enough to answer "did we try to mail
this person, and what did Resend call it".
"""

from __future__ import annotations

import httpx

from toktok.config import Settings
from toktok.core.errors import ProviderError
from toktok.logging import get_logger

log = get_logger(__name__)


class ResendMailProvider:
    """Hands one message to Resend and waits to hear that it was accepted."""

    name = "resend"

    def __init__(self, settings: Settings) -> None:
        if not settings.resend_api_key:
            # At construction, like every other adapter here: a deployment
            # that selects this driver without a key should fail where the
            # setting can be named, rather than the first time somebody
            # forgets their password and silently receives nothing.
            raise ProviderError(
                "TOKTOK_RESEND_API_KEY is not set, but TOKTOK_MAIL_DRIVER is 'resend'."
            )
        if not settings.mail_from:
            raise ProviderError(
                "TOKTOK_MAIL_FROM is not set, and Resend will refuse a message with no sender."
            )

        self._key = settings.resend_api_key
        self._base_url = settings.resend_base_url.rstrip("/")
        self._timeout = settings.resend_timeout_seconds
        self._from = settings.mail_from
        self._from_name = settings.mail_from_name

    async def send(self, *, to: str, subject: str, text: str, html: str | None = None) -> None:
        payload: dict[str, object] = {
            # Resend takes the display name in the same header form a mail
            # client would write it.
            "from": f"{self._from_name} <{self._from}>" if self._from_name else self._from,
            # A list even for one recipient, which is what the API wants.
            "to": [to],
            "subject": subject,
            "text": text,
        }
        if html:
            payload["html"] = html

        try:
            async with httpx.AsyncClient(timeout=self._timeout) as client:
                response = await client.post(
                    f"{self._base_url}/emails",
                    headers={"Authorization": f"Bearer {self._key}"},
                    json=payload,
                )
        except httpx.HTTPError as exc:
            log.warning("resend.unreachable", error=type(exc).__name__)
            raise ProviderError("That email could not be sent.") from exc

        if response.status_code not in (200, 201, 202):
            # Resend's own words are worth keeping, because the two failures
            # that actually happen both explain themselves and neither is
            # guessable from a status code. A 403 in testing mode says which
            # single address the account may send to; a 403 on a domain says
            # the sender's domain is not verified.
            detail = _detail(response)
            log.warning("resend.rejected", status=response.status_code, detail=detail)
            raise ProviderError(_message_for(response.status_code, detail))

        # The id is Resend's handle on the message, and the one thing that
        # makes a delivery question answerable afterwards: it is what their
        # dashboard and their API are both keyed on.
        message_id = _message_id(response)
        log.info("resend.sent", to=to, subject=subject, message_id=message_id)


def _detail(response: httpx.Response) -> str:
    """Resend's explanation, if it sent one that can be read."""
    try:
        body = response.json()
    except Exception:
        return response.text[:300]
    if isinstance(body, dict):
        for key in ("message", "error", "name"):
            value = body.get(key)
            if isinstance(value, str) and value:
                return value[:300]
    return str(body)[:300]


def _message_id(response: httpx.Response) -> str | None:
    try:
        body = response.json()
    except Exception:
        return None
    if isinstance(body, dict):
        identifier = body.get("id")
        if isinstance(identifier, str):
            return identifier
    return None


def _message_for(status: int, detail: str) -> str:
    """What to tell the caller, which is never the whole truth from Resend.

    The caller here is `CredentialService.request_reset`, which does not show
    this to the person asking — a reset answers 202 either way, so that it
    cannot be used to find out whether an account exists. These strings exist
    for the log and for whoever is reading it.
    """
    if status in (401, 403):
        # Both the "wrong key" and the "testing mode, one address only" cases
        # land here, and `detail` is what distinguishes them. Carried through
        # verbatim because the second one names the permitted address, which
        # is the single most useful sentence in a fresh Resend account.
        return f"Resend refused the message: {detail}"
    if status == 422:
        return f"Resend rejected the message as invalid: {detail}"
    if status == 429:
        return "Resend is rate limiting us. Try again shortly."
    if status >= 500:
        return "Resend is having trouble. Try again shortly."
    return "That email could not be sent."
