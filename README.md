# Microsoft DevBlogs Instant View Template

A [Telegram Instant View](https://instantview.telegram.org/) template for Microsoft DevBlogs, with a small local checker to catch extraction and markup errors.

## Use the template

Copy [`instant-view.tpl`](instant-view.tpl) into Telegram's Instant View editor, open an article, and review the generated preview.

## Check a page locally

Install [uv](https://docs.astral.sh/uv/getting-started/installation/), then run from the repository root:

```sh
uv sync --locked
uv run python iv_test.py --url "https://devblogs.microsoft.com/dotnet/dotnet-apphost-improvements/"
```

The checker reports missing content and unsupported nesting, such as an image inside a heading. Add `--trace` to see which rules matched.

**Local checks do not replace Telegram's preview.** The interpreter supports part of the template language and validates some structural rules. It does not reproduce Telegram's full `..after` processing, media handling, or exact diff output. Unsupported commands fail explicitly. See the [Instant View Manual](https://instantview.telegram.org/docs) for the format specification.

## Tests

Fast, offline tests use small synthetic Lorem ipsum examples:

```sh
uv run --offline python -m unittest discover -s tests -v
```

Live checks fetch the URLs in `DEFAULT_PAGES` in [`iv_suite.py`](iv_suite.py) and verify that processing produces no errors:

```sh
uv run python -m unittest discover -s tests/live -v
```

Live checks require network access and use temporary files. The repository contains no downloaded articles or reference article content. Warnings do not fail a check.

## Development

Python 3.10 or later is required; `uv` manages the environment and dependencies. For a fix, add a small synthetic regression test and run the tests above. Add only IDs and URLs for live articles; keep downloaded content and generated reports in the ignored `output/` directory. Include the failing URL, error message, and test results in a bug report or pull request.

For available command-line options, run:

```sh
uv run python iv_test.py --help
uv run python iv_suite.py --help
```

## License

[Apache License 2.0](LICENSE). Downloaded third-party articles and media are not covered by this project's license.
