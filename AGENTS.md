# AGENTS.md — instructions for AI coding agents

You are helping a person set up or change **Open News Feed**: a personal news app. GitHub Actions reads their sources every hour (and optionally writes AI summaries); a Cloudflare Worker serves the app and the latest feed. Read this whole file before acting.

## Safety rules (always)

1. **Never see, echo, log, commit or store a secret.** Keys are entered by the person directly into `gh secret set` (see below). If a secret ever appears in the chat, tell the person to revoke and recreate it.
2. **Never put keys in `config.yaml`** or any file. Plugins read keys from environment variables listed in `.github/workflows/update.yml`.
3. **Never commit `docs/feed.json` or `data/`.** The news and summary cache contain publishers' content; they live only in Cloudflare KV and the Actions cache (`.gitignore` covers them).
4. **Ask before anything that costs money or can't be undone:** paid APIs (Anthropic, X, NewsAPI…), deleting repos or Workers, making a repo public.
5. **Don't scrape around paywalls** or add sources the person isn't entitled to use. Paid sources are used under the person's own subscription and its terms.
6. Don't change workflow `permissions:` or the safety checks in `scripts/ai.py` without the person's explicit OK.
7. The person creates accounts and tokens in their own browser. Open the pre-filled links below for them; never ask for their passwords.

## Files

| Path | What it is |
|---|---|
| `config.yaml` | The person's sources and settings. Most changes happen here. |
| `sources/` | Python plugins for APIs and paid feeds. See `sources/README.md`. |
| `scripts/fetch.py` | Reads sources, filters, dedupes, writes `docs/feed.json`. |
| `scripts/ai.py`, `scripts/articles.py` | AI summaries from the full article, with number checks and fallbacks. |
| `scripts/newsletters.py` | Optional Gmail newsletters (read-only IMAP). |
| `worker/index.js`, `wrangler.toml` | The Cloudflare Worker: serves `docs/` and `/feed.json` from KV, plus the hourly timer. |
| `docs/` | The app (single `index.html`, service worker, icons). |
| `.github/workflows/update.yml` | "Update news": hourly fetch, then sends the feed to Cloudflare. |
| `.github/workflows/deploy.yml` | "Publish app": deploys the Worker. |
| `setup/` | The browser setup wizard (not part of the app). |

## First-time setup (do it in this order)

Check the tools first: `gh auth status` (GitHub CLI signed in) and `git`. Python 3.12 is only needed to test locally.

**Ask the person:**
- the repo name (default `my-news`), and public or private. Both are fine: no news or keys are stored in the repo, and public gets unlimited free Actions minutes;
- which topics and sources they want, and their country (for Google News searches);
- whether they want AI summaries (needs an Anthropic API key with a spend limit; a few dollars a month at the default caps);
- the app name for the link (default `my-news`). If they already have a Worker with that name, pick another.

**Steps:**

1. **Copy the template:**
   ```sh
   gh repo create <name> --template akhilvis-oss/open-news-feed --private --clone   # or --public
   cd <name>
   ```
2. **Write `config.yaml`** from what they asked for.
   - Prefer official RSS feeds: find them on the site or by searching "<site> RSS".
   - Use `topics:` with `search: "site:example.com …"` for sites without feeds.
   - Set `settings.google_news.region`.
   - Keep the comments that are there. Validate it:
     `python -c "import yaml;yaml.safe_load(open('config.yaml'))"`.
   - If they chose an app name other than `my-news`, change `name =` in `wrangler.toml`.
   - Commit and push.
3. **Cloudflare (the person does this in the browser):**
   - Account: https://dash.cloudflare.com/sign-up. In **Workers & Pages**, they choose a workers.dev subdomain.
   - API token, pre-filled with the Workers permissions:
     https://dash.cloudflare.com/profile/api-tokens?permissionGroupKeys=%5B%7B%22key%22%3A%22workers_scripts%22%2C%22type%22%3A%22edit%22%7D%2C%7B%22key%22%3A%22workers_kv_storage%22%2C%22type%22%3A%22edit%22%7D%2C%7B%22key%22%3A%22account_settings%22%2C%22type%22%3A%22read%22%7D%5D&accountId=*&zoneId=all&name=News%20app%20deploy
   - If that form is empty: **Create Token → Edit Cloudflare Workers → Use template**.
   - The **Account ID** is in the right-hand column of Workers & Pages.
4. **Secrets.** The person types each value; you only run the command:
   ```sh
   gh secret set CLOUDFLARE_API_TOKEN     # prompts "Paste your secret" — the PERSON pastes it
   gh secret set CLOUDFLARE_ACCOUNT_ID
   ```
   If your environment can't hand an interactive prompt to the person, ask them to run these two commands in their own terminal. Never use `--body` with a real value.
5. **Launch:**
   ```sh
   gh workflow run deploy.yml  && sleep 5 && gh run watch $(gh run list -w deploy.yml -L1 --json databaseId -q '.[0].databaseId')
   gh workflow run update.yml  && sleep 5 && gh run watch $(gh run list -w update.yml -L1 --json databaseId -q '.[0].databaseId')
   ```
   - If Actions are disabled on a new copy, ask the person to enable them in the **Actions** tab.
   - Verify: `curl -s https://<app>.<subdomain>.workers.dev/feed.json | head -c 300` should show stories.
   - Then tell them to add the app to their home screen: iPhone Safari → Share → Add to Home Screen; Android Chrome → ⋮ → Install app.
6. **Optional extras:**
   - **AI summaries:** the person creates a key at https://console.anthropic.com/settings/keys and sets a spend limit. Then run `gh secret set ANTHROPIC_API_KEY`.
   - **Reliable hourly updates:** a GitHub token with Actions read/write on this repo only:
     https://github.com/settings/personal-access-tokens/new?name=news%20hourly%20timer&actions=write&expires_in=366
     Under Repository access they choose **Only select repositories** → this repo. Then run `gh secret set GH_DISPATCH_TOKEN` and `gh workflow run deploy.yml`.
   - **Private app:** Cloudflare Access is dashboard-only. Walk them through README → *Make it private*.
   - **Newsletters:** README → *Email newsletters*. Secrets `NEWS_GMAIL_USER` and `NEWS_GMAIL_APP_PASSWORD`; the person types them.

## Changing things later

- **Sources:** edit `config.yaml`, then validate, commit and push. A push to `config.yaml` triggers a refresh automatically. Check the run with `gh run list -w update.yml -L1`.
- **Test locally before pushing:** `pip install -r requirements.txt && python scripts/fetch.py`, then look at the per-source `OK`/`ERR` lines. Without an API key it skips AI. Don't commit the resulting `docs/feed.json` or `data/`.
- **New paid or API source:** add `sources/<name>.py` with `fetch(options) -> list[dict]` (see `sources/README.md`). Add its key to the env list in `update.yml` as `NAME: ${{ secrets.NAME }}`, and have the person run `gh secret set NAME`.
- **App UI changes:** `docs/index.html`. Bump the cache name in `docs/sw.js` (`news-vN`) so phones pick up the change. Pushing `docs/` runs "Publish app".

## Troubleshooting

| Symptom | Likely cause |
|---|---|
| "Publish app" or "Send news" fails | Wrong or missing `CLOUDFLARE_API_TOKEN` / `CLOUDFLARE_ACCOUNT_ID`, or the token lacks Workers Scripts / KV edit |
| "Update news" says "skipping" | Cloudflare secrets not set yet |
| A source shows ⚠️ in the app's ⓘ panel | The feed link changed, or the site blocks automated readers: find a new feed or remove it |
| No AI summaries | `ANTHROPIC_API_KEY` not set, out of credit, or `ai_summaries: false` |
| Updates only every ~6 hours | `GH_DISPATCH_TOKEN` missing or expired; re-run "Publish app" after setting it |
| Phone shows the old app | Close and reopen it; bump `news-vN` in `docs/sw.js` after UI changes |
