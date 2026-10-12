from pathlib import Path


MIGRATION = Path("Backend/Database/039_backfill_prospect_industries.sql")
RUNNER = Path("Backend/Data/DatabaseMigrationRunner.cs")
PROJECT = Path("Backend/Backend.csproj")


def test_generic_prospect_types_are_backfilled_from_source_job_niche() -> None:
    sql = MIGRATION.read_text(encoding="utf-8").lower()

    assert "prospect.source_job_id" in sql
    assert "job.business_types" in sql
    assert "openjson" in sql
    assert "select count_big(*)" in sql
    assert "'service'" in sql
    assert "'point of interest'" in sql
    assert "'undefined'" in sql
    assert "when 'energy brokers' then 'energy broker'" in sql
    assert "else left(original_industry, 100)" in sql


def test_industry_backfill_is_registered_for_deployment() -> None:
    runner = RUNNER.read_text(encoding="utf-8")

    assert '"039_backfill_prospect_industries.sql"' in runner