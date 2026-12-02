from contextlib import redirect_stdout, redirect_stderr
import io
from http.client import IncompleteRead
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from lxml import html

from iv_test import Engine, TemplateError, main, node_text, preview


ROOT = Path(__file__).resolve().parents[1]
TEMPLATE = (ROOT / 'instant-view.tpl').read_text(encoding='utf-8-sig')
CURRENT_HTML = """
<!doctype html>
<html><head><meta charset="utf-8"><title>Lorem ipsum - Dolor</title>
<meta property="og:title" content="Lorem ipsum"></head><body>
<header><h1>Lorem ipsum</h1></header>
<a data-bi-id="post_page_body_author_top_name" href="/author/example">Dolor sit</a>
<article id="post-1"><div class="entry-content sharepostcontent">
<p>Lorem ipsum dolor.</p><h2>Lorem ipsum</h2>
<p>Lorem <a href="https://example.com/chart.webp"><img src="https://example.com/chart.webp" srcset="https://example.com/chart.webp 800w" alt="Lorem ipsum"></a> ipsum.</p>
<p><img src="data:image/jpeg;base64,AA" data-src="https://example.com/tests.png" alt="Dolor sit"></p>
<pre><code>lorem #ipsum</code></pre><p>Dolor sit amet.</p>
</div><div class="postdetail-author-info">Consectetur adipiscing elit.</div></article>
<article><h3>Consectetur adipiscing elit.</h3></article><footer>Consectetur adipiscing elit.</footer>
</body></html>
"""

HEADING_IMAGE_HTML = """
<!doctype html>
<html><head><meta charset="utf-8"></head><body>
<header><h1>Lorem ipsum</h1></header>
<article><div class="entry-content">
<p>Lorem ipsum dolor.</p>
<h2><strong><img src="https://example.com/dashboard.webp" alt="Lorem ipsum" width="1200" height="675"></strong></h2>
<h2>Lorem <strong>ipsum<img src="https://example.com/second.png" alt="Dolor">dolor</strong> sit</h2>
<p>Sit amet consectetur.</p>
</div></article>
</body></html>
"""
EXPECTED_CURRENT = {'title': 'Lorem ipsum', 'author': 'Dolor sit', 'paragraphs': 4, 'headings': 1, 'images': 2, 'code_blocks': 1, 'videos': 0, 'embeds': 0}


class TemplateTests(unittest.TestCase):
    def current(self, template=TEMPLATE):
        return Engine(template, CURRENT_HTML).run()

    def test_current_template_preserves_content_and_excludes_related(self):
        engine = self.current()
        expected = EXPECTED_CURRENT
        report = engine.report(expected)
        self.assertTrue(report['ok'], report['errors'])
        body = engine.properties['body']
        self.assertFalse(body.xpath('.//p//img | .//a//img'))
        self.assertIn('Lorem  ipsum.', node_text(body))
        self.assertIn('Dolor sit amet.', node_text(body))
        self.assertNotIn('Consectetur adipiscing elit.', node_text(body))
        self.assertEqual(body.xpath('.//img/@src'), ['https://example.com/chart.webp', 'https://example.com/tests.png'])

    def test_old_title_rule_reproduces_reported_error(self):
        engine = self.current('title: //article//h1\nbody: //article')
        self.assertIn('Title is required', engine.report()['errors'])

    def test_template_lifts_bold_heading_images_without_losing_text(self):
        engine = Engine(TEMPLATE, HEADING_IMAGE_HTML).run()
        body = engine.properties['body']
        report = engine.report({'images': 2})
        self.assertTrue(report['ok'], report['errors'])
        self.assertFalse(body.xpath('.//h2//img'))
        self.assertEqual(len(body.xpath('./img')), 2)
        self.assertIn('Lorem ipsumdolor sit', node_text(body))
        self.assertIn('Lorem ipsum dolor.', node_text(body))
        self.assertIn('Sit amet consectetur.', node_text(body))

    def test_template_preserves_caption_with_image(self):
        source = '''
            <h1>Title</h1>
            <article><div class="entry-content"><p><figure>
              <a href="https://example.com/image.png">
                <img src="https://example.com/image.png">
              </a>
              <figcaption>Caption</figcaption>
            </figure></p></div></article>
        '''
        engine = Engine(TEMPLATE, source).run()
        report = engine.report()
        self.assertTrue(report['ok'], report['errors'])
        body = engine.properties['body']
        self.assertEqual(len(body.xpath('./figure[img and figcaption]')), 1)
        self.assertFalse(body.xpath('.//p//figure'))

    def test_template_unwraps_table_from_figure(self):
        source = '''
            <h1>Title</h1>
            <article><div class="entry-content"><p>Lorem</p><figure class="wp-block-table">
              <table><tbody><tr><td>Ipsum</td></tr></tbody></table>
            </figure><p>Dolor</p></div></article>
        '''
        engine = Engine(TEMPLATE, source).run()
        report = engine.report()
        self.assertTrue(report['ok'], report['errors'])
        self.assertFalse(report['warnings'], report['warnings'])
        body = engine.properties['body']
        self.assertEqual(len(body.xpath('./table')), 1)
        self.assertFalse(body.xpath('.//figure'))
        self.assertIn('Ipsum', node_text(body))

    def test_template_media_wrappers(self):
        cases = [
            ('p', '<video src="https://example.com/lorem.mp4"></video>', 'video'),
            ('p', '<iframe src="https://example.com/lorem"></iframe>', 'iframe'),
            ('a', '<img src="https://example.com/lorem.png">', 'img'),
            ('h2', '<img src="https://example.com/lorem.png">', 'img'),
            ('h3', '<img src="https://example.com/lorem.png">', 'img'),
            ('p', '<em><img src="https://example.com/lorem.png"></em>', 'img'),
            ('p', '<span><img src="https://example.com/lorem.png"></span>', 'span'),
            ('p', '<span><video src="https://example.com/lorem.mp4"></video></span>', 'span'),
            ('p', '<span><iframe src="https://example.com/lorem"></iframe></span>', 'span'),
            ('p', '<figure><img src="https://example.com/lorem.png"><figcaption>Dolor sit</figcaption></figure>', 'figure'),
        ]
        for wrapper, content, tag in cases:
            with self.subTest(wrapper=wrapper, content=content):
                source = f'<h1>Lorem ipsum</h1><article><div class="entry-content"><{wrapper}>{content}</{wrapper}></div></article>'
                engine = Engine(TEMPLATE, source).run()
                report = engine.report()
                self.assertTrue(report['ok'], report['errors'])
                self.assertEqual(len(engine.properties['body'].xpath('./' + tag)), 1)

    def test_template_preserves_inline_spans_in_paragraph(self):
        source = '<h1>Lorem</h1><article><div class="entry-content"><p>Lorem <span>ipsum</span> dolor.</p></div></article>'
        engine = Engine(TEMPLATE, source).run()
        body = engine.properties['body']
        self.assertTrue(engine.report()['ok'])
        self.assertEqual([node.tag for node in body], ['p'])
        self.assertEqual(node_text(body[0]), 'Lorem ipsum dolor.')
        self.assertEqual(body.xpath('./p/span/text()'), ['ipsum'])

    def test_template_removes_auxiliary_content_and_unresolved_placeholders(self):
        for class_name in ('author-header', 'entry-meta', 'social-icon-bar-mobile', 'postdetail-author-info'):
            with self.subTest(class_name=class_name):
                source = f'''<h1>Lorem ipsum</h1><article><div class="entry-content">
                    <p>Lorem ipsum</p><div class="{class_name}">Dolor sit</div>
                    <img class="emoji" src="https://example.com/lorem.png">
                    <img src="data:image/png;base64,AA"><footer>Dolor sit</footer>
                    </div></article>'''
                engine = Engine(TEMPLATE, source).run()
                body = engine.properties['body']
                self.assertNotIn('Dolor sit', node_text(body))
                self.assertFalse(body.xpath('.//img | .//footer'))

    def test_one_split_leaves_image_in_heading_and_fails_cli(self):
        with tempfile.TemporaryDirectory() as temp, redirect_stdout(io.StringIO()) as output:
            source = Path(temp) / 'source.html'
            source.write_text(HEADING_IMAGE_HTML, encoding='utf-8')
            template = Path(temp) / 'old.tpl'
            template.write_text('title: //h1\n@split_parent: //article//h2//img\nbody: //article')
            code = main(['--template', str(template), '--html', str(source)])
            self.assertEqual(code, 1)
            self.assertIn('Element <img> is not supported in <h2>:', output.getvalue())
            self.assertIn('An error has occurred while processing your template', output.getvalue())

    def test_old_image_rule_reproduces_empty_urls(self):
        engine = self.current('title: //h1\n@set_attrs(src, @data-src, srcset, @data-srcset): //article//img\nbody: //article')
        self.assertIn('Image 1: src and srcset are empty', engine.report()['errors'])

    def test_legacy_author_and_heading(self):
        engine = Engine(TEMPLATE, '<article><h1>Legacy</h1><div class="post-detail-avatar-section"><p>Old Author</p></div><div class="entry-content"><p>Text</p></div></article>').run()
        report = engine.report({'title': 'Legacy', 'author': 'Old Author'})
        self.assertTrue(report['ok'], report['errors'])

    def test_fallbacks_and_empty_heading(self):
        for head, expected in [('<meta property="og:title" content="Metadata">', 'Metadata'), ('<title>Document title</title>', 'Document title')]:
            with self.subTest(expected=expected):
                engine = Engine(TEMPLATE, f'<html><head>{head}</head><body><h1> </h1><article><div class="entry-content"><p>Text</p></div></article></body></html>').run()
                self.assertEqual(engine.report()['title'], expected)

    def test_conditions_skip_body_but_not_title(self):
        engine = Engine(TEMPLATE, '<html><head><title>Not an article</title></head><body><p>Home</p></body></html>').run()
        report = engine.report()
        self.assertEqual(report['title'], 'Not an article')
        self.assertIn('Body is required and must be an element', report['errors'])
        self.assertTrue(any(row.get('skipped') for row in engine.trace))

    def test_condition_or_and_and_reset(self):
        template = '?exists: //missing\n?exists: //article\n!not_exists: //aside\ntitle: //h1\n?false\nauthor: //h1\n?true\nbody: //article'
        engine = Engine(template, '<h1>Title</h1><article>Body</article>').run()
        self.assertTrue(engine.report()['ok'])
        self.assertNotIn('author', engine.properties)

    def test_split_preserves_text_sibling_order_and_outer_tail(self):
        engine = Engine('@split_parent: //p/img\nbody: //article\ntitle: //h1', '<h1>T</h1><article><p class="text">before <b>bold</b> left<img src="a.png"> middle <i>italic</i> right<img src="b.png"> end</p>outer</article>').run()
        body = engine.properties['body']
        self.assertEqual([el.tag for el in body], ['p', 'img', 'p', 'img', 'p'])
        self.assertEqual(node_text(body), 'before bold left middle italic right endouter')
        self.assertEqual(body.xpath('./p/@class'), ['text', 'text', 'text'])

    def test_remove_preserves_tail(self):
        engine = Engine('@remove: //span\ntitle: //h1\nbody: //article', '<h1>T</h1><article><p>before<span>remove me</span>after</p></article>').run()
        self.assertEqual(node_text(engine.properties['body']), 'beforeafter')

    def test_remove_can_target_new_split_parent(self):
        engine = Engine('@split_parent: //p/img\n@remove: //p\ntitle: //h1\nbody: //article', '<h1>T</h1><article><p>before<img src="a.png">after</p>end</article>').run()
        body = engine.properties['body']
        self.assertEqual(body.xpath('.//img/@src'), ['a.png'])
        self.assertEqual(node_text(body), 'end')

    def test_empty_lazy_attribute_keeps_src_and_independent_srcset(self):
        engine = Engine(TEMPLATE, '<h1>T</h1><article><div class="entry-content"><p><img src="fallback.png" data-src=" " data-srcset="large.png 1200w"></p></div></article>').run()
        image = engine.properties['body'].xpath('.//img')[0]
        self.assertEqual(image.get('src'), 'fallback.png')
        self.assertEqual(image.get('srcset'), 'large.png 1200w')

    def test_quotes_comments_and_continuations(self):
        template = 'title: //h1 # comment\n@set_attr(src, "https://example.com/a,b#c"): \\\n //img\nbody: //article'
        engine = Engine(template, '<h1>T</h1><article><img></article>').run()
        self.assertEqual(engine.properties['body'].xpath('.//img/@src'), ['https://example.com/a,b#c'])

    def test_property_overrides_and_null(self):
        engine = Engine('title: //h1\ntitle: //h2\ntitle!: //h3\ntitle!: //missing\nauthor: //h1\nauthor!!: null\nbody: //article', '<h1>First</h1><h2>Second</h2><h3>Third</h3><article>Text</article>').run()
        self.assertEqual(engine.report()['title'], 'Third')
        self.assertEqual(engine.report()['author'], '')

    def test_property_fallback_after_reset(self):
        for reset in ('null', '//missing'):
            with self.subTest(reset=reset):
                template = f'title: //h1\ntitle!!: {reset}\ntitle: //h2\nbody: //article'
                engine = Engine(template, '<h1>Lorem</h1><h2>Ipsum</h2><article>Dolor</article>').run()
                self.assertEqual(engine.report()['title'], 'Ipsum')
                self.assertTrue(engine.report()['ok'])

    def test_unknown_commands_fail_even_in_skipped_group(self):
        with self.assertRaisesRegex(TemplateError, 'Line 2: unsupported'):
            Engine('?false\n@magic: //article', '<article/>')

    def test_bad_xpath_reports_line(self):
        with self.assertRaisesRegex(TemplateError, 'Line 1'):
            Engine('title: //h1[', '<h1>T</h1>').run()

    def test_preview_drops_active_content(self):
        engine = Engine('title: //h1\nbody: //article', '<h1>&lt;script&gt;</h1><article onclick="bad()"><script>bad()</script><iframe src="https://example.com"></iframe><p>Text<a href="javascript:bad()">link</a><img src="/image.png" onerror="bad()"></p></article>').run()
        doc = html.fromstring(preview(engine, engine.report(), 'https://example.com/post'))
        self.assertFalse(doc.xpath('//script | //iframe | //@onclick | //@onerror'))
        self.assertEqual(doc.xpath('//img/@src'), ['https://example.com/image.png'])
        self.assertFalse(doc.xpath('//a/@href'))
        self.assertTrue(doc.xpath('//meta[@http-equiv="Content-Security-Policy"]'))

    def test_title_requires_visible_content(self):
        for tag in ('script', 'style', 'noscript', 'template'):
            with self.subTest(tag=tag):
                source = f'<h1><{tag}>Lorem</{tag}></h1><article>Ipsum</article>'
                engine = Engine('title: //h1\nbody: //article', source).run()
                self.assertIn('Title is required', engine.report()['errors'])
                self.assertEqual(engine.report()['title'], '')
                source = source.replace('</h1>', 'Ipsum</h1>')
                self.assertEqual(Engine('title: //h1\nbody: //article', source).run().report()['title'], 'Ipsum')

    def test_cli_handles_incomplete_download(self):
        with patch('iv_test.urlopen') as fetch, redirect_stderr(io.StringIO()) as output:
            response = fetch.return_value.__enter__.return_value
            response.headers.get_content_type.return_value = 'text/html'
            response.read.side_effect = IncompleteRead(b'Lorem', 100)
            self.assertEqual(main(['--url', 'https://example.com/lorem']), 2)
            self.assertIn('An error has occurred', output.getvalue())

    def test_preview_preserves_and_resolves_safe_srcset_candidates(self):
        for srcset, expected in [
            ('https://example.com/ipsum.png 1200w', 'https://example.com/ipsum.png 1200w'),
            ('/lorem.png 1x, ipsum.png 2x', 'https://example.com/lorem.png 1x, https://example.com/blog/ipsum.png 2x'),
            ('javascript:bad() 1x, data:image/png;base64,AA 2x, /safe.png 3x', 'https://example.com/safe.png 3x'),
            ('/lorem,ipsum.png 1200w', 'https://example.com/lorem,ipsum.png 1200w'),
            ('javascript:bad() 1x', ''),
        ]:
            with self.subTest(srcset=srcset):
                source = f'<h1>Lorem</h1><article><img srcset="{srcset}"></article>'
                engine = Engine('title: //h1\nbody: //article', source).run()
                doc = html.fromstring(preview(engine, engine.report(), 'https://example.com/blog/post'))
                self.assertEqual(doc.xpath('//img')[0].get('srcset', ''), expected)
                self.assertEqual(engine.properties['body'].xpath('.//img/@srcset'), [srcset])

    def test_title_rejects_media_with_current_template(self):
        source = '<header><h1>Lorem<img src="https://example.com/ipsum.png"></h1></header><article><div class="entry-content"><p>Ipsum</p></div></article>'
        report = Engine(TEMPLATE, source).run().report()
        self.assertFalse(report['ok'])
        self.assertTrue(any('Title: Element <img> is not supported' in error for error in report['errors']))

    def test_title_richtext_validation_is_independent_of_source_tag(self):
        for tag in ('h2', 'div'):
            with self.subTest(tag=tag):
                template = f'title: //{tag}\nbody: //article'
                source = f'<{tag}>Lorem<strong><img src="ipsum.png"></strong></{tag}><article>Ipsum</article>'
                self.assertFalse(Engine(template, source).run().report()['ok'])
                source = f'<{tag}>Lorem<strong>ipsum</strong><pic src="ipsum.png" width="16" height="16"></pic></{tag}><article>Ipsum</article>'
                self.assertTrue(Engine(template, source).run().report()['ok'])

    def test_preview_preserves_safe_content_and_sanitizes_unwrapped_children(self):
        source = '<h1>Lorem</h1><article><p>Lorem <mark>ipsum</mark> dolor.</p><details open><summary>Sit</summary><p>Amet</p></details><section><a href="javascript:bad()" onclick="bad()">Consectetur</a></section></article>'
        engine = Engine('title: //h1\nbody: //article', source).run()
        doc = html.fromstring(preview(engine, engine.report()))
        content = doc.xpath('//body/div')[0]
        self.assertEqual(node_text(content), 'Lorem ipsum dolor.SitAmetConsectetur')
        self.assertTrue(content.xpath('.//mark'))
        self.assertTrue(content.xpath('.//details[@open]/summary'))
        self.assertFalse(content.xpath('.//@onclick | .//a/@href'))

    def test_ignored_content_does_not_make_body_nonempty(self):
        for tag in ('script', 'style', 'noscript', 'template'):
            with self.subTest(tag=tag):
                source = f'<h1>Lorem</h1><article><{tag}>Ipsum<img src="lorem.png"></{tag}></article>'
                engine = Engine('title: //h1\nbody: //article', source).run()
                self.assertIn('Body is empty', engine.report()['errors'])
                self.assertTrue(engine.properties['body'].xpath('./' + tag))
                engine = Engine('title: //h1\nbody: //article', source.replace('</article>', 'Dolor</article>')).run()
                self.assertTrue(engine.report()['ok'])

    def test_cli_outputs_and_exit_codes(self):
        with tempfile.TemporaryDirectory() as temp, redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
            output = Path(temp)
            source = output / 'source.html'
            source.write_text(CURRENT_HTML, encoding='utf-8')
            args = ['--template', str(ROOT / 'instant-view.tpl'), '--html', str(source)]
            expected_path = output / 'expected.json'
            expected_path.write_text(json.dumps(EXPECTED_CURRENT), encoding='utf-8')
            self.assertEqual(main(args + ['--expect', str(expected_path), '--json', str(output / 'report.json'), '--preview', str(output / 'preview.html')]), 0)
            self.assertTrue(json.loads((output / 'report.json').read_text(encoding='utf-8'))['ok'])
            self.assertTrue((output / 'preview.html').exists())
            (output / 'bad.json').write_text('{"images": 99}')
            self.assertEqual(main(args + ['--expect', str(output / 'bad.json')]), 1)
            (output / 'bad.tpl').write_text('@unknown: //article')
            self.assertEqual(main(['--template', str(output / 'bad.tpl'), '--html', str(source)]), 2)


if __name__ == '__main__':
    unittest.main()
