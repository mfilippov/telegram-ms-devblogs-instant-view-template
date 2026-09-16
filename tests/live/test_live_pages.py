"""Opt-in network checks: uv run python -m unittest discover -s tests/live -v."""
from pathlib import Path
import tempfile
import unittest

from iv_suite import DEFAULT_PAGES, run_suite


ROOT = Path(__file__).resolve().parents[2]


class LivePageTests(unittest.TestCase):
    def test_vscode_release_notes_have_no_validation_errors(self):
        template = (ROOT / 'vscode.tpl').read_text(encoding='utf-8')
        with tempfile.TemporaryDirectory() as cache:
            for version in ('1_137', '1_138', '1_139'):
                page = {'id': 'vscode-' + version.replace('_', '-'),
                        'url': f'https://code.visualstudio.com/updates/v{version}/'}
                with self.subTest(url=page['url']):
                    result = run_suite([page], template, cache, refresh=True, output_format='summary')
                    self.assertEqual(result['results'][0]['exit_code'], 0, result['results'][0])

    def test_public_articles_have_no_validation_errors(self):
        template = (ROOT / 'instant-view.tpl').read_text(encoding='utf-8-sig')
        with tempfile.TemporaryDirectory() as cache:
            for page in DEFAULT_PAGES:
                with self.subTest(url=page['url']):
                    result = run_suite([page], template, cache, refresh=True, output_format='summary')
                    self.assertEqual(result['results'][0]['exit_code'], 0, result['results'][0])


if __name__ == '__main__':
    unittest.main()
