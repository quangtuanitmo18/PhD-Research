import unittest

from scripts.fetch_cyberleninka_abstracts import extract_meta_description


class ExtractMetaDescriptionTests(unittest.TestCase):
    def test_extracts_and_unescapes_description(self):
        html = '''
        <html><head>
        <meta name="description" content="Модель LLM &#43; очередь &amp; восстановление." />
        </head></html>
        '''

        self.assertEqual(
            "Модель LLM + очередь & восстановление.",
            extract_meta_description(html),
        )

    def test_returns_empty_string_when_description_is_missing(self):
        self.assertEqual("", extract_meta_description("<html><head></head></html>"))


if __name__ == "__main__":
    unittest.main()
