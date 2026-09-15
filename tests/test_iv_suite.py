from contextlib import redirect_stdout
import hashlib
from http.client import IncompleteRead
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from urllib.error import URLError

from iv_suite import DEFAULT_PAGES, validate_pages, main, run_suite
from iv_test import TemplateError


class SuiteTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.page = {'id': 'sample', 'url': 'https://example.com/?p=1', 'expect': {'title': 'Title'}}
        self.template = 'title: //h1\nbody: //article'

    def save_cached_page(self):
        data = b'<h1>Title</h1><article><p>Text</p></article>'
        (self.root / 'sample.html').write_bytes(data)
        metadata = {
            'url': self.page['url'],
            'final_url': self.page['url'],
            'sha256': hashlib.sha256(data).hexdigest(),
        }
        (self.root / 'sample.json').write_text(json.dumps(metadata), encoding='utf-8')

    def test_default_pages_are_valid(self):
        pages = validate_pages(DEFAULT_PAGES)
        self.assertTrue(pages)
        self.assertTrue(all(set(page) == {'id', 'url'} for page in pages))

    def test_offline_never_fetches_and_continues_after_missing_page(self):
        self.save_cached_page()
        with patch('iv_suite.urlopen') as fetch, redirect_stdout(io.StringIO()):
            report = run_suite([dict(self.page, id='missing'), self.page], self.template, self.root)
        fetch.assert_not_called()
        self.assertEqual(report['summary']['passed'], 1)
        self.assertEqual(report['summary']['errors'], 1)

    def test_cache_checks_url_and_hash(self):
        self.save_cached_page()
        with redirect_stdout(io.StringIO()):
            changed = run_suite([dict(self.page, url='https://example.com/?p=2')], self.template, self.root)
            self.assertEqual(changed['summary']['errors'], 1)
            (self.root / 'sample.html').write_bytes(b'changed')
            changed = run_suite([self.page], self.template, self.root)
            self.assertEqual(changed['summary']['errors'], 1)

    def test_title_mismatch_is_failure_not_fetch_error(self):
        self.save_cached_page()
        with redirect_stdout(io.StringIO()):
            report = run_suite([dict(self.page, expect={'title': 'Wrong'})], self.template, self.root)
        self.assertEqual(report['summary']['failed'], 1)

    def test_refresh_failure_does_not_silently_use_old_html(self):
        self.save_cached_page()
        with patch('iv_suite.urlopen', side_effect=URLError('offline')), redirect_stdout(io.StringIO()):
            report = run_suite([self.page], self.template, self.root, refresh=True)
        self.assertEqual(report['summary']['errors'], 1)

    def test_refresh_saves_response_and_final_url(self):
        with patch('iv_suite.urlopen') as fetch, redirect_stdout(io.StringIO()):
            response = fetch.return_value.__enter__.return_value
            response.headers.get_content_type.return_value = 'text/html'
            response.read.return_value = b'<h1>Title</h1><article>Body</article>'
            response.url = 'https://example.com/final/'
            result = run_suite([self.page], self.template, self.root, refresh=True)
        self.assertEqual(result['summary']['passed'], 1)
        metadata = json.loads((self.root / 'sample.json').read_text())
        self.assertEqual(metadata['final_url'], 'https://example.com/final/')
        self.assertIn('fetched_at', metadata)

    def test_incomplete_download_does_not_stop_following_pages(self):
        with patch('iv_suite.urlopen') as fetch, redirect_stdout(io.StringIO()):
            response = fetch.return_value.__enter__.return_value
            response.headers.get_content_type.return_value = 'text/html'
            response.read.side_effect = [IncompleteRead(b'Lorem', 100), b'<h1>Title</h1><article>Ipsum</article>']
            response.url = self.page['url']
            result = run_suite([dict(self.page, id='broken'), self.page], self.template, self.root, refresh=True)
        self.assertEqual([item['exit_code'] for item in result['results']], [2, 0])
        self.assertEqual(fetch.call_count, 2)
        self.assertFalse((self.root / 'broken.html').exists())

    def test_pages_reject_duplicate_and_unsafe_ids(self):
        for pages in ([self.page, self.page], [dict(self.page, id='../escape')]):
            with self.assertRaises(TemplateError):
                validate_pages(pages)

    def test_cli_exit_code_and_aggregate_report(self):
        self.save_cached_page()
        template = self.root / 'template.tpl'
        template.write_text(self.template)
        report = self.root / 'report.json'
        with patch('iv_suite.DEFAULT_PAGES', [self.page]), redirect_stdout(io.StringIO()):
            code = main([ '--template', str(template), '--cache', str(self.root), '--json', str(report)])
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(report.read_text())['summary']['passed'], 1)

    def test_baseline_comparison_and_modified_summary(self):
        self.save_cached_page()
        baseline_dir = self.root / 'baseline'
        with redirect_stdout(io.StringIO()):
            run_suite([self.page], self.template, self.root,
                      baseline_dir=baseline_dir, update_baseline=True)
            report = run_suite(
                [self.page], self.template + '\n@set_attr(dir, "rtl"): //p', self.root,
                baseline_dir=baseline_dir, fail_on_diff=True,
            )
        self.assertEqual(report['summary']['modified'], 1)
        self.assertEqual(report['results'][0]['exit_code'], 1)


if __name__ == '__main__':
    unittest.main()
