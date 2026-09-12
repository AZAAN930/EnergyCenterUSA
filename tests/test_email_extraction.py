"""Exact legacy n8n extraction, filtering, links, and scoring tests."""

import pytest

from ecusa_lead_engine.crawling.extraction import (
    CrawlUrlCandidate,
    extract_homepage,
    extract_selected_page_email,
    extract_selected_page_emails,
    link_priority,
    score_crawl_pages,
)


def test_homepage_raw_html_filters_placeholders_and_prefers_site_domain() -> None:
    body = b"""
    <html><body>
      owner@gmail.com user@domain.com noreply@acmebusiness.com
      telemetry@sub.sentry.io sales@support.acmebusiness.com
    </body></html>
    """
    emails, _, _ = extract_homepage(
        body,
        "https://acmebusiness.com/",
        "https://acmebusiness.com/",
    )
    assert [item.normalized_email for item in emails] == [
        "sales@support.acmebusiness.com",
        "owner@gmail.com",
    ]


def test_homepage_internal_links_are_cleaned_and_keep_anchor_text() -> None:
    body = b"""
    <html><body>
      <a href="/contact/?utm_source=x#form">Contact us</a>
      <a href="mailto:info@acmebusiness.com">Mail</a>
      <a href="/brochure.pdf">PDF</a>
      <a href="https://external.example/about">External</a>
    </body></html>
    """
    _, links, _ = extract_homepage(
        body,
        "https://acmebusiness.com/",
        "https://acmebusiness.com/",
    )
    assert links == [
        CrawlUrlCandidate(
            url="https://acmebusiness.com/contact",
            anchor_text="Contact us",
            source="homepage",
        )
    ]


def test_selected_page_merges_mailto_and_visible_emails() -> None:
    body = b"""
    <html><body>
      body@acmebusiness.com
      <a href="mailto:first@gmail.com;sales@acmebusiness.com?subject=hello">Mail</a>
    </body></html>
    """
    results = extract_selected_page_emails(
        body,
        "https://acmebusiness.com/contact",
        "https://acmebusiness.com",
        100,
    )
    assert [item.normalized_email for item in results] == [
        "sales@acmebusiness.com",
        "body@acmebusiness.com",
        "first@gmail.com",
    ]
    assert results[0].source_type == "mailto"


def test_selected_body_ignores_script_source_garbage() -> None:
    body = b"""
    <html><body>visible@acmebusiness.com
    <script>script@acmebusiness.com</script></body></html>
    """
    result = extract_selected_page_email(
        body,
        "https://acmebusiness.com/about",
        "https://acmebusiness.com",
        100,
    )
    assert result is not None
    assert result.normalized_email == "visible@acmebusiness.com"


def test_selected_page_finds_raw_html_metadata_email() -> None:
    body = b'<html><head><meta content="metadata@acmebusiness.com"></head><body></body></html>'

    results = extract_selected_page_emails(
        body,
        "https://acmebusiness.com/about",
        "https://acmebusiness.com",
        100,
    )

    assert [item.normalized_email for item in results] == ["metadata@acmebusiness.com"]
    assert results[0].source_type == "raw_html"


def test_selected_page_deduplicates_across_all_sources() -> None:
    body = b"""
    <html><head><meta content="sales@acmebusiness.com"></head><body>
      sales@acmebusiness.com
      <a href="mailto:sales@acmebusiness.com">sales@acmebusiness.com</a>
    </body></html>
    """

    results = extract_selected_page_emails(
        body,
        "https://acmebusiness.com/contact",
        "https://acmebusiness.com",
        100,
    )

    assert [item.normalized_email for item in results] == ["sales@acmebusiness.com"]


def test_selected_page_rejects_junk_emails_from_all_sources() -> None:
    body = b"""
    <html><head><meta content="telemetry@sentry.io"></head><body>
      user@domain.com noreply@acmebusiness.com image@asset.png
      <a href="mailto:test@example.com">Email</a>
    </body></html>
    """

    assert (
        extract_selected_page_emails(
            body,
            "https://acmebusiness.com/contact",
            "https://acmebusiness.com",
            100,
        )
        == []
    )


@pytest.mark.parametrize(
    "email",
    [
        "you@yourcompany.com",
        "my.email@niche.com",
        "u003econtact@acmebusiness.com",
        "sample@acmebusiness.com",
    ],
)
def test_placeholder_and_html_escape_artifact_emails_are_rejected(email: str) -> None:
    body = f"<html><body>{email}</body></html>".encode()

    emails, _, _ = extract_homepage(
        body,
        "https://acmebusiness.com/",
        "https://acmebusiness.com/",
    )

    assert emails == []


def test_real_business_email_remains_accepted() -> None:
    body = b"<html><body>contact@acmebusiness.com</body></html>"

    emails, _, _ = extract_homepage(
        body,
        "https://acmebusiness.com/",
        "https://acmebusiness.com/",
    )

    assert [item.normalized_email for item in emails] == ["contact@acmebusiness.com"]


@pytest.mark.parametrize(
    ("encoded", "expected"),
    [
        ("info [at] acmebusiness [dot] com", "info@acmebusiness.com"),
        ("sales(at)acmebusiness.com", "sales@acmebusiness.com"),
        (r"support\@acmebusiness.com", "support@acmebusiness.com"),
    ],
)
def test_selected_page_finds_conservative_encoded_emails(
    encoded: str,
    expected: str,
) -> None:
    body = f"<html><body>{encoded}</body></html>".encode()

    emails = extract_selected_page_emails(
        body,
        "https://acmebusiness.com/contact",
        "https://acmebusiness.com",
        100,
    )

    assert [item.normalized_email for item in emails] == [expected]


def test_selected_page_finds_html_encoded_email_in_metadata() -> None:
    body = b'<html><head><meta content="info&#64;acmebusiness.com"></head></html>'

    emails = extract_selected_page_emails(
        body,
        "https://acmebusiness.com/about",
        "https://acmebusiness.com",
        100,
    )

    assert [item.normalized_email for item in emails] == ["info@acmebusiness.com"]


def test_encoded_junk_email_still_passes_through_junk_cleaner() -> None:
    body = b"<html><body>you [at] yourcompany [dot] com</body></html>"

    assert (
        extract_selected_page_emails(
            body,
            "https://acmebusiness.com/contact",
            "https://acmebusiness.com",
            100,
        )
        == []
    )


def test_exact_additive_weights_depth_and_blocked_paths() -> None:
    assert link_priority("https://business.com/contact") == 125
    assert link_priority("https://business.com/services") == 75
    assert link_priority("https://business.com/product") == 35
    assert link_priority("https://business.com/plain") == 25
    assert link_priority("https://business.com/one/two") == 18
    assert link_priority("https://business.com/a/b/c/d") == 0
    assert link_priority("https://business.com/privacy-policy") == -1
    assert link_priority("https://business.com/knowledge-center/how-to-save") == -1
    assert link_priority("https://business.com/blog/latest-news") == -1


def test_homepage_bonus_duplicate_winner_stable_sort_and_max_25() -> None:
    values = [
        CrawlUrlCandidate("https://business.com/contact", source="sitemap"),
        CrawlUrlCandidate(
            "https://business.com/contact",
            anchor_text="Contact",
            source="homepage",
        ),
        *[CrawlUrlCandidate(f"https://business.com/plain-{index}") for index in range(30)],
    ]
    ranked = score_crawl_pages(values)
    assert len(ranked) == 25
    assert ranked[0].source == "homepage"


def test_fast_path_orders_contact_about_people_then_location() -> None:
    values = [
        CrawlUrlCandidate("https://business.com/locations"),
        CrawlUrlCandidate("https://business.com/staff"),
        CrawlUrlCandidate("https://business.com/about-us"),
        CrawlUrlCandidate("https://business.com/contact-us"),
    ]

    ranked = score_crawl_pages(values, max_pages=4, max_tier=3)

    assert [item.url.rsplit("/", 1)[-1] for item in ranked] == [
        "contact-us",
        "about-us",
        "staff",
        "locations",
    ]
