from contextlib import redirect_stderr, redirect_stdout
import io
from pathlib import Path
import tempfile
import unittest

from iv_output import apply_baseline, canonical_html, diff_snapshots, format_result, load_snapshot, snapshot
from iv_test import Engine, main, preview
from lxml import html


TEMPLATE = 'title: //h1\nbody: //article'


def make(body, template=TEMPLATE):
    engine = Engine(template, '<h1>Title</h1><article>' + body + '</article>').run()
    return snapshot(engine, template, 'sample'), engine.report()


class OutputTests(unittest.TestCase):
    def test_page_direction_changes_are_detected_and_previewed(self):
        before, _ = make('<p>Ipsum</p>')
        for attributes in ('<html dir="rtl"><body><article>', '<html><body><article dir="rtl">',
                           '<html dir="rtl"><body><article dir="ltr">'):
            with self.subTest(attributes=attributes):
                engine = Engine(TEMPLATE, attributes + '<h1>Title</h1><p>Ipsum</p></article></body></html>').run()
                after = snapshot(engine, TEMPLATE, 'sample')
                self.assertEqual(after['properties']['dir'], 'rtl')
                self.assertIn('+ dir: rtl', diff_snapshots(before, after)['preview_diff'])
                self.assertEqual(html.fromstring(preview(engine, engine.report())).xpath('//body/@dir'), ['rtl'])
                self.assertEqual(html.fromstring(preview(engine, engine.report())).xpath('//body/div/@dir'), ['rtl'])

    def test_nested_direction_survives_wrapper_removal(self):
        before, _ = make('<div><p>Ipsum</p></div>')
        after, report = make('<div dir="rtl"><p>Ipsum</p></div>')
        self.assertTrue(report['ok'])
        self.assertTrue(diff_snapshots(before, after)['modified'])
        self.assertEqual(after['body'][0]['html'], '<p dir="rtl">Ipsum</p>')
        result, _ = make('<div dir="rtl">Lorem<section><p>Ipsum</p><p dir="ltr">Dolor</p></section>Sit</div><p>Amet</p>')
        self.assertEqual([b['html'] for b in result['body']], [
            '<p dir="rtl">Lorem</p>', '<p dir="rtl">Ipsum</p>',
            '<p dir="ltr">Dolor</p>', '<p dir="rtl">Sit</p>', '<p>Amet</p>',
        ])

    def test_ignored_content_is_absent_from_nested_snapshots(self):
        before, _ = make('<p>Lorem</p><pre>Ipsum</pre>')
        after, _ = make('<p><script>Dolor</script>Lorem</p><pre><script>Sit</script>Ipsum</pre>')
        self.assertFalse(diff_snapshots(before, after)['modified'])
        empty, report = make('<script>Lorem</script>')
        self.assertEqual(empty['body'], [])
        self.assertFalse(report['ok'])

    def test_cli_fails_on_direction_change(self):
        with tempfile.TemporaryDirectory() as temp, redirect_stdout(io.StringIO()):
            root = Path(temp)
            source = root / 'source.html'
            template = root / 'template.tpl'
            template.write_text(TEMPLATE)
            args = ['--html', str(source), '--template', str(template), '--baseline', str(root / 'baseline.json')]
            source.write_text('<h1>Lorem</h1><article><p>Ipsum</p></article>')
            self.assertEqual(main(args + ['--update-baseline']), 0)
            source.write_text('<h1>Lorem</h1><article dir="rtl"><p>Ipsum</p></article>')
            self.assertEqual(main(args + ['--fail-on-diff']), 1)

    def test_preformatted_diff_matches_telegram_style(self):
        before, _ = make('<pre>Lorem ipsum</pre>')
        after, report = make('<pre data-language="console">Lorem ipsum</pre>')
        comparison = diff_snapshots(before, after)
        comparison['status'] = 'modified'
        self.assertEqual(comparison['preview_diff'], [
            '- body[0#Preformatted]: <pre>Lorem ipsum</pre>',
            '+ body[0#Preformatted]: <pre data-language="console">Lorem ipsum</pre>'])
        output = format_result(report, comparison)
        self.assertIn('Instant View was modified\n------------------------\nPreview diff:', output)
        self.assertIn('Instant View successfully generated, but was modified', output)

    def test_source_language_and_code_whitespace_preserved(self):
        value = canonical_html(html.fromstring('<pre><code class="language-console">first\n  indented\n\nlast</code></pre>'))
        self.assertEqual(value, '<pre data-language="console">first <br/>  indented <br/> <br/>last</pre>')
        self.assertEqual(canonical_html(html.fromstring('<pre>a<br>b</pre>')), '<pre>a <br/>b</pre>')

    def test_preserves_html_escaping_and_code_changes(self):
        before, _ = make('<pre> a &lt; b\n  c</pre>')
        after, _ = make('<pre> a &lt; b\n c</pre>')
        result = diff_snapshots(before, after)
        self.assertTrue(result['modified'])
        self.assertIn('&lt;', result['preview_diff'][0])

    def test_insert_does_not_mark_all_later_blocks_changed(self):
        before, _ = make('<p>First</p><p>Last</p>')
        after, _ = make('<p>First</p><p>Inserted</p><p>Last</p>')
        self.assertEqual(diff_snapshots(before, after)['preview_diff'], ['+ body[1#Paragraph]: <p>Inserted</p>'])

    def test_nested_content_and_media_attributes_detected(self):
        before, _ = make('<ul><li><a href="/old">Link</a></li></ul><img src="old.png">')
        after, _ = make('<ul><li><a href="/new">Link</a></li></ul><img src="new.png">')
        diff = diff_snapshots(before, after)['preview_diff']
        self.assertTrue(any('#List' in line and '/new' in line for line in diff))
        self.assertTrue(any('#Image' in line and 'new.png' in line for line in diff))

    def test_wrappers_and_presentation_do_not_make_diff(self):
        before, _ = make('<div class="old"><p style="color:red">Same</p></div>')
        after, _ = make('<section class="new"><p style="color:blue">Same</p></section>')
        self.assertFalse(diff_snapshots(before, after)['modified'])

    def test_rules_only_change_is_not_preview_modification(self):
        before, _ = make('<p>Same</p>')
        after, report = make('<p>Same</p>', TEMPLATE + '\n# comment')
        diff = diff_snapshots(before, after)
        diff['status'] = 'not_modified'
        self.assertFalse(diff['modified'])
        self.assertEqual(diff['rules_diff'], ['+ [2] # comment'])
        output = format_result(report, diff)
        self.assertIn('Rules diff:', output)
        self.assertIn('Instant View was not modified', output)

    def test_missing_baseline_does_not_claim_not_modified(self):
        current, report = make('<p>Body</p>')
        diff = apply_baseline(current, report)
        self.assertEqual(diff['status'], 'not_compared')
        self.assertNotIn('was not modified', format_result(report, diff))

    def test_baseline_validation_and_failed_result_not_accepted(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / 'baseline.json'
            current, report = make('<p>Body</p>')
            with self.assertRaisesRegex(ValueError, 'Baseline missing'):
                apply_baseline(current, report, path)
            apply_baseline(current, report, path, update=True)
            original = path.read_bytes()
            self.assertEqual(apply_baseline(current, report, path)['status'], 'not_modified')
            failed = dict(report, ok=False, errors=['Title is required'])
            self.assertFalse(apply_baseline(current, failed, path, update=True)['baseline_updated'])
            self.assertEqual(path.read_bytes(), original)
            with self.assertRaisesRegex(ValueError, 'identity'):
                load_snapshot(path, 'another-page')
            path.write_text('{"schema": 999}')
            with self.assertRaises(ValueError):
                load_snapshot(path, 'sample')

    def test_cli_diff_exit_code_and_no_implicit_accept(self):
        with tempfile.TemporaryDirectory() as temp, redirect_stdout(io.StringIO()) as output, redirect_stderr(io.StringIO()):
            root = Path(temp)
            (root / 'source.html').write_text('<h1>Title</h1><article><p>Before</p></article>')
            (root / 'template.tpl').write_text(TEMPLATE)
            baseline = root / 'baseline.json'
            args = ['--html', str(root / 'source.html'), '--template', str(root / 'template.tpl'), '--baseline', str(baseline)]
            self.assertEqual(main(args + ['--update-baseline']), 0)
            original = baseline.read_bytes()
            (root / 'source.html').write_text('<h1>Title</h1><article><p>After</p></article>')
            self.assertEqual(main(args), 0)
            self.assertEqual(main(args + ['--fail-on-diff']), 1)
            self.assertEqual(baseline.read_bytes(), original)
            self.assertIn('- body[0#Paragraph]: <p>Before</p>', output.getvalue())
            self.assertEqual(main(args + ['--update-baseline', '--fail-on-diff']), 2)

    def test_error_style(self):
        _, report = make('<p>Text</p>', 'body: //article')
        self.assertIn('Title is required\nAn error has occurred while processing your template', format_result(report))

    def test_title_source_wrapper_is_not_part_of_richtext(self):
        before, _ = make('<p>Body</p>')
        engine = Engine('title: //head/title\nbody: //article', '<html><head><title>Title</title></head><body><article><p>Body</p></article></body></html>').run()
        after = snapshot(engine, TEMPLATE, 'sample')
        self.assertFalse(diff_snapshots(before, after)['modified'])


if __name__ == '__main__':
    unittest.main()
