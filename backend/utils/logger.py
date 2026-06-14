from storage.db_store import insert_scrape_run


def log_run(
    business_type: str,
    zip_code: str,
    requested_leads: int,
    valid_count: int,
    rejected_count: int,
    existing_count: int,
    pages_scraped: int,
) -> str:
    """
    Write one row to scrape_runs table summarising this scraping session.
    Returns the generated run_id (8-char uppercase hex) for display in the UI.
    """
    return insert_scrape_run(
        business_type=business_type,
        zip_code=zip_code,
        requested_leads=requested_leads,
        valid_count=valid_count,
        rejected_count=rejected_count,
        existing_count=existing_count,
        pages_scraped=pages_scraped,
    )