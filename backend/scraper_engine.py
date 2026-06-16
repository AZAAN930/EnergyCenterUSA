from datetime import datetime
from concurrent.futures import ThreadPoolExecutor, as_completed

from config.settings import MAX_PAGES
from core.serper_client import fetch_places, search_business_email, search_email_via_site_search
from core.email_extractor import extract_email_from_website, score_email_confidence
from core.validator import validate_lead
from core.deduplicator import build_existing_keys, build_existing_email_keys, is_duplicate, is_email_duplicate, register_lead
from storage.db_store import get_existing_leads_for_dedup, append_leads, append_rejected_leads
from utils.logger import log_run


def _build_lead(place: dict, business_type: str, zip_code: str) -> dict:
    return {
        "business_name": (place.get("title") or "").strip(),
        "phone": (place.get("phoneNumber") or "").strip(),
        "email": "",
        "website": (place.get("website") or "").strip(),
        "address": (place.get("address") or "").strip(),
        "rating": str(place.get("rating", "")),
        "reviews": str(place.get("reviewsCount", place.get("reviews", ""))),
        "business_type": business_type,
        "zip_code": zip_code,
        "source_url": (place.get("website") or place.get("cid") or "").strip(),
        "scraped_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
    }


def _make_status(page, valid, rejected, existing, msg, done=False, **extra) -> dict:
    return {
        "page": page,
        "valid_count": valid,
        "rejected_count": rejected,
        "existing_count": existing,
        "status_msg": msg,
        "done": done,
        **extra,
    }


def _domain_from_website(website: str) -> str:
    return (
        (website or "")
        .replace("https://", "")
        .replace("http://", "")
        .replace("www.", "")
        .split("/")[0]
        .strip()
        .lower()
    )


def _discover_email_for_lead(lead: dict) -> dict:
    email = None
    email_source = ""

    website = lead.get("website", "").strip()
    if website:
        email = extract_email_from_website(website)
        if email:
            email_source = "Layer 1 website"

    if not email:
        fallback_tasks = {}
        with ThreadPoolExecutor(max_workers=3) as pool:
            fallback_tasks[
                pool.submit(search_business_email, lead["business_name"], lead["address"])
            ] = "Layer 2 Serper"

            if website:
                fallback_tasks[
                    pool.submit(search_email_via_site_search, website)
                ] = "Layer 4 site search"

            for future in as_completed(fallback_tasks):
                result = future.result()
                if result and not email:
                    email = result
                    email_source = fallback_tasks[future]
                    for pending_future in fallback_tasks:
                        pending_future.cancel()
                    break

    lead["email"] = email or ""
    if email_source:
        lead["email_source"] = email_source

    business_domain = _domain_from_website(lead.get("website", ""))
    lead["email_confidence"] = score_email_confidence(email or "", business_domain) if email else 0

    return lead


def run_scraper(business_type, zip_code, required_leads):
    existing_df = get_existing_leads_for_dedup()
    existing_keys = build_existing_keys(existing_df)
    existing_email_keys = build_existing_email_keys(existing_df)

    valid_count = 0
    rejected_count = 0
    existing_count = 0
    pages_scraped = 0

    valid_batch = []
    rejected_batch = []
    existing_batch = []

    consecutive_unproductive_pages = 0
    consecutive_api_errors = 0
    stop_message = ""

    page = 1

    while valid_count < required_leads and page <= MAX_PAGES:
        pages_scraped = page
        page_valid_count_before = valid_count

        yield _make_status(
            page,
            valid_count,
            rejected_count,
            existing_count,
            f"Fetching Serper page {page}...",
        )

        try:
            places = fetch_places(business_type, zip_code, page=page)
            consecutive_api_errors = 0
        except RuntimeError as exc:
            consecutive_api_errors += 1
            yield _make_status(
                page,
                valid_count,
                rejected_count,
                existing_count,
                f"API error on page {page}: {exc}",
            )

            if consecutive_api_errors >= 3:
                stop_message = f"STOPPED: 3 consecutive Serper API errors. Last error on page {page}: {exc}"
                break

            page += 1
            continue

        if not places:
            consecutive_unproductive_pages += 1
            yield _make_status(
                page,
                valid_count,
                rejected_count,
                existing_count,
                "Serper returned no more results.",
            )

            if consecutive_unproductive_pages >= 2:
                shortfall = required_leads - valid_count
                stop_message = f"REGION EXHAUSTED: only {valid_count} valid leads exist for {business_type} in {zip_code}. Shortfall: {shortfall}."
                break

            page += 1
            continue

        leads_to_crawl = []

        for place in places:
            lead = _build_lead(place, business_type, zip_code)
            business_name = lead["business_name"] or "Unknown"

            if is_duplicate(lead, existing_keys):
                existing_count += 1
                existing_batch.append(lead)
                continue

            if not lead["website"]:
                rejected_count += 1
                rejected_batch.append({**lead, "rejection_reason": "Missing: website"})
                yield _make_status(
                    page,
                    valid_count,
                    rejected_count,
                    existing_count,
                    f"Rejected (Missing: website): {business_name}",
                )
                continue

            leads_to_crawl.append(lead)

        yield _make_status(
            page,
            valid_count,
            rejected_count,
            existing_count,
            f"Page {page}: crawling {len(leads_to_crawl)} businesses in parallel",
        )

        discovered_leads = []
        if leads_to_crawl:
            with ThreadPoolExecutor(max_workers=8) as crawl_pool:
                future_to_lead = {
                    crawl_pool.submit(_discover_email_for_lead, lead): lead for lead in leads_to_crawl
                }

                for future in as_completed(future_to_lead):
                    discovered_leads.append(future.result())

        for lead in discovered_leads:
            if valid_count >= required_leads:
                break

            business_name = lead["business_name"] or "Unknown"

            if not lead.get("email", "").strip():
                rejected_count += 1
                rejected_batch.append({**lead, "rejection_reason": "No email found after all extraction layers"})
                yield _make_status(
                    page,
                    valid_count,
                    rejected_count,
                    existing_count,
                    f"Rejected (No email found after all extraction layers): {business_name}",
                )
                continue

            if is_email_duplicate(lead, existing_email_keys):
                existing_count += 1
                existing_batch.append(lead)
                continue

            is_valid, reason = validate_lead(lead)
            if is_valid:
                valid_count += 1
                register_lead(lead, existing_keys, existing_email_keys)
                valid_batch.append(lead)
                yield _make_status(
                    page,
                    valid_count,
                    rejected_count,
                    existing_count,
                    f"[{valid_count}/{required_leads}] {business_name} — {lead['email']}",
                )
            else:
                rejected_count += 1
                rejected_batch.append({**lead, "rejection_reason": reason})
                yield _make_status(
                    page,
                    valid_count,
                    rejected_count,
                    existing_count,
                    f"Rejected ({reason}): {business_name}",
                )

        page_added_valids = valid_count > page_valid_count_before
        page_had_crawlable_businesses = len(leads_to_crawl) > 0

        if page_had_crawlable_businesses or page_added_valids:
            consecutive_unproductive_pages = 0
        else:
            consecutive_unproductive_pages += 1

        if consecutive_unproductive_pages >= 2 and valid_count < required_leads:
            shortfall = required_leads - valid_count
            stop_message = f"REGION EXHAUSTED: only {valid_count} valid leads exist for {business_type} in {zip_code}. Shortfall: {shortfall}."
            break

        page += 1

    if valid_count < required_leads and page > MAX_PAGES and not stop_message:
        shortfall = required_leads - valid_count
        stop_message = f"PAGE LIMIT REACHED: scraped {MAX_PAGES} pages and found {valid_count} valid leads. Shortfall: {shortfall}."

    run_id = log_run(
        business_type=business_type,
        zip_code=zip_code,
        requested_leads=required_leads,
        valid_count=valid_count,
        rejected_count=rejected_count,
        existing_count=existing_count,
        pages_scraped=pages_scraped,
    )

    if valid_batch:
        append_leads(valid_batch, run_id=run_id)

    if rejected_batch:
        append_rejected_leads(rejected_batch, run_id=run_id)

    final_message = stop_message or f"Run {run_id} complete — {valid_count} valid leads."

    yield _make_status(
        pages_scraped,
        valid_count,
        rejected_count,
        existing_count,
        final_message,
        done=True,
        run_id=run_id,
        valid_batch=valid_batch,
    )
