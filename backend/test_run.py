import os, sys
os.environ["DATABASE_URL"] = "postgresql://dummy:dummy@localhost:5432/dummy"

import pandas as pd

_rejected_collected = []
_valid_collected = []

import storage.db_store as db_store
db_store.get_existing_leads_for_dedup = lambda: pd.DataFrame(columns=["business_name","phone","email"])
db_store.append_leads = lambda leads, run_id=None: _valid_collected.extend(leads)
db_store.append_rejected_leads = lambda leads, run_id=None: _rejected_collected.extend(leads)

import utils.logger as logger_module
logger_module.log_run = lambda **kwargs: "TEST-RUN"

from scraper_engine import run_scraper

business_type = sys.argv[1] if len(sys.argv) > 1 else "plumbers"
zip_code      = sys.argv[2] if len(sys.argv) > 2 else "Houston TX"
leads         = int(sys.argv[3]) if len(sys.argv) > 3 else 5

print(f"\n Scraping: {business_type} in {zip_code} | Target: {leads} leads\n")

for status in run_scraper(business_type, zip_code, leads):
    print(status["status_msg"])
    if status.get("done"):
        batch = status.get("valid_batch", [])
        print(f"\n{'='*60}")
        print(f"  VALID LEADS: {status['valid_count']}")
        print(f"{'='*60}")
        if batch:
            for lead in batch:
                print(f"\n  {lead['business_name']}")
                print(f"   Email  : {lead['email']}")
                print(f"   Score  : {lead.get('email_confidence', 0)}/100")
                print(f"   Source : {lead.get('email_source', '')}")
                print(f"   Website: {lead['website']}")
                print(f"   Phone  : {lead['phone']}")
        else:
            print("  (none)")

        print(f"\n{'='*60}")
        print(f"  REJECTED LEADS: {status['rejected_count']}")
        print(f"{'='*60}")
        if _rejected_collected:
            for lead in _rejected_collected:
                print(f"\n  {lead['business_name']}")
                print(f"   Email   : {lead['email'] or '(no email found)'}")
                print(f"   Website : {lead['website']}")
                print(f"   Reason  : {lead.get('rejection_reason', '')}")
        else:
            print("  (none)")

        print(f"\n{'='*60}")
        print(f"  SUMMARY")
        print(f"{'='*60}")
        print(f"  Valid    : {status['valid_count']}")
        print(f"  Rejected : {status['rejected_count']}")
        print(f"  Pages    : {status['page']}")
        print()
