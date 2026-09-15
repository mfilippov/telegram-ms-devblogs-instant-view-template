"""Run a manifest of Instant View examples, offline by default."""
import argparse
from datetime import datetime, timezone
import hashlib
from http.client import HTTPException
import json
from pathlib import Path
import re
import sys
from urllib.parse import urlsplit
from urllib.request import Request, urlopen

from lxml import etree
from iv_test import Engine, TemplateError, parse, preview, write
from iv_output import apply_baseline, format_error, format_result, snapshot


DEFAULT_PAGES = [
    {'id': 'apphost', 'url': 'https://devblogs.microsoft.com/dotnet/dotnet-apphost-improvements/'},
    {'id': 'typescript-48', 'url': 'https://devblogs.microsoft.com/typescript/announcing-typescript-4-8-beta/'},
    {'id': 'git-line-staging', 'url': 'https://devblogs.microsoft.com/visualstudio/git-line-staging-released/'},
    {'id': 'wsl-server', 'url': 'https://devblogs.microsoft.com/commandline/wsl-2-distros-are-now-supported-on-windows-server/'},
    {'id': 'cosmos-query', 'url': 'https://devblogs.microsoft.com/cosmosdb/introducing-a-new-system-function-and-optimized-query-operators/'},
    {'id': 'cmake-debugger', 'url': 'https://devblogs.microsoft.com/cppblog/cmake-debugger-allows-you-to-debug-your-cmake-scripts-and-more/'},
    {'id': 'vcpkg-june-2022', 'url': 'https://devblogs.microsoft.com/cppblog/vcpkg-june-2022-release-is-now-available-force-download-vcpkg-dependencies-documentation-changes-and-more/'},
    {'id': 'agility-sdk', 'url': 'https://devblogs.microsoft.com/directx/agility-sdk-1-602-4/'},
    {'id': 'sharepoint-115', 'url': 'https://devblogs.microsoft.com/microsoft365dev/announcing-sharepoint-framework-1-15-with-updates-for-viva-connections-microsoft-teams-and-sharepoint/'},
    {'id': 'graph-toolkit', 'url': 'https://devblogs.microsoft.com/microsoft365dev/microsoft-graph-toolkit-v3-0-preview-1/'},
    {'id': 'compound-marshaler', 'url': 'https://devblogs.microsoft.com/oldnewthing/20220621-00/?p=106767'},
    {'id': 'building-41', 'url': 'https://devblogs.microsoft.com/oldnewthing/20240402-00/?p=109604'},
    {'id': 'global-lock', 'url': 'https://devblogs.microsoft.com/oldnewthing/20240604-00/?p=109847'},
    {'id': 'pmu-events', 'url': 'https://devblogs.microsoft.com/performance-diagnostics/recording-hardware-performance-pmu-events-with-complete-examples/'},
    {'id': 'pix-2206', 'url': 'https://devblogs.microsoft.com/pix/pix-2206-20/'},
    {'id': 'graph-android', 'url': 'https://devblogs.microsoft.com/surface-duo/microsoft-graph-android/'},
    {'id': 'vs-performance', 'url': 'https://devblogs.microsoft.com/visualstudio/visual-studio-2022-17-5-performance-enhancements/'},
    {'id': 'vs-extensibility', 'url': 'https://devblogs.microsoft.com/visualstudio/visualstudio-extensibility/'},
    {'id': 'test-coverage', 'url': 'https://devblogs.microsoft.com/visualstudio/today-i-will-improve-test-coverage/'},
    {'id': 'cpp-2026', 'url': 'https://devblogs.microsoft.com/cppblog/whats-new-for-c-developers-in-visual-studio-2026-18-7-18-10'},
]


def validate_pages(pages):
    if not isinstance(pages, list) or not pages:
        raise TemplateError('Pages must be a non-empty list')
    seen = set()
    for page in pages:
        if not isinstance(page, dict) or not re.fullmatch(r'[a-z0-9]+(?:-[a-z0-9]+)*', page.get('id', '')):
            raise TemplateError('Each page needs a safe, unique lowercase id')
        if page['id'] in seen:
            raise TemplateError(f'Duplicate page id: {page["id"]}')
        seen.add(page['id'])
        if urlsplit(page.get('url', '')).scheme not in {'http', 'https'}:
            raise TemplateError(f'{page["id"]}: HTTP(S) URL required')
        if not isinstance(page.get('expect', {}), dict):
            raise TemplateError(f'{page["id"]}: expect must be an object')
    return pages


def run_suite(pages, template, cache, refresh=False, preview_dir=None,
              baseline_dir=None, update_baseline=False, fail_on_diff=False, output_format='telegram'):
    # Fail early on unsupported template commands; individual page failures continue.
    parse(template)
    validate_pages(pages)
    if update_baseline and not baseline_dir:
        raise TemplateError('--update-baseline requires --baseline-dir')
    if fail_on_diff and (not baseline_dir or update_baseline):
        raise TemplateError('--fail-on-diff requires --baseline-dir without --update-baseline')
    results = []
    for page in pages:
        item = {'id': page['id'], 'url': page['url'], 'exit_code': 2}
        try:
            path = Path(cache) / (page['id'] + '.html')
            metadata_path = path.with_suffix('.json')
            if refresh:
                with urlopen(Request(page['url'], headers={'User-Agent': 'Local-IV-Tester/1.0'}), timeout=30) as response:
                    if response.headers.get_content_type() != 'text/html':
                        raise TemplateError('Response is not text/html')
                    data = response.read()
                    metadata = {'url': page['url'], 'final_url': response.url,
                                'fetched_at': datetime.now(timezone.utc).isoformat(),
                                'sha256': hashlib.sha256(data).hexdigest()}
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(data)
                write(metadata_path, json.dumps(metadata, indent=2))
            else:
                if not path.exists() or not metadata_path.exists():
                    raise TemplateError('Saved HTML missing; run once with --refresh')
                data = path.read_bytes()
                metadata = json.loads(metadata_path.read_text(encoding='utf-8'))
                if metadata.get('url') != page['url'] or metadata.get('sha256') != hashlib.sha256(data).hexdigest():
                    raise TemplateError('Cached URL or content hash differs; refresh the saved HTML')
            item['source'] = metadata
            engine = Engine(template, data).run()
            item['report'] = engine.report(page.get('expect'))
            baseline = Path(baseline_dir) / (page['id'] + '.json') if baseline_dir else None
            item['report']['comparison'] = apply_baseline(snapshot(engine, template, page['url']), item['report'], baseline, update_baseline)
            item['exit_code'] = 0 if item['report']['ok'] else 1
            if fail_on_diff and item['report']['comparison'].get('modified'):
                item['exit_code'] = 1
            if preview_dir:
                write(Path(preview_dir) / (page['id'] + '.html'), preview(engine, item['report'], metadata['final_url']))
        except (OSError, HTTPException, ValueError, etree.Error) as exc:
            item['exit_code'] = 2
            item['error'] = str(exc)
        results.append(item)
        if output_format == 'telegram':
            print(f'\n{page["url"]}', flush=True)
            print(format_error(item['error']) if 'error' in item else format_result(item['report'], item['report']['comparison']), flush=True)
        else:
            status = {0: 'PASS', 1: 'FAIL', 2: 'ERROR'}[item['exit_code']]
            print(f'{status}: {page["id"]}', flush=True)
            for message in item.get('report', {}).get('errors', []):
                print('  ' + message, flush=True)
            if 'error' in item:
                print('  ' + item['error'], flush=True)
    summary = {key: sum(item['exit_code'] == code for item in results)
               for key, code in [('passed', 0), ('failed', 1), ('errors', 2)]}
    summary['warnings'] = sum(bool(item.get('report', {}).get('warnings')) for item in results)
    summary['modified'] = sum(bool(item.get('report', {}).get('comparison', {}).get('modified')) for item in results)
    return {'scope': 'Local checks, not Telegram rendering or historical Modified status',
            'template_sha256': hashlib.sha256(template.encode('utf-8')).hexdigest(),
            'summary': summary, 'results': results}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--template', default='instant-view.tpl')
    parser.add_argument('--cache', default='output/corpus')
    parser.add_argument('--refresh', action='store_true', help='Download fresh HTML; otherwise strictly offline')
    parser.add_argument('--json', default='output/suite-report.json')
    parser.add_argument('--preview-dir', help='Write a local preview per page')
    parser.add_argument('--format', choices=['telegram', 'summary'], default='telegram', help='Output style (default: telegram)')
    parser.add_argument('--baseline-dir', help='Directory with one local snapshot per page')
    parser.add_argument('--update-baseline', action='store_true', help='Accept successful results; requires --baseline-dir')
    parser.add_argument('--fail-on-diff', action='store_true', help='Exit 1 on preview changes; requires --baseline-dir, excludes --update-baseline')
    args = parser.parse_args(argv)
    try:
        report = run_suite(DEFAULT_PAGES, Path(args.template).read_text(encoding='utf-8-sig'),
                           args.cache, args.refresh, args.preview_dir,
                           args.baseline_dir, args.update_baseline, args.fail_on_diff, args.format)
        write(args.json, json.dumps(report, ensure_ascii=False, indent=2))
        print(json.dumps(report['summary']))
        return max(item['exit_code'] for item in report['results'])
    except (OSError, ValueError, etree.Error) as exc:
        print(format_error(exc) if args.format == 'telegram' else f'ERROR: {exc}', file=sys.stderr)
        return 2


if __name__ == '__main__':
    sys.exit(main())
