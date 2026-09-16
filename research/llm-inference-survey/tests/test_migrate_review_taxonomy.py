import csv
import importlib.util
import sys
import tempfile
import unittest
from pathlib import Path


SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "migrate_review_taxonomy.py"


def load_module():
    spec = importlib.util.spec_from_file_location("migrate_review_taxonomy", SCRIPT)
    if spec is None or spec.loader is None:
        raise RuntimeError("cannot load migration module")
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def write_csv(path: Path, fields: list[str], rows: list[dict[str, str]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows)


class ReviewTaxonomyMigrationTests(unittest.TestCase):
    def test_migration_is_idempotent_and_preserves_scientific_decisions(self):
        module = load_module()
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            write_csv(
                root / "data/search-log.csv",
                [
                    "query_id", "query_family", "corpus_layer", "language",
                    "database", "search_string", "date_searched", "cutoff_date",
                    "filters", "search_status", "records_found", "records_exported",
                    "records_after_deduplication", "notes",
                ],
                [
                    {
                        "query_id": "Q5-OA-EN-001",
                        "query_family": "Q5",
                        "corpus_layer": "CORE_LLM",
                        "language": "en",
                        "database": "OpenAlex",
                        "search_string": "LLM workflow latency",
                        "date_searched": "2026-08-29",
                        "cutoff_date": "2026-08-29",
                        "filters": "publication date",
                        "search_status": "RUN",
                        "records_found": "100",
                        "records_exported": "30",
                        "records_after_deduplication": "25",
                        "notes": "OpenAlex relevance-ranked first page",
                    },
                    {
                        "query_id": "SNOWBALL-G5-001",
                        "query_family": "Q3;Q5",
                        "corpus_layer": "CORE_LLM",
                        "language": "en",
                        "database": "Backward/forward citation snowballing",
                        "search_string": "citation links",
                        "date_searched": "2026-08-30",
                        "cutoff_date": "2026-08-30",
                        "filters": "seed list",
                        "search_status": "RUN",
                        "records_found": "12",
                        "records_exported": "0",
                        "records_after_deduplication": "0",
                        "notes": "Checked citation graph",
                    },
                ],
            )
            write_csv(
                root / "data/claim-ledger.csv",
                [
                    "claim_id", "section_id", "claim_text_ru", "claim_text_en",
                    "claim_type", "relevance_rq", "relevance_paper",
                    "supporting_paper_ids", "contradicting_paper_ids",
                    "required_evidence", "full_text_verified", "evidence_strength",
                    "status", "reviewer_notes",
                ],
                [
                    {
                        "claim_id": "C-GAP-003",
                        "section_id": "09-research-gaps",
                        "claim_text_ru": "gap",
                        "claim_text_en": "gap",
                        "claim_type": "GAP",
                        "relevance_rq": "RQ4",
                        "relevance_paper": "PAPER3",
                        "supporting_paper_ids": "P0001",
                        "contradicting_paper_ids": "P0002",
                        "required_evidence": "multiple routes",
                        "full_text_verified": "YES",
                        "evidence_strength": "B",
                        "status": "VERIFIED",
                        "reviewer_notes": "bounded",
                    }
                ],
            )
            write_csv(
                root / "data/literature-matrix.csv",
                ["paper_id", "bibtex_key", "relevance_rq", "screening_status"],
                [{
                    "paper_id": "P0001",
                    "bibtex_key": "example2026",
                    "relevance_rq": "RQ4",
                    "screening_status": "FULL_TEXT_INCLUDED",
                }],
            )

            first = module.migrate(root)
            second = module.migrate(root)

            self.assertEqual(first, second)
            with (root / "data/search-log.csv").open(
                encoding="utf-8", newline=""
            ) as handle:
                reader = csv.DictReader(handle)
                search_rows = list(reader)
                fields = list(reader.fieldnames or [])
            self.assertIn("mapped_rq", fields)
            self.assertIn("retrieval_mode", fields)
            self.assertIn("prisma_source_type", fields)
            self.assertEqual("SF5", search_rows[0]["query_family"])
            self.assertEqual("RQ4", search_rows[0]["mapped_rq"])
            self.assertEqual("TOP_N_PILOT", search_rows[0]["retrieval_mode"])
            self.assertEqual("DATABASE", search_rows[0]["prisma_source_type"])
            self.assertEqual("SF3;SF5", search_rows[1]["query_family"])
            self.assertEqual("RQ3;RQ4", search_rows[1]["mapped_rq"])
            self.assertEqual("SNOWBALL", search_rows[1]["retrieval_mode"])
            self.assertEqual("OTHER_METHOD", search_rows[1]["prisma_source_type"])

            with (root / "data/claim-ledger.csv").open(
                encoding="utf-8", newline=""
            ) as handle:
                claim = next(csv.DictReader(handle))
            self.assertEqual("SO1", claim["synthesis_objective"])

            with (root / "data/literature-matrix.csv").open(
                encoding="utf-8", newline=""
            ) as handle:
                paper = next(csv.DictReader(handle))
            self.assertEqual("P0001", paper["paper_id"])
            self.assertEqual("example2026", paper["bibtex_key"])
            self.assertEqual("RQ4", paper["relevance_rq"])
            self.assertEqual("FULL_TEXT_INCLUDED", paper["screening_status"])

    def test_migration_rejects_rq5_in_literature_matrix(self):
        module = load_module()
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            write_csv(
                root / "data/search-log.csv",
                ["query_id", "query_family", "database", "search_status", "notes"],
                [{
                    "query_id": "Q1-OA-EN-001",
                    "query_family": "Q1",
                    "database": "OpenAlex",
                    "search_status": "RUN",
                    "notes": "first page",
                }],
            )
            write_csv(
                root / "data/claim-ledger.csv",
                ["claim_id", "claim_type"],
                [{"claim_id": "C-TEST-001", "claim_type": "METHOD"}],
            )
            write_csv(
                root / "data/literature-matrix.csv",
                ["paper_id", "relevance_rq"],
                [{"paper_id": "P0001", "relevance_rq": "RQ5"}],
            )

            with self.assertRaisesRegex(ValueError, "RQ5"):
                module.migrate(root)


if __name__ == "__main__":
    unittest.main()
