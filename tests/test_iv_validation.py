import unittest

from lxml import html
from iv_validation import validate_structure


class StructureTests(unittest.TestCase):
    def test_media_inside_rich_text_is_rejected_through_wrappers(self):
        for parent in ('h1', 'h2', 'h3', 'h4', 'h5', 'h6', 'p', 'blockquote', 'figcaption', 'caption', 'td', 'th', 'summary', 'footer', 'pre'):
            for child in ('img', 'video', 'audio', 'iframe', 'table', 'figure'):
                with self.subTest(parent=parent, child=child):
                    # Build nodes directly so HTML parser repair cannot change the test.
                    root = html.Element('article')
                    container = html.Element(parent)
                    wrapper = html.Element('strong')
                    wrapper.append(html.Element(child))
                    container.append(wrapper)
                    root.append(container)
                    errors, _ = validate_structure(root)
                    self.assertTrue(any(f'Element <{child}> is not supported in <{parent}>' in e for e in errors), errors)

    def test_allowed_media_and_inline_icon(self):
        root = html.fromstring('<article><img src="a.png"><ul><li><img src="b.png"></li></ul><figure><img src="c.png"><figcaption>Caption <pic src="icon.png"></pic></figcaption></figure><p><pic src="icon.png"></pic></p></article>')
        self.assertEqual(validate_structure(root), ([], []))

    def test_does_not_report_descendants_of_an_invalid_media_twice(self):
        root = html.Element('article')
        paragraph = html.Element('p')
        figure = html.Element('figure')
        figure.append(html.Element('img', src='a.png'))
        paragraph.append(figure)
        root.append(paragraph)
        errors, _ = validate_structure(root)
        self.assertEqual(len(errors), 1)
        self.assertIn('Element <figure>', errors[0])

    def test_textual_blocks_warn_instead_of_guessing_simplify_behavior(self):
        root = html.fromstring('<article><blockquote><pre>code</pre></blockquote></article>')
        errors, warnings = validate_structure(root)
        self.assertFalse(errors)
        self.assertIn('text normalization', warnings[0])

    def test_table_inside_figure_is_rejected(self):
        root = html.fromstring('<article><figure><table><tr><td>Lorem</td></tr></table></figure></article>')
        errors, _ = validate_structure(root)
        self.assertEqual(len(errors), 1)
        self.assertIn('Element <table> is not supported in <figure>', errors[0])

    def test_caption_without_image_warns(self):
        errors, warnings = validate_structure(html.fromstring('<article><figure><figcaption>Orphan</figcaption></figure></article>'))
        self.assertFalse(errors)
        self.assertIn('caption was separated', warnings[0])


if __name__ == '__main__':
    unittest.main()
