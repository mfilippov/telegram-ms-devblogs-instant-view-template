"""Conservative structural checks from Instant View's Supported types table.

This checks media in RichText, not every normalization performed by @simplify.
Reference: https://instantview.telegram.org/docs#supported-types
"""
from lxml import etree


RICH_CONTAINERS = frozenset('h1 h2 h3 h4 h5 h6 p pre blockquote aside figcaption caption td th summary footer'.split())
MEDIA_BLOCKS = frozenset('img video audio iframe table figure slideshow details related'.split())


def validate_structure(root):
    errors, warnings = [], []
    for node in root.iter():
        if not isinstance(node.tag, str):
            continue
        if node.tag in MEDIA_BLOCKS:
            # Report the outer incompatible block once, not every descendant image.
            for parent in node.iterancestors():
                if node.tag == 'table' and parent.tag == 'figure':
                    markup = etree.tostring(node, encoding='unicode', with_tail=False)
                    errors.append(f'Element <table> is not supported in <figure>: {markup}')
                    break
                if parent.tag in MEDIA_BLOCKS:
                    break
                if parent.tag in RICH_CONTAINERS:
                    markup = etree.tostring(node, encoding='unicode', with_tail=False)
                    errors.append(f'Element <{node.tag}> is not supported in <{parent.tag}>: {markup}')
                    break
                if parent is root:
                    break
        if node.tag in {'pre', 'ul', 'ol'}:
            for parent in node.iterancestors():
                if parent.tag in RICH_CONTAINERS:
                    warnings.append(f'Block <{node.tag}> inside <{parent.tag}>: text normalization by Telegram @simplify is not emulated')
                    break
                if parent is root:
                    break
        if node.tag == 'figure' and not node.xpath('.//img | .//video | .//iframe'):
            warnings.append('A <figure> has no image, video or embed; check whether its caption was separated from its media')
    return errors, list(dict.fromkeys(warnings))
