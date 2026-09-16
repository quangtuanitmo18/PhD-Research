import importlib.util
import io
import sys
import unittest
import urllib.error
from collections import defaultdict
from contextlib import redirect_stderr
from pathlib import Path
from unittest.mock import patch


SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "build_openalex_corpus.py"
SPEC = importlib.util.spec_from_file_location("build_openalex_corpus", SCRIPT)
MODULE = importlib.util.module_from_spec(SPEC)
assert SPEC and SPEC.loader
sys.modules[SPEC.name] = MODULE
SPEC.loader.exec_module(MODULE)


class FakeResponse:
    def __init__(self, payload: bytes):
        self.payload = payload

    def __enter__(self):
        return io.BytesIO(self.payload)

    def __exit__(self, exc_type, exc, traceback):
        return False


class FetchJsonTests(unittest.TestCase):
    def test_retries_a_transient_timeout(self):
        attempts = 0

        def flaky_urlopen(request, timeout):
            nonlocal attempts
            attempts += 1
            if attempts == 1:
                raise TimeoutError("temporary OpenAlex timeout")
            return FakeResponse(b'{"ok": true}')

        with (
            patch.object(MODULE.urllib.request, "urlopen", side_effect=flaky_urlopen),
            patch.object(MODULE.time, "sleep"),
            redirect_stderr(io.StringIO()),
        ):
            try:
                result = MODULE.fetch_json("https://api.openalex.org/works")
            except TimeoutError:
                self.fail("fetch_json did not retry a transient timeout")

        self.assertEqual({"ok": True}, result)
        self.assertEqual(2, attempts)

    def test_retries_openalex_rate_limit_and_honors_retry_after(self):
        rate_limit = urllib.error.HTTPError(
            "https://api.openalex.org/works",
            429,
            "Too Many Requests",
            {"Retry-After": "3"},
            None,
        )

        with (
            patch.object(
                MODULE.urllib.request,
                "urlopen",
                side_effect=[rate_limit, FakeResponse(b'{"ok": true}')],
            ),
            patch.object(MODULE.time, "sleep") as sleep,
            redirect_stderr(io.StringIO()),
        ):
            result = MODULE.fetch_json("https://api.openalex.org/works")

        self.assertEqual({"ok": True}, result)
        sleep.assert_called_once_with(3.0)

    def test_prisma_summary_distinguishes_routes_from_openalex_queries(self):
        counts = defaultdict(int, {
            "TITLE_ABSTRACT_INCLUDED": 8,
            "TITLE_ABSTRACT_EXCLUDED": 2,
        })

        summary = MODULE.build_prisma_summary(
            raw_records=[{}] * 12,
            unique_records=[{}] * 10,
            counts=counts,
            search_rows=[{}] * 31,
        )

        self.assertEqual(31, summary["logged_search_routes"])
        self.assertEqual(len(MODULE.QUERIES), summary["openalex_query_runs"])
        self.assertEqual(2, summary["duplicates_removed"])
        self.assertEqual("Multiple documented sources", summary["database"])

    def test_external_seed_file_has_unique_verified_dois(self):
        records = MODULE.load_external_seed_records(
            SCRIPT.parents[1] / "data" / "verified-external-seeds.csv"
        )
        dois = [record["doi"] for record in records]

        self.assertEqual(7, len(records))
        self.assertEqual(len(dois), len(set(dois)))
        self.assertTrue(all(record["verification_notes"] for record in records))


if __name__ == "__main__":
    unittest.main()
