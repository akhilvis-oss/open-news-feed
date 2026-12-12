# Your own sources (plugins)

Most sites have an RSS feed — use `feeds:` in `config.yaml` for those; no code needed.
Plugins are for sources that need a key or don't offer RSS (paid news APIs, a broker's news feed, an internal JSON endpoint).

A plugin is one file here, `sources/<name>.py`, with one function:

```python
def fetch(options: dict) -> list[dict]:
    # options = everything you wrote under this plugin in config.yaml
    return [{"title": "...", "link": "https://...", "ts": 1765500000,   # required (ts = unix seconds)
             "text": "short description", "img": "https://...", "source": "Publisher"}]  # optional
```

Then use it in a category:

```yaml
  - name: Markets
    plugins:
      - plugin: json_api
        url: https://api.example.com/v1/news
        key_env: EXAMPLE_API_KEY
```

Rules of thumb
- **Keys never go in `config.yaml`.** Put them in GitHub secrets and pass them to the job in `.github/workflows/update.yml` (look for "Your plugin keys").
- Return only what the API gives you; don't scrape around paywalls.
- Raise an exception with a clear message if something is wrong — it shows up in the app's ⓘ sources panel.
- Included: `newsapi.py` (NewsAPI.org) and `json_api.py` (any JSON API, configured in YAML).
