"""Phase 9 policy tests use fakes and never perform DNS or SMTP traffic."""

import json
from dataclasses import dataclass, field
from pathlib import Path

import pytest

from ecusa_lead_engine.models.persistence import (
    CatchAllStatus,
    DnsMailStatus,
    EmailClassification,
    SmtpStatus,
)
from ecusa_lead_engine.verification.dns import DnsMailResult
from ecusa_lead_engine.verification.smtp import SmtpProbeResult, classify_response
from ecusa_lead_engine.verification.syntax import EmailSyntaxVerifier
from ecusa_lead_engine.verification.verifier import EmailVerificationPolicy


@dataclass
class FakeDns:
    result: DnsMailResult
    calls: list[str] = field(default_factory=list)

    async def resolve(self, domain: str) -> DnsMailResult:
        self.calls.append(domain)
        return self.result


@dataclass
class FakeSmtp:
    results: list[SmtpProbeResult]
    calls: list[str] = field(default_factory=list)

    async def probe(self, email: str, domain: str, hosts: tuple[str, ...]) -> SmtpProbeResult:
        self.calls.append(email)
        return self.results.pop(0)


def routing(status: DnsMailStatus = DnsMailStatus.MX) -> DnsMailResult:
    return DnsMailResult(status, ("mx.example.net",), attempts=1)


def test_syntax_uses_case_insensitive_email_identity() -> None:
    result = EmailSyntaxVerifier().validate("Sales@EXAMPLE.com")
    assert result.valid
    assert result.normalized_email == "sales@example.com"


def test_syntax_keeps_lowercase_local_and_normalizes_mixed_case_domain() -> None:
    result = EmailSyntaxVerifier().validate("info@Example.COM")
    assert result.valid
    assert result.normalized_email == "info@example.com"


def test_idn_domain_uses_ascii_dns_form() -> None:
    result = EmailSyntaxVerifier().validate("info@bücher.de")
    assert result.domain == "xn--bcher-kva.de"


def test_shared_dotnet_normalization_contract_fixture() -> None:
    fixtures = json.loads(
        Path("tests/fixtures/email_normalization_contract.json").read_text(encoding="utf-8")
    )

    actual = [EmailSyntaxVerifier().validate(item["input"]).normalized_email for item in fixtures]
    assert actual == [item["normalizedEmail"] for item in fixtures]


@pytest.mark.asyncio
async def test_invalid_syntax_rejects_without_dns() -> None:
    dns = FakeDns(routing())
    result = await EmailVerificationPolicy(dns, None).verify("not-an-email")
    assert result.classification is EmailClassification.REJECTED
    assert result.reason_codes == ["invalid_syntax"]
    assert dns.calls == []


@pytest.mark.asyncio
async def test_disposable_domain_is_always_rejected_before_dns() -> None:
    dns = FakeDns(routing())
    result = await EmailVerificationPolicy(dns, None).verify("a@mailinator.com")
    assert result.classification is EmailClassification.REJECTED
    assert dns.calls == []


@pytest.mark.parametrize(
    "status",
    [DnsMailStatus.NULL_MX, DnsMailStatus.NXDOMAIN],
)
@pytest.mark.asyncio
async def test_permanent_routing_failure_rejects(status: DnsMailStatus) -> None:
    result = await EmailVerificationPolicy(FakeDns(routing(status)), None).verify("a@example.com")
    assert result.classification is EmailClassification.REJECTED


@pytest.mark.asyncio
async def test_no_mx_without_smtp_is_rejected() -> None:
    result = await EmailVerificationPolicy(FakeDns(routing(DnsMailStatus.NO_ROUTE)), None).verify(
        "sales@acmeplumbing.com"
    )

    assert result.classification is EmailClassification.REJECTED
    assert result.dns_status is DnsMailStatus.NO_ROUTE
    assert not result.smtp_attempted


@pytest.mark.asyncio
async def test_valid_mx_without_smtp_is_verified() -> None:
    result = await EmailVerificationPolicy(FakeDns(routing()), None).verify(
        "sales@acmeplumbing.com"
    )
    assert result.classification is EmailClassification.VERIFIED
    assert result.dns_status is DnsMailStatus.MX
    assert not result.smtp_attempted
    assert result.smtp_status is SmtpStatus.NOT_ATTEMPTED
    assert result.catch_all_status is CatchAllStatus.NOT_CHECKED
    assert result.reason_codes == ["mx_verified_smtp_disabled"]


@pytest.mark.asyncio
async def test_implicit_address_route_without_smtp_is_uncertain() -> None:
    result = await EmailVerificationPolicy(
        FakeDns(routing(DnsMailStatus.IMPLICIT_ADDRESS_FALLBACK)), None
    ).verify("sales@acmeplumbing.com")
    assert result.classification is EmailClassification.UNCERTAIN
    assert result.reason_codes == ["smtp_unavailable"]


@pytest.mark.asyncio
async def test_recipient_acceptance_without_catch_all_proof_is_uncertain() -> None:
    smtp = FakeSmtp(
        [
            SmtpProbeResult(SmtpStatus.ACCEPTED, 250),
            SmtpProbeResult(SmtpStatus.ACCEPTED, 250),
        ]
    )

    result = await EmailVerificationPolicy(FakeDns(routing()), smtp).verify(
        "sales@acmeplumbing.com"
    )

    assert result.classification is EmailClassification.UNCERTAIN
    assert len(smtp.calls) == 2


@pytest.mark.asyncio
async def test_strict_mode_builds_and_calls_catch_all_probe() -> None:
    smtp = FakeSmtp(
        [
            SmtpProbeResult(SmtpStatus.ACCEPTED, 250),
            SmtpProbeResult(SmtpStatus.RECIPIENT_REJECTED, 550),
        ]
    )
    token_calls: list[int] = []

    def token(size: int) -> str:
        token_calls.append(size)
        return "must-not-be-used"

    result = await EmailVerificationPolicy(
        FakeDns(routing()),
        smtp,
        token_factory=token,
    ).verify("sales@acmeplumbing.com")

    assert result.classification is EmailClassification.VERIFIED
    assert smtp.calls == [
        "sales@acmeplumbing.com",
        "ecusa-probe-must-not-be-used@acmeplumbing.com",
    ]
    assert token_calls == [16]
    assert result.catch_all_status is CatchAllStatus.NOT_CATCH_ALL


@pytest.mark.asyncio
async def test_dns_transient_failure_is_uncertain_without_smtp() -> None:
    smtp = FakeSmtp([SmtpProbeResult(SmtpStatus.ACCEPTED, 250)])

    result = await EmailVerificationPolicy(
        FakeDns(routing(DnsMailStatus.TEMPORARY_FAILURE)),
        smtp,
    ).verify("sales@acmeplumbing.com")

    assert result.classification is EmailClassification.UNCERTAIN
    assert result.reason_codes == ["temporary_dns_failure"]
    assert smtp.calls == []


@pytest.mark.asyncio
async def test_recipient_rejection_is_rejected() -> None:
    smtp = FakeSmtp([SmtpProbeResult(SmtpStatus.RECIPIENT_REJECTED, 550)])
    result = await EmailVerificationPolicy(FakeDns(routing()), smtp).verify("a@example.com")
    assert result.classification is EmailClassification.REJECTED


@pytest.mark.asyncio
async def test_real_accepted_and_synthetic_rejected_is_verified() -> None:
    smtp = FakeSmtp(
        [
            SmtpProbeResult(SmtpStatus.ACCEPTED, 250),
            SmtpProbeResult(SmtpStatus.RECIPIENT_REJECTED, 550),
        ]
    )
    result = await EmailVerificationPolicy(
        FakeDns(routing()), smtp, token_factory=lambda _: "abcdef"
    ).verify("a@example.com")
    assert result.classification is EmailClassification.VERIFIED
    assert result.catch_all_status is CatchAllStatus.NOT_CATCH_ALL
    assert smtp.calls == ["a@example.com", "ecusa-probe-abcdef@example.com"]


@pytest.mark.asyncio
async def test_catch_all_and_inconclusive_are_uncertain() -> None:
    for synthetic_status in (SmtpStatus.ACCEPTED, SmtpStatus.TEMPORARY):
        smtp = FakeSmtp(
            [SmtpProbeResult(SmtpStatus.ACCEPTED, 250), SmtpProbeResult(synthetic_status)]
        )
        result = await EmailVerificationPolicy(FakeDns(routing()), smtp).verify("a@example.com")
        assert result.classification is EmailClassification.UNCERTAIN


@pytest.mark.asyncio
async def test_catch_all_result_is_cached_per_domain() -> None:
    smtp = FakeSmtp(
        [
            SmtpProbeResult(SmtpStatus.ACCEPTED, 250),
            SmtpProbeResult(SmtpStatus.RECIPIENT_REJECTED, 550),
            SmtpProbeResult(SmtpStatus.ACCEPTED, 250),
        ]
    )
    policy = EmailVerificationPolicy(FakeDns(routing()), smtp)
    assert (await policy.verify("a@example.com")).classification is EmailClassification.VERIFIED
    assert (await policy.verify("b@example.com")).classification is EmailClassification.VERIFIED
    assert len(smtp.calls) == 3


@pytest.mark.asyncio
async def test_inconclusive_catch_all_result_is_not_cached() -> None:
    smtp = FakeSmtp(
        [
            SmtpProbeResult(SmtpStatus.ACCEPTED, 250),
            SmtpProbeResult(SmtpStatus.TEMPORARY),
            SmtpProbeResult(SmtpStatus.ACCEPTED, 250),
            SmtpProbeResult(SmtpStatus.RECIPIENT_REJECTED, 550),
        ]
    )
    policy = EmailVerificationPolicy(FakeDns(routing()), smtp)

    assert (await policy.verify("a@example.com")).classification is EmailClassification.UNCERTAIN
    assert (await policy.verify("b@example.com")).classification is EmailClassification.VERIFIED
    assert len(smtp.calls) == 4


@pytest.mark.parametrize(
    ("code", "message", "expected"),
    [
        (250, "ok", SmtpStatus.ACCEPTED),
        (251, "forward", SmtpStatus.ACCEPTED),
        (421, "unavailable", SmtpStatus.TEMPORARY),
        (450, "greylisted", SmtpStatus.TEMPORARY),
        (550, "5.1.1 user unknown", SmtpStatus.RECIPIENT_REJECTED),
        (550, "blocked by policy", SmtpStatus.POLICY_REJECTED),
    ],
)
def test_smtp_response_policy(code: int, message: str, expected: SmtpStatus) -> None:
    assert classify_response(code, message) is expected
