import importlib.util
import unittest
from pathlib import Path


SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "enrich_sciencedirect_metadata.py"


def load_module():
    spec = importlib.util.spec_from_file_location("enrich_sciencedirect_metadata", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


class ScienceDirectMetadataTests(unittest.TestCase):
    def setUp(self):
        self.module = load_module()

    def test_extracts_pii_from_sciencedirect_url(self):
        self.assertEqual(
            "S0167819126000347",
            self.module.extract_pii(
                "https://www.sciencedirect.com/science/article/pii/S0167819126000347"
            ),
        )

    def test_parses_verified_elsevier_core_metadata(self):
        payload = {
            "full-text-retrieval-response": {
                "coredata": {
                    "prism:doi": "10.1016/j.parco.2026.103216",
                    "dc:title": "SmartBatchLLM ",
                    "prism:coverDate": "2026-12-31",
                }
            }
        }

        result = self.module.parse_elsevier_payload(payload)

        self.assertEqual("10.1016/j.parco.2026.103216", result["doi"])
        self.assertEqual("2026", result["year"])
        self.assertEqual("SmartBatchLLM", result["verified_title"])

    def test_reconstructs_openalex_inverted_abstract_in_position_order(self):
        inverted = {"service": [2], "LLM": [0], "time": [3], "inference": [1]}

        self.assertEqual(
            "LLM inference service time",
            self.module.invert_abstract(inverted),
        )

    def test_existing_export_metadata_is_not_overwritten_by_empty_enrichment(self):
        record = {
            "title": "Original title",
            "authors": "A. Author",
            "year": "2025",
            "doi": "10.1/original",
            "abstract": "Existing abstract",
        }
        enrichment = {
            "verified_title": "",
            "authors": "",
            "year": "",
            "doi": "",
            "abstract": "",
        }

        result = self.module.merge_metadata(record, enrichment)

        self.assertEqual("Original title", result["title"])
        self.assertEqual("10.1/original", result["doi"])
        self.assertEqual("Existing abstract", result["abstract"])


if __name__ == "__main__":
    unittest.main()
