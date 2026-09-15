"""Local, deliberately limited Instant View template interpreter. See README.md."""
from __future__ import annotations

import argparse
from dataclasses import dataclass
from html import escape
from http.client import HTTPException
import json
from pathlib import Path
import re
import sys
from urllib.parse import urljoin, urlsplit
from urllib.request import Request, urlopen

from lxml import etree, html
from iv_output import apply_baseline, content_copy, format_error, format_result, page_direction, snapshot
from iv_validation import validate_structure


class TemplateError(ValueError):
    pass


def split_outside(text, delimiter):
    """Split outside quotes and parentheses (XPath functions may contain commas)."""
    result, start, depth, quote = [], 0, 0, None
    for i, char in enumerate(text):
        if quote:
            if char == quote:
                quote = None
        elif char in "\"'":
            quote = char
        elif char == '(':
            depth += 1
        elif char == ')':
            depth -= 1
        elif char == delimiter and depth == 0:
            result.append(text[start:i].strip())
            start = i + 1
    result.append(text[start:].strip())
    return result


def node_text(node):
    if isinstance(node, etree._Element):
        return ''.join(node.itertext())
    return str(node)


def has_class(ctx, *names):
    classes = ctx.context_node.get('class', '').split()
    return all(name in classes for name in names)


def split_parent(node):
    parent = node.getparent()
    grandparent = parent.getparent() if parent is not None else None
    if grandparent is None:
        raise TemplateError('@split_parent needs a parent and grandparent')
    # Keep HTML element behavior for later rules (e.g. @remove on the new half).
    after = html.Element(parent.tag, attrib=dict(parent.attrib))
    after.text = node.tail
    node.tail = None
    following = list(parent)[parent.index(node) + 1:]
    for sibling in following:
        after.append(sibling)
    outer_tail = parent.tail
    parent.tail = None
    position = grandparent.index(parent) + 1
    parent.remove(node)
    grandparent.insert(position, node)
    if len(after) or after.text:
        after.tail = outer_tail
        grandparent.insert(position + 1, after)
    else:
        node.tail = outer_tail
    if not len(parent) and not parent.text:
        grandparent.remove(parent)


@dataclass
class Rule:
    line: int
    name: str
    query: str
    args: list[str]


def parse(template):
    rules, pending = [], ''
    for number, raw in enumerate(template.splitlines(), 1):
        # A # inside a quoted XPath value is not a comment.
        raw = split_outside(raw, '#')[0].strip()
        if raw.endswith('\\'):
            pending += raw[:-1] + ' '
            continue
        raw, pending = pending + raw, ''
        if not raw:
            continue
        parts = split_outside(raw, ':')
        head, query = parts[0], ':'.join(parts[1:]).strip()
        match = re.fullmatch(r'(@[a-z_]+)\((.*)\)', head)
        args = split_outside(match[2], ',') if match else []
        name = match[1] if match else head
        supported = {'~version', '?exists', '!exists', '?not_exists', '!not_exists',
                     '?true', '?false', '!true', '!false', '@remove', '@split_parent',
                     '@set_attr', '@set_attrs', '@debug'}
        properties = {'title', 'author', 'body'}
        if name not in supported and name.rstrip('!') not in properties:
            raise TemplateError(f'Line {number}: unsupported rule {head!r}')
        if name in {'@set_attr', '@set_attrs'}:
            if len(args) < 2 or (name == '@set_attrs' and len(args) % 2):
                raise TemplateError(f'Line {number}: invalid attribute arguments')
        elif args:
            raise TemplateError(f'Line {number}: unexpected arguments')
        if name not in {'?true', '?false', '!true', '!false'} and not query:
            raise TemplateError(f'Line {number}: missing expression')
        rules.append(Rule(number, name, query, args))
    if pending:
        raise TemplateError('Unfinished line continuation')
    return rules


class Engine:
    def __init__(self, template, source):
        self.rules = parse(template)
        self.doc = html.document_fromstring(source, parser=html.HTMLParser(remove_comments=True))
        self.properties = {}
        self.trace = []

    def select(self, query, context=None):
        result = (self.doc if context is None else context).xpath(
            query, extensions={(None, 'has-class'): has_class})
        if not isinstance(result, list):
            raise TemplateError('A node-set XPath is required here')
        return result

    def condition(self, rule):
        condition = rule.name[1:]
        if condition in {'true', 'false'}:
            return condition == 'true'
        exists = bool(self.select(rule.query))
        return exists if condition == 'exists' else not exists

    def attribute_value(self, value, node):
        if value.startswith('@'):
            return node.get(value[1:], '')
        if value.startswith('.'):
            matches = self.select(value, node)
            return node_text(matches[0]) if matches else ''
        if value[:1] in {'"', "'"} and value[-1:] == value[:1]:
            return value[1:-1]
        return value

    def run(self):
        active, conditions = True, []
        for rule in self.rules:
            try:
                if rule.name.startswith(('?', '!')):
                    conditions.append((rule.name[0], self.condition(rule)))
                    self.trace.append({'line': rule.line, 'rule': rule.name, 'condition': conditions[-1][1]})
                    continue
                if conditions:
                    positive = [value for sign, value in conditions if sign == '?']
                    if not positive:
                        raise TemplateError('A condition group requires a ? condition')
                    active = any(positive) and all(value for sign, value in conditions if sign == '!')
                    conditions = []
                if not active:
                    self.trace.append({'line': rule.line, 'rule': rule.name, 'skipped': True})
                    continue
                if rule.name == '~version':
                    if json.loads(rule.query) not in {'2.0', '2.1'}:
                        raise TemplateError('Supported versions: 2.0, 2.1')
                    continue
                matches = [] if rule.query == 'null' else self.select(rule.query)
                entry = {'line': rule.line, 'rule': rule.name, 'matches': len(matches)}
                self.trace.append(entry)
                if not rule.name.startswith('@'):
                    key = rule.name.rstrip('!')
                    if rule.name.endswith('!!') or (matches and (rule.name.endswith('!') or self.properties.get(key) is None)):
                        self.properties[key] = matches[0] if matches else None
                    continue
                if rule.name == '@debug':
                    entry['values'] = [node_text(n)[:500] for n in matches]
                    continue
                for node in matches:
                    if not isinstance(node, etree._Element):
                        raise TemplateError(f'{rule.name} currently supports element targets only')
                    if rule.name == '@remove':
                        node.drop_tree()
                    elif rule.name == '@split_parent':
                        split_parent(node)
                    elif rule.name == '@set_attr':
                        node.set(rule.args[0], ''.join(self.attribute_value(v, node) for v in rule.args[1:]))
                    elif rule.name == '@set_attrs':
                        values = [(rule.args[i], self.attribute_value(rule.args[i + 1], node)) for i in range(0, len(rule.args), 2)]
                        for key, value in values:
                            node.set(key, value)
            except (ValueError, etree.Error) as exc:
                raise TemplateError(f'Line {rule.line} ({rule.name}): {exc}') from exc
        if conditions:
            raise TemplateError('Condition group at end of template has no rules')
        return self

    def report(self, expected=None):
        title = self.properties.get('title')
        author = self.properties.get('author')
        body = self.properties.get('body')
        if isinstance(title, etree._Element):
            title = content_copy(title)
        result = {'title': node_text(title).strip() if title is not None else '',
                  'author': node_text(author).strip() if author is not None else '',
                  'counts': {}, 'errors': [], 'warnings': [], 'trace': self.trace}
        if not result['title']:
            result['errors'].append('Title is required')
        if isinstance(title, etree._Element):
            title_content = title
            # The selected element's contents become RichText, regardless of its tag.
            title_content.tag = 'h1'
            errors, warnings = validate_structure(title_content)
            result['errors'].extend('Title: ' + message for message in errors)
            result['warnings'].extend('Title: ' + message for message in warnings)
        if not isinstance(body, etree._Element):
            result['errors'].append('Body is required and must be an element')
        else:
            body = content_copy(body)
            images = body.xpath('.//img')
            result['counts'] = {name: len(body.xpath(query)) for name, query in {
                'paragraphs': './/p[normalize-space(.) != ""]', 'headings': './/*[self::h1 or self::h2 or self::h3 or self::h4 or self::h5 or self::h6]',
                'images': './/img', 'code_blocks': './/pre', 'videos': './/video', 'embeds': './/iframe'}.items()}
            if not node_text(body).strip() and not body.xpath('.//img | .//video | .//iframe | .//audio'):
                result['errors'].append('Body is empty')
            for i, img in enumerate(images, 1):
                if not (img.get('src', '').strip() or img.get('srcset', '').strip()):
                    result['errors'].append(f'Image {i}: src and srcset are empty')
                if img.get('src', '').startswith('data:') and not img.get('srcset', '').strip():
                    result['errors'].append(f'Image {i}: unresolved data URL')
            structural_errors, structural_warnings = validate_structure(body)
            result['errors'].extend(structural_errors)
            result['warnings'].extend(structural_warnings)
            if any('.webp' in img.get('src', '').lower() for img in images):
                result['warnings'].append('WebP images: actual format acceptance must be checked in Telegram')
            if body.xpath('.//iframe | .//video | .//audio'):
                result['warnings'].append('Media loading and embed support are not verified locally')
        for key, value in (expected or {}).items():
            if key in {'title', 'author'}:
                actual = result[key]
            elif key in {'paragraphs', 'headings', 'images', 'code_blocks', 'videos', 'embeds'}:
                actual = result['counts'].get(key)
            else:
                raise TemplateError(f'Unsupported expectation: {key}')
            if actual != value:
                result['errors'].append(f'Expected {key}={value!r}, got {actual!r}')
        result['ok'] = not result['errors']
        return result


def preview_srcset(value, base_url):
    """Resolve HTTP(S) candidates, keeping commas inside URL tokens intact."""
    candidates = []
    while value.strip(' \t\n\r\f,'):
        value = value.lstrip(' \t\n\r\f,')
        match = re.match(r'([^ \t\n\r\f]+)(.*)', value, re.S)
        url, value = match.groups()
        descriptor = ''
        if url.endswith(','):
            url = url.rstrip(',')
        else:
            descriptor, _, value = value.partition(',')
            descriptor = descriptor.strip()
        if descriptor and not re.fullmatch(r'(?:[1-9]\d*w|(?:\d+(?:\.\d+)?|\.\d+)x)', descriptor):
            continue
        url = urljoin(base_url, url)
        if urlsplit(url).scheme in {'http', 'https'}:
            candidates.append(url + (' ' + descriptor if descriptor else ''))
    return ', '.join(candidates)


def preview(engine, report, base_url=''):
    """Create an inert HTML preview: no source scripts, styles, embeds or handlers."""
    body = engine.properties.get('body')
    if not isinstance(body, etree._Element):
        content = '<p>No body selected.</p>'
    else:
        root = content_copy(body)
        root.tag = 'div'
        root.set('dir', page_direction(engine))
        allowed = set('div p span a img h1 h2 h3 h4 h5 h6 pre code kbd samp tt b strong i em u ins s del strike mark blockquote aside ul ol li figure figcaption br hr table caption thead tbody tfoot tr td th sup sub details summary footer cite'.split())
        for node in list(root.iter()):
            if node.tag not in allowed:
                if node is not root:
                    if node.tag in {'iframe', 'object', 'embed', 'svg', 'math', 'video', 'audio'}:
                        node.drop_tree()
                    else:
                        node.drop_tag()
                continue
            for attr in list(node.attrib):
                if attr not in {'href', 'src', 'srcset', 'alt', 'title', 'colspan', 'rowspan', 'dir', 'open'}:
                    del node.attrib[attr]
            if 'srcset' in node.attrib:
                candidates = preview_srcset(node.get('srcset'), base_url)
                if candidates:
                    node.set('srcset', candidates)
                else:
                    del node.attrib['srcset']
            for attr in ('src', 'href'):
                if attr in node.attrib:
                    value = urljoin(base_url, node.get(attr))
                    if urlsplit(value).scheme in {'http', 'https'} or (attr == 'href' and value.startswith('#')):
                        node.set(attr, value)
                    else:
                        del node.attrib[attr]
        content = etree.tostring(root, encoding='unicode', method='html', with_tail=False)
    return ('<!doctype html><html><head><meta charset="utf-8">'
            '<meta http-equiv="Content-Security-Policy" content="default-src \'none\'; img-src https: http:; style-src \'unsafe-inline\'; base-uri \'none\'; form-action \'none\'">'
            '<title>Local Instant View preview</title><style>body{max-width:760px;margin:40px auto;padding:0 20px;font:18px/1.6 system-ui}img{max-width:100%;height:auto}pre{overflow:auto;background:#eee;padding:16px}aside{font-size:14px;color:#666}table{border-collapse:collapse}td,th{border:1px solid #bbb;padding:6px}</style>'
            f'</head><body dir="{page_direction(engine)}"><aside>Local approximation; not Telegram rendering. Embeds are omitted.</aside>'
            f'<h1>{escape(report["title"])}</h1><p>{escape(report["author"])}</p>{content}</body></html>')


def write(path, text):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding='utf-8')


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--template', default='instant-view.tpl')
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument('--html', help='Saved source HTML')
    source.add_argument('--url', help='Fetch public HTML over HTTP(S), without JavaScript')
    parser.add_argument('--save-html', help='Save downloaded bytes for offline reruns')
    parser.add_argument('--base-url', default='', help='Base URL for saved HTML preview links')
    parser.add_argument('--expect', help='JSON file with expected title, author and/or counts')
    parser.add_argument('--json', dest='json_path', help='Write machine-readable result')
    parser.add_argument('--preview', help='Write inert HTML preview')
    parser.add_argument('--trace', action='store_true', help='Show matches and skipped rules')
    parser.add_argument('--format', choices=['telegram', 'summary'], default='telegram')
    parser.add_argument('--baseline', help='Compare with a saved local block snapshot')
    parser.add_argument('--update-baseline', action='store_true', help='Explicitly accept the current successful result')
    parser.add_argument('--fail-on-diff', action='store_true', help='Exit 1 when preview blocks differ from the baseline')
    args = parser.parse_args(argv)
    try:
        if args.update_baseline and not args.baseline:
            raise TemplateError('--update-baseline requires --baseline')
        if args.fail_on_diff and (not args.baseline or args.update_baseline):
            raise TemplateError('--fail-on-diff requires --baseline without --update-baseline')
        if args.save_html and not args.url:
            raise TemplateError('--save-html requires --url')
        base_url = args.base_url
        if args.url:
            if urlsplit(args.url).scheme not in {'http', 'https'}:
                raise TemplateError('--url requires HTTP(S)')
            with urlopen(Request(args.url, headers={'User-Agent': 'Local-IV-Tester/1.0'}), timeout=30) as response:
                if response.headers.get_content_type() != 'text/html':
                    raise TemplateError('Response is not text/html')
                data = response.read()
                base_url = response.url
            if args.save_html:
                target = Path(args.save_html)
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(data)
        else:
            data = Path(args.html).read_bytes()
        template = Path(args.template).read_text(encoding='utf-8-sig')
        engine = Engine(template, data).run()
        expected = json.loads(Path(args.expect).read_text(encoding='utf-8-sig')) if args.expect else None
        if expected is not None and not isinstance(expected, dict):
            raise TemplateError('Expectations must be a JSON object')
        report = engine.report(expected)
        page_key = args.url or args.base_url or str(Path(args.html).resolve())
        report['comparison'] = apply_baseline(snapshot(engine, template, page_key), report, args.baseline, args.update_baseline)
        if args.json_path:
            write(args.json_path, json.dumps(report, ensure_ascii=False, indent=2))
        if args.preview:
            write(args.preview, preview(engine, report, base_url))
        if args.format == 'telegram':
            print(format_result(report, report['comparison']))
        else:
            print('PASS (local checks only)' if report['ok'] else 'FAIL')
            print('Title:', report['title'])
            print('Author:', report['author'])
            print('Counts:', json.dumps(report['counts']))
            print('Comparison:', report['comparison']['status'])
            for key in ('errors', 'warnings'):
                for message in report[key]:
                    print(f'{key.upper()}: {message}')
        if args.trace:
            for entry in report['trace']:
                print(json.dumps(entry, ensure_ascii=False))
        return 1 if not report['ok'] or (args.fail_on_diff and report['comparison'].get('modified')) else 0
    except (OSError, HTTPException, ValueError, etree.Error) as exc:
        print(format_error(exc) if args.format == 'telegram' else f'ERROR: {exc}', file=sys.stderr)
        return 2


if __name__ == '__main__':
    sys.exit(main())
