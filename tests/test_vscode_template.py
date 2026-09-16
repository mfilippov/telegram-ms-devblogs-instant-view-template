from pathlib import Path
import unittest

from iv_test import Engine, node_text


TEMPLATE = (Path(__file__).resolve().parents[1] / 'vscode.tpl').read_text(encoding='utf-8')


class VSCodeTemplateTests(unittest.TestCase):
    def test_release_notes_preserve_content_and_remove_controls(self):
        source = '''<nav>Excluded navigation</nav><div class="release-notes">
          <aside>Excluded sidebar</aside><main class="docs-main-content body">
          <h1>Lorem ipsum</h1><p>Dolor <strong>sit</strong> amet.</p>
          <h2>Ipsum</h2><p><span class="setting-dropdown">
            <span class="setting-link-main">lorem.ipsum</span>
            <button><svg></svg>Excluded button</button>
            <span class="setting-dropdown-menu">Excluded menu</span>
          </span></p><pre><code>Lorem\n  ipsum</code></pre>
          <p>Dolor<img src="/assets/lorem.png" alt="Ipsum">sit</p>
          <p><a href="/assets/ipsum.png"><img src="/assets/ipsum.png"></a></p>
          <p><video src="/assets/lorem.mp4" controls></video></p>
          <p><a href="/updates">Lorem ipsum</a></p>
          <a id="scroll-to-top">Excluded navigation</a>
          <div class="feedback">Excluded feedback</div>
          </main></div><footer>Excluded footer</footer>'''
        engine = Engine(TEMPLATE, source).run()
        report = engine.report({'title': 'Lorem ipsum', 'images': 2, 'videos': 1, 'code_blocks': 1})
        self.assertTrue(report['ok'], report['errors'])
        body = engine.properties['body']
        self.assertNotIn('Excluded', node_text(body))
        self.assertIn('lorem.ipsum', node_text(body))
        self.assertIn('Dolorsit', node_text(body))
        self.assertEqual(body.xpath('.//pre/code/text()'), ['Lorem\n  ipsum'])
        self.assertEqual(len(body.xpath('./img | ./video')), 3)
        self.assertFalse(body.xpath('.//h1 | .//button | .//svg | .//p//img | .//p//video'))
        self.assertEqual(body.xpath('.//a[@href="/updates"]/text()'), ['Lorem ipsum'])

    def test_non_release_pages_are_not_accepted(self):
        for source in (
            '<main class="docs-main-content"><h1>Lorem</h1><p>Ipsum</p></main>',
            '<div class="release-notes"><main class="docs-main-content"><p>Lorem</p></main></div>',
        ):
            with self.subTest(source=source):
                self.assertIn('Body is required and must be an element', Engine(TEMPLATE, source).run().report()['errors'])


if __name__ == '__main__':
    unittest.main()
