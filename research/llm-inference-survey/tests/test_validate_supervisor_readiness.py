import unittest

from scripts import validate_supervisor_readiness as validator
from scripts.validate_supervisor_readiness import (
    abstract_word_count,
    route_taxonomy_issues,
)


class ValidateSupervisorReadinessTests(unittest.TestCase):
    def test_selected_mandatory_databases_exclude_scopus_and_web_of_science(self):
        self.assertEqual(
            {"IEEE Xplore", "ACM Digital Library", "arXiv"},
            validator.MANDATORY_DATABASES,
        )

    def test_abstract_word_count_ignores_latex_commands(self):
        text = r"\textbf{Objective.} One two. \emph{Three} four--five."
        self.assertEqual(6, abstract_word_count(text))

    def test_route_taxonomy_accepts_sf_to_rq_mapping(self):
        rows = [{
            "query_id": "SF4-DB-EN-001",
            "query_family": "SF4",
            "mapped_rq": "RQ3",
            "retrieval_mode": "FULL_EXPORT",
            "prisma_source_type": "DATABASE",
            "search_status": "RUN",
            "database": "Web of Science",
        }]
        self.assertEqual([], route_taxonomy_issues(rows, require_mandatory=False))

    def test_route_taxonomy_reports_wrong_mapping_and_missing_mandatory_routes(self):
        rows = [{
            "query_id": "BAD",
            "query_family": "SF4",
            "mapped_rq": "RQ4",
            "retrieval_mode": "TOP_N_PILOT",
            "prisma_source_type": "DATABASE",
            "search_status": "RUN",
            "database": "Web of Science",
        }]
        issues = route_taxonomy_issues(rows, require_mandatory=True)
        self.assertTrue(any("BAD" in issue and "mapping" in issue for issue in issues))
        self.assertTrue(any("IEEE Xplore" in issue for issue in issues))
        self.assertTrue(any("ACM Digital Library" in issue for issue in issues))

    def test_pending_full_exports_satisfy_database_coverage_without_entering_prisma(self):
        rows = [
            {
                "query_id": f"SF1-{database}-EN-001",
                "query_family": "SF1",
                "mapped_rq": "RQ1",
                "retrieval_mode": "FULL_EXPORT",
                "prisma_source_type": "NOT_COUNTED",
                "search_status": "RUN",
                "database": database,
            }
            for database in ("IEEE Xplore", "ACM Digital Library", "arXiv")
        ]
        self.assertEqual([], route_taxonomy_issues(rows))

    def test_verified_exclusion_is_not_an_unresolved_retrieval(self):
        rows = [
            {"paper_id": "P1", "retrieval_status": "VERIFIED_INCLUDED"},
            {"paper_id": "P2", "retrieval_status": "USER_DOWNLOAD_REQUIRED"},
            {"paper_id": "P3", "retrieval_status": "VERIFIED_EXCLUDED"},
        ]
        unresolved_retrievals = getattr(validator, "unresolved_retrievals", lambda value: value)
        self.assertEqual(
            ["P2"],
            [row["paper_id"] for row in unresolved_retrievals(rows)],
        )


if __name__ == "__main__":
    unittest.main()
