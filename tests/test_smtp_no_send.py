"""Prove the SMTP adapter uses only the approved non-sending command subset."""

import pytest
from aiosmtplib import SMTPRecipientRefused

from ecusa_lead_engine.models.persistence import (
    DnsMailStatus,
    EmailClassification,
    SmtpStatus,
)
from ecusa_lead_engine.verification.dns import DnsMailResult
from ecusa_lead_engine.verification.smtp import SmtpProbeResult, SmtpRecipientVerifier
from ecusa_lead_engine.verification.verifier import EmailVerificationPolicy


class FakeSmtpClient:
    def __init__(
        self,
        *,
        rcpt_error: SMTPRecipientRefused | None = None,
        connect_error: Exception | None = None,
        **kwargs: object,
    ) -> None:
        self.commands: list[str] = []
        self.rcpt_error = rcpt_error
        self.connect_error = connect_error

    async def connect(self, **kwargs: object) -> None:
        self.commands.append("connect")
        if self.connect_error is not None:
            raise self.connect_error

    async def ehlo(self, **kwargs: object) -> None:
        self.commands.append("ehlo")

    def supports_extension(self, extension: str) -> bool:
        return extension == "starttls"

    async def starttls(self, **kwargs: object) -> None:
        self.commands.append("starttls")

    async def mail(self, sender: str, **kwargs: object) -> None:
        self.commands.append("mail")

    async def rcpt(self, recipient: str, **kwargs: object) -> tuple[int, bytes]:
        self.commands.append("rcpt")
        if self.rcpt_error is not None:
            raise self.rcpt_error
        return 250, b"accepted"

    async def rset(self, **kwargs: object) -> None:
        self.commands.append("rset")

    async def quit(self, **kwargs: object) -> None:
        self.commands.append("quit")

    def close(self) -> None:
        self.commands.append("close")


@pytest.mark.asyncio
async def test_probe_never_issues_data_vrfy_or_expn() -> None:
    clients: list[FakeSmtpClient] = []

    def factory(**kwargs: object) -> FakeSmtpClient:
        client = FakeSmtpClient(**kwargs)
        clients.append(client)
        return client

    verifier = SmtpRecipientVerifier(
        sender="probe@owned.example",
        helo_hostname="verify.owned.example",
        connection_timeout=1,
        command_timeout=1,
        concurrency=1,
        smtp_factory=factory,
    )
    result = await verifier.probe("target@example.com", "example.com", ("mx.example.com",))
    assert result.status is SmtpStatus.ACCEPTED
    assert clients[0].commands == [
        "connect",
        "ehlo",
        "starttls",
        "ehlo",
        "mail",
        "rcpt",
        "rset",
        "quit",
    ]


def verifier_with_client(client: FakeSmtpClient) -> SmtpRecipientVerifier:
    return SmtpRecipientVerifier(
        sender="probe@owned.example",
        helo_hostname="verify.owned.example",
        connection_timeout=1,
        command_timeout=1,
        concurrency=1,
        smtp_factory=lambda **kwargs: client,
    )


@pytest.mark.asyncio
async def test_recipient_refused_preserves_invalid_mailbox_response() -> None:
    target = "target@example.com"
    client = FakeSmtpClient(rcpt_error=SMTPRecipientRefused(550, "User unknown", target))
    result = await verifier_with_client(client).probe(
        target,
        "example.com",
        ("mx.example.com",),
    )
    assert result == SmtpProbeResult(
        status=SmtpStatus.RECIPIENT_REJECTED,
        code=550,
        message="User unknown",
        host="mx.example.com",
        attempts=1,
    )
    assert client.commands == [
        "connect",
        "ehlo",
        "starttls",
        "ehlo",
        "mail",
        "rcpt",
        "rset",
        "quit",
    ]


class FakeDns:
    async def resolve(self, domain: str) -> DnsMailResult:
        return DnsMailResult(DnsMailStatus.MX, ("mx.example.com",), attempts=1)


@pytest.mark.asyncio
async def test_recipient_refused_policy_response_is_uncertain() -> None:
    target = "target@example.com"
    message = "Mail rejected for policy reasons. Dynamic IP."
    client = FakeSmtpClient(rcpt_error=SMTPRecipientRefused(550, message, target))
    smtp_result = await verifier_with_client(client).probe(
        target,
        "example.com",
        ("mx.example.com",),
    )
    assert smtp_result.status is SmtpStatus.POLICY_REJECTED
    assert smtp_result.code == 550
    assert smtp_result.message == message

    client = FakeSmtpClient(rcpt_error=SMTPRecipientRefused(550, message, target))
    evidence = await EmailVerificationPolicy(
        FakeDns(),
        verifier_with_client(client),
    ).verify(target)
    assert evidence.classification is EmailClassification.UNCERTAIN
    assert evidence.smtp_status is SmtpStatus.POLICY_REJECTED
    assert evidence.smtp_code == 550


@pytest.mark.asyncio
async def test_recipient_refused_temporary_response_is_uncertain() -> None:
    target = "target@example.com"
    client = FakeSmtpClient(
        rcpt_error=SMTPRecipientRefused(450, "Mailbox temporarily unavailable", target)
    )
    evidence = await EmailVerificationPolicy(
        FakeDns(),
        verifier_with_client(client),
    ).verify(target)
    assert evidence.classification is EmailClassification.UNCERTAIN
    assert evidence.smtp_status is SmtpStatus.TEMPORARY
    assert evidence.smtp_code == 450


@pytest.mark.asyncio
async def test_connect_timeout_remains_unavailable() -> None:
    client = FakeSmtpClient(connect_error=TimeoutError())
    result = await verifier_with_client(client).probe(
        "target@example.com",
        "example.com",
        ("mx.example.com",),
    )
    assert result.status is SmtpStatus.UNAVAILABLE
    assert result.code is None
    assert result.message is None
    assert result.host == "mx.example.com"
    assert result.attempts == 1
