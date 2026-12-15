# llmstxt-gen

Generate an [`llms.txt`](https://llmstxt.org/) file for a website by reading its sitemap or crawling links from its homepage. The tool uses only the Python standard library.

## Requirements

- Python 3.8 or newer

## Install

```powershell
python -m pip install .
```

## Usage

```powershell
llmstxt-gen https://example.com
llmstxt-gen https://example.com --output llms.txt
```

The command also accepts `--name` and `--summary` to set the heading and summary, `--max-pages` to limit the number of pages, and repeatable `--exclude` patterns to skip URL paths. It respects `robots.txt` by default; use `--ignore-robots` to opt out.

Run it directly from a checkout with:

```powershell
python -m llmstxt_gen https://example.com
```

## Tests

```powershell
python -m unittest discover -s tests -v
```

See [CONTRIBUTING.md](CONTRIBUTING.md) for contribution guidance. This project is licensed under the MIT License; see [LICENSE](LICENSE).
