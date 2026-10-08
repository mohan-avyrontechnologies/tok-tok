"""Email over SMTP, which is the only email this product sends.

One message, to one person, because they cannot sign in. That is the whole
requirement, and it is why this is SMTP rather than a transactional email API:
a relay is something every host already has or can point at, it needs no new
vendor account and no new key, and the `aiosmtplib` dependency a nicer async
client would cost buys nothing at one message per forgotten password.

## Why `asyncio.to_thread` rather than an async client

`smtplib` is synchronous and the rest of this backend is not. Calling it
directly would block the event loop for the length of a TCP connection, a TLS
handshake and a server round trip — tens of milliseconds locally, and as long
as the relay feels like taking in production, during which this process serves
nobody.

So the whole exchange goes to a worker thread. The cost is one thread for the
duration of one send, which is the cheapest correct option available without
adding a dependency, and it is bounded by the same timeout the connection is.

## What it refuses to do

**It does not retry.** A relay that rejected the message will reject it again,
and a caller that needs the attempt to have happened is told it failed. The
one place this is called from deliberately does not surface that to the user —
see `CredentialService.request_reset` — but it is logged, and a reset nobody
received is a support conversation rather than a silent hole.

**It does not log the body.** The body is a reset link, which is a credential
for the length of its life. Only the recipient and the subject are recorded,
which is enough to answer "did we try to mail this person".
"""

from __future__ import annotations

import asyncio
import smtplib
import ssl
from email.message import EmailMessage

from toktok.config import Settings
from toktok.core.errors import ProviderError
from toktok.logging import get_logger

log = get_logger(__name__)


class SmtpMailProvider:
    """Hands one message to a relay and waits to hear that it was accepted."""

    name = "smtp"

    def __init__(self, settings: Settings) -> None:
        if not settings.smtp_host:
            # At construction, like every other adapter here: a deployment that
            # selects this driver without a host should fail where the setting
            # can be named, rather than the first time somebody forgets their
            # password and silently receives nothing.
            raise ProviderError("TOKTOK_SMTP_HOST is not set, but TOKTOK_MAIL_DRIVER is 'smtp'.")
        if not settings.mail_from:
            raise ProviderError(
                "TOKTOK_MAIL_FROM is not set, and a relay will refuse a message with no sender."
            )

        self._host = settings.smtp_host
        self._port = settings.smtp_port
        self._username = settings.smtp_username
        self._password = settings.smtp_password
        self._use_tls = settings.smtp_use_tls
        self._timeout = settings.smtp_timeout_seconds
        self._from = settings.mail_from
        self._from_name = settings.mail_from_name

    async def send(self, *, to: str, subject: str, text: str, html: str | None = None) -> None:
        message = EmailMessage()
        message["From"] = f"{self._from_name} <{self._from}>" if self._from_name else self._from
        message["To"] = to
        message["Subject"] = subject
        message.set_content(text)
        if html:
            # `add_alternative` after `set_content` is what makes this
            # multipart/alternative with the text part first, which is the
            # order a client that prefers plain text needs it in.
            message.add_alternative(html, subtype="html")

        try:
            await asyncio.to_thread(self._deliver, message, to)
        except ProviderError:
            raise
        except Exception as exc:
            # Logged with the class and never the body. `smtplib` raises a
            # dozen different exceptions and the distinction between them is
            # not actionable here: either the relay took it or it did not.
            log.warning("smtp.failed", error=type(exc).__name__, host=self._host)
            raise ProviderError("That email could not be sent.") from exc

        log.info("smtp.sent", to=to, subject=subject, host=self._host)

    def _deliver(self, message: EmailMessage, to: str) -> None:
        """The synchronous half, run off the event loop.

        STARTTLS rather than implicit TLS, because that is what port 587 and
        every managed relay expect. The local Mailpit on 1025 offers neither,
        which is why `smtp_use_tls` exists as a setting rather than being
        assumed: a development inbox refusing STARTTLS should not be a reason
        development cannot send.
        """
        with smtplib.SMTP(self._host, self._port, timeout=self._timeout) as client:
            client.ehlo()
            if self._use_tls:
                client.starttls(context=ssl.create_default_context())
                # A second EHLO after STARTTLS: the server's advertised
                # capabilities change once the connection is encrypted, and
                # AUTH is usually one of the ones that only appears then.
                client.ehlo()
            if self._username and self._password:
                client.login(self._username, self._password)
            client.send_message(message, from_addr=self._from, to_addrs=[to])
