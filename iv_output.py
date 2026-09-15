"""Local block snapshots and a Telegram-style text diff (not the Telegram engine)."""
from copy import deepcopy
from difflib import SequenceMatcher
from html import escape
import json
from pathlib import Path
import re

from lxml import etree


BLOCK_TYPES = {
    'p': 'Paragraph', 'pre': 'Preformatted', 'hr': 'Divider', 'anchor': 'Anchor',
    'ul': 'List', 'ol': 'List', 'blockquote': 'Blockquote', 'aside': 'Pullquote',
    'figure': 'Media', 'img': 'Image', 'video': 'Video', 'audio': 'Audio',
    'iframe': 'Embed', 'slideshow': 'Slideshow', 'table': 'Table',
    'details': 'Details', 'related': 'RelatedArticles', 'footer': 'Footer',
}
CONTAINERS = {'div', 'article', 'section', 'main', 'header'}
IGNORED = {'script', 'style', 'noscript', 'template'}
SEMANTIC_ATTRS = {'href', 'src', 'srcset', 'alt', 'title', 'data-language', 'name',
                  'width', 'height', 'colspan', 'rowspan', 'align', 'valign',
                  'start', 'reversed', 'type', 'open', 'dir', 'poster', 'controls',
                  'loop', 'autoplay', 'muted', 'optional', 'id'}


def text_content(node):
    if isinstance(node, etree._Element):
        return ''.join(node.itertext())
    return '' if node is None else str(node)


def content_copy(node):
    """Exclude non-article content without changing the source tree or its tails."""
    root = deepcopy(node)
    for child in list(root.iter()):
        if child.tag in IGNORED:
            if child is root:
                root.clear()
            else:
                child.drop_tree()
    return root


def page_direction(engine):
    body = engine.properties.get('body')
    return 'rtl' if engine.doc.get('dir') == 'rtl' or (
        isinstance(body, etree._Element) and body.get('dir') == 'rtl'
    ) else 'ltr'


def canonical_html(node):
    """Preserve content and semantic attributes; discard site styling and scripts."""
    if not isinstance(node, etree._Element):
        return escape(text_content(node), quote=False)
    if not isinstance(node.tag, str) or node.tag in IGNORED:
        return ''
    tag = node.tag
    attrs = {key: value for key, value in node.attrib.items() if key in SEMANTIC_ATTRS}
    if tag == 'pre':
        # Common WordPress markup: an explicit source hint, not inferred from code text.
        if not attrs.get('data-language'):
            for candidate in [node, *node.xpath('./code')]:
                hints = [c[9:] for c in candidate.get('class', '').split() if c.startswith('language-') and len(c) > 9]
                if hints:
                    attrs['data-language'] = hints[0]
                    break
        clone = deepcopy(node)
        for br in clone.xpath('.//br'):
            br.tail = '\n' + (br.tail or '')
            br.drop_tag()
        # Keep indentation and blank lines. Never collapse whitespace in code.
        inner = escape(text_content(clone), quote=False).replace('\r\n', '\n').replace('\r', '\n').replace('\n', ' <br/>')
    else:
        inner = escape(re.sub(r'\s+', ' ', node.text or ''), quote=False)
        for child in node:
            inner += canonical_html(child)
            inner += escape(re.sub(r'\s+', ' ', child.tail or ''), quote=False)
    rendered_attrs = ''.join(f' {key}="{escape(value, quote=True)}"' for key, value in sorted(attrs.items()))
    if tag in {'img', 'hr', 'br', 'source', 'anchor', 'pic'}:
        return f'<{tag}{rendered_attrs}/>'
    return f'<{tag}{rendered_attrs}>{inner}</{tag}>'


def snapshot(engine, template, page_key):
    body = engine.properties.get('body')
    blocks = []
    if isinstance(body, etree._Element):
        body = content_copy(body)
        levels = [int(n.tag[1]) for n in body.iter() if isinstance(n.tag, str) and re.fullmatch(r'h[1-4]', n.tag)]
        top_heading = min(levels, default=1)

        def walk(container, direction=None):
            inline = escape(re.sub(r'\s+', ' ', container.text or ''), quote=False)

            def flush():
                nonlocal inline
                if inline.strip():
                    attr = f' dir="{direction}"' if direction else ''
                    blocks.append({'type': 'Paragraph', 'html': '<p' + attr + '>' + inline.strip() + '</p>'})
                inline = ''

            for node in container:
                tag = node.tag
                if isinstance(tag, str) and tag not in IGNORED:
                    if tag in CONTAINERS:
                        flush()
                        child_direction = node.get('dir', '').lower()
                        walk(node, child_direction if child_direction in {'ltr', 'rtl', 'auto'} else direction)
                    elif tag in BLOCK_TYPES or re.fullmatch(r'h[1-6]', tag):
                        flush()
                        if tag != 'p' or text_content(node).strip() or node.xpath('.//img | .//video | .//iframe | .//br'):
                            kind = BLOCK_TYPES.get(tag)
                            if kind is None:
                                kind = 'Header' if int(tag[1]) == top_heading else 'Subheader'
                            if direction and node.get('dir', '').lower() not in {'ltr', 'rtl', 'auto'}:
                                node.set('dir', direction)
                            blocks.append({'type': kind, 'html': canonical_html(node)})
                    else:
                        inline += canonical_html(node)
                inline += escape(re.sub(r'\s+', ' ', node.tail or ''), quote=False)
            flush()

        walk(body)
    title = engine.properties.get('title')
    if isinstance(title, etree._Element):
        wrapper = content_copy(title)
        wrapper.tag = 'div'
        wrapper.attrib.clear()
        title_markup = canonical_html(wrapper)[5:-6].strip()
    else:
        title_markup = canonical_html(title).strip()
    return {'schema': 1, 'engine': 'local-iv-blocks-v1', 'page_key': page_key,
            'properties': {'title': title_markup, 'author': re.sub(r'\s+', ' ', text_content(engine.properties.get('author'))).strip(),
                           'dir': page_direction(engine)},
            'body': blocks, 'rules': template.splitlines()}


def load_snapshot(path, page_key):
    value = json.loads(Path(path).read_text(encoding='utf-8-sig'))
    valid = (isinstance(value, dict) and value.get('schema') == 1 and value.get('engine') == 'local-iv-blocks-v1'
             and value.get('page_key') == page_key and isinstance(value.get('properties'), dict)
             and isinstance(value.get('body'), list) and isinstance(value.get('rules'), list))
    if not valid:
        raise ValueError('Baseline schema, local engine version or page identity does not match')
    if (not all(isinstance(k, str) and isinstance(v, str) for k, v in value['properties'].items())
            or not all(isinstance(b, dict) and isinstance(b.get('type'), str) and isinstance(b.get('html'), str) for b in value['body'])
            or not all(isinstance(line, str) for line in value['rules'])):
        raise ValueError('Invalid baseline contents')
    return value


def diff_snapshots(old, new):
    preview_lines, rule_lines = [], []
    for key in sorted(old['properties'].keys() | new['properties'].keys()):
        before, after = old['properties'].get(key), new['properties'].get(key)
        if before != after:
            if before is not None:
                preview_lines.append(f'- {key}: {before}')
            if after is not None:
                preview_lines.append(f'+ {key}: {after}')
    before = [(b['type'], b['html']) for b in old['body']]
    after = [(b['type'], b['html']) for b in new['body']]
    for action, i, j, k, l in SequenceMatcher(a=before, b=after, autojunk=False).get_opcodes():
        if action == 'equal':
            continue
        for n in range(i, j):
            kind, markup = before[n]
            preview_lines.append(f'- body[{n}#{kind}]: {markup}')
        for n in range(k, l):
            kind, markup = after[n]
            preview_lines.append(f'+ body[{n}#{kind}]: {markup}')
    for action, i, j, k, l in SequenceMatcher(a=old['rules'], b=new['rules'], autojunk=False).get_opcodes():
        if action != 'equal':
            rule_lines.extend(f'- [{n}] {old["rules"][n]}' for n in range(i, j))
            rule_lines.extend(f'+ [{n}] {new["rules"][n]}' for n in range(k, l))
    return {'modified': bool(preview_lines), 'rules_modified': bool(rule_lines),
            'preview_diff': preview_lines, 'rules_diff': rule_lines}


def apply_baseline(current, report, path=None, update=False):
    """An update is explicit and never accepts failed checks."""
    if update and not path:
        raise ValueError('--update-baseline requires a baseline path')
    if not path:
        return {'status': 'not_compared'}
    path = Path(path)
    if not report['ok']:
        return {'status': 'failed', 'baseline_updated': False}
    if path.exists():
        old = load_snapshot(path, current['page_key'])
        comparison = diff_snapshots(old, current)
    elif not update:
        raise ValueError(f'Baseline missing: {path}; use --update-baseline to create it')
    else:
        comparison = {'modified': False, 'rules_modified': False, 'preview_diff': [], 'rules_diff': []}
    comparison['status'] = 'modified' if comparison['modified'] else 'not_modified'
    if update:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(current, ensure_ascii=False, indent=2), encoding='utf-8')
        comparison['baseline_updated'] = True
        comparison['status'] = 'baseline_saved'
    return comparison


def format_result(report, comparison=None):
    lines = ['Local Instant View check (not the Telegram engine)']
    if not report['ok']:
        lines.extend(report['errors'])
        lines.append('An error has occurred while processing your template')
    else:
        comparison = comparison or {'status': 'not_compared'}
        status = comparison['status']
        if comparison.get('modified'):
            lines.extend(['Instant View was modified', '------------------------'])
        elif status == 'not_modified':
            lines.append('Instant View was not modified')
        if comparison.get('preview_diff'):
            lines.append('Preview diff:')
            lines.extend(comparison['preview_diff'])
        if comparison.get('rules_diff'):
            lines.append('Rules diff:')
            lines.extend(comparison['rules_diff'])
        lines.append('Instant View successfully generated' + (', but was modified' if comparison.get('modified') else ''))
        if status == 'not_compared':
            lines.append('No baseline: changes have not been compared')
        if comparison.get('baseline_updated'):
            lines.append('Local baseline saved')
    lines.extend('Warning: ' + message for message in report.get('warnings', []))
    return '\n'.join(lines)


def format_error(error):
    return f'Local Instant View check (not the Telegram engine)\n{error}\nAn error has occurred while processing your template'
