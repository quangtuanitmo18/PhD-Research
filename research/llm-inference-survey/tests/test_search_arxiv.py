import unittest

from scripts.search_arxiv import annotate_records, build_query, parse_atom_feed


ATOM_FIXTURE = """<?xml version="1.0" encoding="UTF-8"?>
<feed xmlns="http://www.w3.org/2005/Atom"
      xmlns:opensearch="http://a9.com/-/spec/opensearch/1.1/"
      xmlns:arxiv="http://arxiv.org/schemas/atom">
  <opensearch:totalResults>12</opensearch:totalResults>
  <entry>
    <id>http://arxiv.org/abs/2401.00001v2</id>
    <title>  Queueing-aware
      LLM serving  </title>
    <summary> First line.
      Second line. </summary>
    <published>2024-01-01T00:00:00Z</published>
    <updated>2024-02-01T00:00:00Z</updated>
    <author><name>Ada Lovelace</name></author>
    <author><name>Alan Turing</name></author>
    <category term="cs.DC" />
    <arxiv:primary_category term="cs.DC" />
    <arxiv:doi>10.1000/example</arxiv:doi>
    <link href="https://arxiv.org/pdf/2401.00001v2" rel="related" type="application/pdf" />
  </entry>
</feed>
"""


class ParseAtomFeedTests(unittest.TestCase):
    def test_parses_total_and_normalizes_record_text(self):
        total, records = parse_atom_feed(ATOM_FIXTURE)

        self.assertEqual(12, total)
        self.assertEqual(1, len(records))
        self.assertEqual("2401.00001", records[0]["arxiv_id"])
        self.assertEqual("Queueing-aware LLM serving", records[0]["title"])
        self.assertEqual("First line. Second line.", records[0]["abstract"])
        self.assertEqual(["Ada Lovelace", "Alan Turing"], records[0]["authors"])
        self.assertEqual("10.1000/example", records[0]["doi"])


class BuildQueryTests(unittest.TestCase):
    def test_adds_inclusive_submission_date_for_core_layer(self):
        self.assertEqual(
            '(all:"large language model" AND all:serving) AND '
            'submittedDate:[202201010000 TO 202609102359]',
            build_query(
                'all:"large language model" AND all:serving',
                start_date="2022-01-01",
                end_date="2026-09-10",
            ),
        )


class AnnotateRecordsTests(unittest.TestCase):
    def test_adds_route_metadata_without_mutating_input(self):
        original = [{"arxiv_id": "2401.00001", "title": "Example"}]

        annotated = annotate_records(original, "SF2")

        self.assertEqual("SF2-ARXIV-EN-001", annotated[0]["query_id"])
        self.assertEqual("SF2", annotated[0]["query_family"])
        self.assertEqual("RQ2", annotated[0]["mapped_rq"])
        self.assertNotIn("query_id", original[0])


if __name__ == "__main__":
    unittest.main()
