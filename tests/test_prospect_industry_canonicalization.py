from pathlib import Path

from ecusa_lead_engine.services.business_relevance import normalize_requested_business_type

MIGRATION = Path("Backend/Database/040_canonicalize_verified_industry_aliases.sql")
RUNNER = Path("Backend/Data/DatabaseMigrationRunner.cs")
PROJECT = Path("Backend/Backend.csproj")
REPOSITORY = Path("Backend/Data/ProspectsRepository.cs")


def test_energy_broker_aliases_share_one_canonical_industry() -> None:
    aliases = [
        "Energy Broker",
        "Energy Brokers",
        "Energy Brokerage",
        "Energy Brokerage Company",
        "Energy Brokerage Companies",
    ]
    assert {normalize_requested_business_type(value) for value in aliases} == {"energy broker"}


def test_only_verified_aliases_are_permanently_rewritten() -> None:
    sql = MIGRATION.read_text(encoding="utf-8").lower()
    assert "'energy brokerage companies'" in sql
    assert "then 'energy broker'" in sql
    assert "'insurance agency'" in sql
    assert "consultant" not in sql
    assert "other / unclassified" not in sql


def test_kpi_groups_ambiguous_categories_without_rewriting_them() -> None:
    source = REPOSITORY.read_text(encoding="utf-8").lower()
    assert "then 'other / unclassified'" in source
    assert "then 'energy broker'" in source
    assert "then 'insurance agency'" in source


def test_alias_migration_is_registered_and_published() -> None:
    runner = RUNNER.read_text(encoding="utf-8")
    project = PROJECT.read_text(encoding="utf-8")
    assert '"040_canonicalize_verified_industry_aliases.sql"' in runner
    assert "Database\\040_canonicalize_verified_industry_aliases.sql" in project
