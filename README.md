# Open News Feed

![Open News Feed on a phone: story cards with AI summaries, the sources panel, and light mode](.github/screenshots/banner.png)

**Your own news app, from the sources you choose.** Short AI-summary cards, one story per screen, refreshed every hour. It runs free on GitHub + Cloudflare. No server to manage and no laptop left on.

- 📰 **Any source.** RSS feeds, Google News searches, email newsletters, X accounts, or any API through a small Python plugin (free or paid, with your own keys).
- 🤖 **Optional AI summaries** written from the full article, with built-in fact checks (see [How the summaries stay accurate](#how-the-summaries-stay-accurate)).
- 📱 **Works like an app.** Add it to your home screen. Unread stories come first, with bookmarks, sharing and offline reading.
- 🔒 **Private if you want.** One switch in Cloudflare limits it to the email addresses you list.
- 🧹 **Junk filters.** Block sources or headline words, filter a feed by keywords, and drop old stories that are re-posted with a fresh date.

There's no central service and no account with us: you run your own copy on your own free accounts.

```
GitHub Actions (hourly)                         Cloudflare Worker (free)
  reads your sources ─► summarises (optional) ─►  stores the latest feed ─► your phone
  config.yaml + sources/                          serves the app, optional sign-in (Access)
```

<sub>Screenshots use sample stories and made-up source names.</sub>

| Story cards | Sources panel (ⓘ) | Light mode |
|---|---|---|
| <img src=".github/screenshots/feed-dark.png" width="240" alt="Dark mode story card with an AI summary"> | <img src=".github/screenshots/sources.png" width="240" alt="Sources panel showing which feeds are working"> | <img src=".github/screenshots/feed-light.png" width="240" alt="Light mode story card"> |

---

## Set up your own copy (about 20 minutes)

> 🧭 **Easiest: use the [setup wizard](https://akhilvis-oss.github.io/open-news-feed/).** It walks you through every step with ready-made links, and builds your `config.yaml` from a list of popular sources. Prefer reading? The same steps are below.
>
> 🤖 **Using a coding agent** (Claude Code, Codex, Cursor…)? Ask it to *"set up my own copy of akhilvis-oss/open-news-feed"*. It follows [AGENTS.md](AGENTS.md), and you type your keys straight into GitHub, never into the chat.

### 1. Copy this repository
Click **Use this template → Create a new repository**.
- **Public or private both work.** The news itself is never saved in the repository; it goes only to your Cloudflare account. Your keys live in GitHub *secrets*, which are never visible.
- Public repos get unlimited free GitHub Actions minutes. Private ones get 2,000 minutes a month, and the hourly job uses roughly 750–1,000.

### 2. Cloudflare
1. Create a free account at **dash.cloudflare.com**. Open **Workers & Pages** and pick a *workers.dev subdomain* if asked, e.g. `jane`.
   Your app will live at `https://<repo-name>.jane.workers.dev`: it's named after your repository.
2. Create a token: profile icon → **Profile → API Tokens → Create Token**.
   1. Next to **Edit Cloudflare Workers**, click **Use template**.
   2. Set *Account Resources* to your account and *Zone Resources* to **All zones**.
   3. Click **Create**, then copy the token.
3. Copy your **Account ID**. It's in the right-hand column of **Workers & Pages**.

### 3. Connect GitHub to Cloudflare
In your new repo, go to **Settings → Secrets and variables → Actions → New repository secret** and add:

| Secret | Value |
|---|---|
| `CLOUDFLARE_API_TOKEN` | the token from step 2 |
| `CLOUDFLARE_ACCOUNT_ID` | the account ID |

Then open the **Actions** tab (enable workflows if asked):
1. **Publish app → Run workflow**, and wait for the green tick.
2. **Update news → Run workflow**, and wait again.

Open your app link. You should see news.

### 4. Pick your sources
Edit `config.yaml` on GitHub: click the pencil, edit, then **Commit changes**. Saving starts a refresh. See [Sources](#sources) below.

### 5. Optional extras
- **AI summaries:** [Anthropic key](#ai-summaries-optional).
- **Make it private:** [Cloudflare Access](#make-it-private-optional).
- **Reliable hourly updates:** [the hourly timer](#reliable-hourly-updates-recommended).
- **Add to your phone:**
  - iPhone: in Safari, tap Share → **Add to Home Screen**.
  - Android: in Chrome, tap ⋮ → **Install app**.

---

## Sources

Each category in `config.yaml` can mix these:

```yaml
categories:
  - name: Markets
    feeds:                                   # RSS / Atom links (most sites have one: search "<site> RSS")
      - https://example.com/markets/rss
      - url: https://example.com/all/rss     # filter one feed by keywords
        only_if: [stocks, shares, ipo]
    topics:                                  # Google News searches
      - search: "site:example.com earnings"
    skip_if: [horoscope, quiz]               # drop headlines containing these words
    x_accounts: [SomeNewsDesk]               # optional, paid X API
    plugins:                                 # anything else: APIs, paid feeds
      - plugin: json_api
        url: https://api.example.com/v1/news
        key_env: EXAMPLE_API_KEY
```

- **Google News region:** `settings.google_news` sets the country and language for `topics:` searches, e.g. `{region: IN, language: en}`.
- **Everywhere:** `block_sources` and `block_words` under `settings` hide cards from a source, or with a phrase in the headline, in every category.
- **Checking sources:** the ⓘ button in the app shows which sources are working. ⚠️ means the link changed or the site blocks automated readers.

### Paid sources and APIs: plugins
A plugin is one Python file in `sources/` with a `fetch(options)` function that returns stories. Two are included:
- `newsapi.py` (NewsAPI.org)
- `json_api.py` (most JSON news APIs, configured entirely in YAML)

See **[sources/README.md](sources/README.md)** to write your own.

Keys always go in GitHub secrets, never in `config.yaml`. Add each one to the "Your plugin keys" list in `.github/workflows/update.yml`.

### Email newsletters (optional)
Stories are split out of newsletters that arrive in a Gmail label. Access is **read-only**: nothing is marked, moved or sent.
1. In Gmail, create a label (e.g. `Newsletters`) and a filter that applies it to your newsletters.
2. Turn on 2-Step Verification, then create an **App password** at myaccount.google.com/apppasswords.
3. Add secrets `NEWS_GMAIL_USER` (the address) and `NEWS_GMAIL_APP_PASSWORD` (16 letters, no spaces).
4. Uncomment the `newsletters:` block in `config.yaml`.

This needs AI summaries switched on. A separate Gmail account just for newsletters is a good idea.

### X (Twitter) accounts (optional, paid)
1. Create an app at developer.x.com, buy credits and add the **Bearer Token** as the secret `X_BEARER_TOKEN`.
2. Add `x_accounts:` to a category.

`x_max_posts_per_run` caps the spend.

---

## AI summaries (optional)

Without AI, cards show each feed's own short description. With AI, each card gets a summary of about 55 words (`summary_words`) written from the full article.

**Option A: API key (simplest).**
1. Create a key at console.anthropic.com and add it as the secret `ANTHROPIC_API_KEY`.
2. Add some credit and set a **monthly spend limit**.

Cost depends on how many sources you have. With the default model it's usually a few dollars a month; `ai_max_per_run` caps it.

**Option B: no stored key (Workload Identity Federation).** GitHub proves to Anthropic which repo is asking, so no key is stored anywhere.
1. In the Anthropic console, create a federation rule for GitHub Actions.
   - Subject pattern: `repo:<owner>@<owner_id>/<repo>@<repo_id>:ref:refs/heads/main`. GitHub includes the numeric IDs. If unsure, run once and read the subject from the console's *authentication history*.
   - Claims: use **plain names**, without IDs: `repository` = `<owner>/<repo>`, `repository_owner` = `<owner>`, `ref` = `refs/heads/main`.
2. Add four repository **variables** (not secrets): `ANTHROPIC_FEDERATION_RULE_ID`, `ANTHROPIC_ORGANIZATION_ID`, `ANTHROPIC_SERVICE_ACCOUNT_ID` and `ANTHROPIC_WORKSPACE_ID`.

### How the summaries stay accurate
- **Source only.** The AI is told to use only facts written in the article, keeping names, numbers, attributions and words like "alleged".
- **Numbers are checked.** Every number in a summary must appear in the article. If one doesn't, it retries once, then falls back to the publisher's own excerpt.
- **No guessing.** If the article can't be read (paywall or blocked), the card keeps the publisher's excerpt.
- **Clean endings.** Summaries end on a full sentence, never mid-word.
- **Clearly labelled.** Each AI-written card says **AI summary**, and **Read full article** is always one tap away.

---

## Make it private (optional)
1. In Cloudflare, open **Workers & Pages → your app (named after your repo) → Settings → Domains & Routes**, and turn on **Cloudflare Access** for the workers.dev address (sometimes shown as **Protect behind Access**).
2. In **Zero Trust**, on the first visit pick a team name and the **Free** plan (up to 50 users).
3. Set up the login:
   - Under **Settings → Authentication**, add the **One-time PIN** login method.
   - In your Access application, set the policy to **Allow → Include → Emails** and list the people who may sign in.
   - Set *Session duration* to e.g. 1 month.
   - If a "Cloudflare account" policy was added automatically, remove it.
4. Test in a private browser window. You should see a sign-in page, not the news.

## Reliable hourly updates (recommended)
GitHub's own scheduled runs often skip hours, so Cloudflare's timer triggers each update instead.
1. Create a token on GitHub: photo → **Settings → Developer settings → Fine-grained tokens → Generate new token**.
   - Give it access only to your news repo.
   - Under *Repository permissions*, set **Actions** to **Read and write**.
2. Add it as the secret `GH_DISPATCH_TOKEN`.
3. Run **Publish app** again.

If the token expires, news still updates every 6 hours from GitHub's backup timer.

---

## Content, copyright and terms: please read
- **You're responsible for your sources.** This tool reads feeds and pages that *you* configure, for your own use. Respect each publisher's terms, and use paid or paywalled sources only under your own subscription and its terms. Plugins should use only what an API returns; don't bypass paywalls.
- **Keep it personal.** Summaries are short, link to the original and are labelled. Don't republish your feed publicly or commercially; that may infringe publishers' rights.
- **News isn't stored in git.** The feed and the summary cache live in your Cloudflare KV and a GitHub Actions cache, never in the repository, so forking the repo doesn't republish anyone's articles. (In a public repo, keep GitHub's default of approving workflow runs from outside contributors.)
- **AI can be wrong.** The checks reduce errors but don't remove them; always open the original for anything that matters. Summaries are not financial, legal or medical advice.

## Good to know
- **Update timing:** news updates about 5 minutes past each hour. While open, the app re-checks every 10 minutes and shows "↑ new stories".
- **Old stories re-posted with a fresh date** are detected from the article page's own date and dropped.
- **"Tap ⟳ to sign in again"** means the Access sign-in expired (private setup only).
- **If a run fails:** open it in the **Actions** tab to see the error.
  - On "Send news" or "Publish", check the two Cloudflare secrets.
  - On "Fetch news", the ⓘ panel shows which source failed.
- **Inactive repos:** GitHub pauses scheduled jobs after 60 days of repo inactivity and emails you a link to re-enable them.

## Contributing
Issues and pull requests are welcome, especially new source plugins, bug reports and setup improvements. Please don't include API keys, personal data or copyrighted article text in issues.

## License
[MIT](LICENSE)
