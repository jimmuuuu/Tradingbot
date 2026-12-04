# SignalDesk

SignalDesk is a daily US equity research terminal with a Python analysis worker, a responsive candlestick dashboard, and a paper-signal history. The default watchlist starts with **TTWO**, Take-Two Interactive Software.

[Open the dashboard](https://jimmuuuu.github.io/Tradingbot/dashboard/) · [Scheduled checks](https://github.com/jimmuuuu/Tradingbot/actions/workflows/analysis.yml)

The public instance uses the bundled CC0 historical bars and continually refreshes public research sources. The TTWO archive ends November 10, 2017. Current issuer research and historical prices carry their own dates. The worker needs a licensed Massive data connection for current prices and new forward paper signals. SignalDesk has no brokerage connection.

## Run locally

Use Python 3.12 on Linux, macOS, or WSL.

```bash
python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python -m signaldesk analyze --force
python -m signaldesk serve --port 3000
```

Open [http://127.0.0.1:3000](http://127.0.0.1:3000). The server checks for due work every 30 seconds and persists results in `runtime/signaldesk.sqlite`. Keep the process running for local monitoring. The local server binds to loopback by default. Use an authenticated proxy if you expose it beyond your device. The dashboard serves its own chart code, fonts, and icons.

Open **Manage watchlist** to add or remove a ticker, pause it, or choose a frequency from one hour to one day. A paused or removed ticker keeps its history. Its pending outcomes resume when monitoring is re-enabled. The local dashboard saves changes directly to SQLite. `config/watchlist.json` seeds an empty local database. The GitHub workflow applies this file on every run.

To use the included archive without network access, run `python -m signaldesk analyze --offline --force`. An archive contains at most 930 observed sessions for each of AAPL, AMD, EA, MSFT, NVDA, QQQ, SPY, and TTWO. With a connected market data feed, the watchlist accepts other supported US tickers. Up to 20 tickers can be monitored.

## GitHub deployment

1. Fork or push the source to an authorized repository. Keep the main branch name or update the workflow branch filters and the dashboard deployment settings for your default branch.
2. In **Settings → Pages**, select either **Deploy from a branch** with `main` and `/ (root)`, or **GitHub Actions**. For branch publishing, set `dashboard/deployment.json` to your repository and branch. This repository uses branch publishing. The supplied Pages workflow builds archive-only site assets when GitHub Actions is the publishing source.
3. In **Actions → Analyze watchlist**, select **Run workflow** for the first check. GitHub Actions must be enabled and the workflow must have permission to create and update the `agent-state` branch. Only that branch holds run-time records.
4. Use the Pages URL to view the dashboard. The frontend reads the current public snapshot from `agent-state` and polls every 90 seconds while visible. GitHub's CDN can delay a new snapshot by several minutes.

For watchlist changes, edit `config/watchlist.json` in GitHub or connect a fine-grained GitHub token through **Settings** in SignalDesk. Scope the token to this repository. Contents read/write permits edits. Actions write permits the dashboard to request a refresh. The browser keeps the token in memory for the current tab and sends it only to the GitHub API. Access to change the scheduled watchlist follows GitHub repository permissions. Users with read access can view research.

Public repositories expose their branch history and watchlist. For a private state branch, set `public_state` to `false` in `dashboard/deployment.json` for branch hosting. The Actions-based Pages build sets it automatically. A repo-scoped token allows an authorized user to read the private snapshot. GitHub Pages access and repository access are configured separately. [GitHub Pages publishing documentation](https://docs.github.com/en/pages/getting-started-with-github-pages/configuring-a-publishing-source-for-your-github-pages-site)

### Credentials and market data

Use environment variables locally or **Settings → Secrets and variables → Actions** in GitHub. `.env.example` lists the supported names. The application reads variables from the process environment. Keep credentials in your shell environment or secret store.

| Name | GitHub type | Use |
| --- | --- | --- |
| `MASSIVE_API_KEY` | Secret | US daily aggregates and news under a license that permits this application |
| `MASSIVE_EOD_LAG_MINUTES` | Variable | Wait after the official close for the data entitlement to publish its daily bar. Default 120 minutes |
| `MASSIVE_EARNINGS` | Variable | Set to `1` with Benzinga Earnings entitlement for earnings dates, actuals, and analyst consensus |
| `MASSIVE_GUIDANCE` | Variable | Set to `1` with Benzinga Corporate Guidance entitlement |
| `SEC_USER_AGENT` | Variable | An identifying application name and operator contact for SEC fair access |
| `SIGNAL_WEBHOOK_URL` | Secret | Optional HTTPS receiver for confirmed forward paper-pattern alerts |
| `SIGNAL_WEBHOOK_TOKEN` | Secret | Optional bearer credential for the receiver |
| `ALLOW_LICENSED_REDISTRIBUTION` | Variable | Set to `true` for public deployment only with explicit rights to publish prices, coverage, and derived data |

The public workflow withholds the Massive key unless redistribution is explicitly enabled. A private Actions repository or a personal local instance can keep covered data within the licensed audience. Confirm your license covers automated analysis, storage, and display. The Pages build packages only archive data. A public licensed state branch requires a license that covers that branch history and the dashboard display. [Massive market data terms](https://massive.com/legal/market-data-terms-of-service)

A Massive key is optional for public-source research. SignalDesk retrieves TTWO releases and event dates from Take-Two investor relations and SEC filings and filed financial facts by ticker. The BLS, BEA, and Federal Reserve calendars supply upcoming economic announcements. If a government endpoint is unavailable, SignalDesk shows dated source coverage and uses previously verified records where available. The dashboard labels issuer announcements, third-party reporting, and unconfirmed commentary. Analyst estimates and company projections have separate labels. Unknown earnings dates stay blank. [Take-Two investor feeds](https://ir.take2games.com/rss-feeds) · [SEC EDGAR APIs](https://www.sec.gov/search-filings/edgar-application-programming-interfaces) · [BLS release calendar](https://www.bls.gov/schedule/)

### Scheduler and notifications

GitHub Actions schedules checks at minute 17 of every UTC hour. Eligibility uses that hourly window, so a delayed job still analyzes each due ticker when it runs. Checks use an exchange calendar, the configured data lag, and daily bars labeled with their date and currency. A missing recent session or stale feed pauses new forward signals and keeps the most recent available view.

One analysis job updates state at a time. The workflow restores the SQLite database, applies the watchlist, records new work, and commits a consistent backup and JSON snapshot to `agent-state`. A missing or delayed run can catch up via **Run workflow**. A public GitHub repository can have its cron disabled after 60 days of inactivity. Check the **Activity** view for the last check, source failures, and the next eligible time. [GitHub scheduled workflow behavior](https://docs.github.com/en/actions/how-tos/troubleshoot-workflows)

Each confirmed forward signal produces a persistent in-app notification. With a webhook, SignalDesk sends an HTTPS JSON message with `id`, `symbol`, `type`, `session`, and `pattern`. Delivery retries with backoff and a stable `Idempotency-Key`. A receiver can deduplicate retried deliveries using that key. Historical replay signals never enter the webhook queue.

## How the analysis works

- **Daily indicators.** The technical engine calculates EMA 9 and 20, SMA 50 and 200, Wilder RSI 14 and ATR 14, MACD 12/26/9, and volume relative to the preceding 20 sessions. Annualized volatility uses the standard deviation of 20 daily log returns. Support and resistance use the preceding 20 session lows and highs. Swing structure uses confirmed two-bar pivots.
- **Pattern confirmation.** Breakouts, breakdowns, and trend pullbacks are recorded with a technical level and evidence. Confirmation requires two of three groups to agree across trend, momentum, and price structure, enough relative volume, and an assessment that supports the direction. Opposing market benchmarks or near-term earnings and major economic events can keep a pattern unconfirmed.
- **AI assessment.** Regularized logistic regression learns from observed five-session outcomes using recent price, trend, momentum, volume, and volatility features. Training uses only outcomes available by the assessment date. The engine combines the model with technical evidence, SPY and QQQ context, verified issuer results, comparable analyst surprises, guidance revisions, and event risk where available. The five grades range from Bullish to Bearish. The uncalibrated model score is neither forecast accuracy nor a probability of profit. Each assessment exposes its evidence, conflicts, limitations, and risks.
- **Outcome tracking.** Replay studies use historical price and benchmark information. Forward studies use the first session open after detection, then that session and four further complete sessions. A move of at least 1% in the tested direction is a hit. A move of at least 1% in the other direction is a miss. Smaller moves are flat. The hit rate is hits divided by hits plus misses. Flat, pending, and incomplete windows are excluded. Evaluation excludes costs, slippage, dividends, and short-borrow effects.
- **Data basis.** Massive bars are split-adjusted. The CC0 publisher adjusted historical prices for splits and dividends. These are maintained as separate data series. Read [archive provenance](sample/README.md) for the supplied rows.

## Tests and operations

```bash
python -m pip install -r requirements-dev.txt
python -m pytest -q
python -m signaldesk --db runtime/verify.sqlite analyze --offline --force --snapshot runtime/verify.json
python -m signaldesk build-pages --snapshot runtime/verify.json --repository OWNER/REPO
```

The test suite covers daily session boundaries, calculation and chronology, evidence and confirmation, real archive ingestion, provider response formats, data validation, watchlist CRUD, state persistence and restore, schedule eligibility, duplicate suppression, notification retries, and outcome evaluation. CI runs the tests and builds a dashboard from a fresh real historical replay. The fixture tests verify authenticated provider request formats without using production credentials.

The source lives in `signaldesk/`, with the provider adapters, research engine, technical calculations, assessment model, SQLite store, and scheduler in separate modules. `dashboard/` holds the shared local and Pages frontend. `.github/workflows/` contains independent test, analysis, and Pages workflows. Review runs and data coverage from the **Activity** page. Back up the database before moving an instance. Copy the backup onto the new host and set `SIGNALDESK_DB` to that path.

For a current-price connection, verify an actual completed session in **Price action**, a correct dataset date and source, and the intended entitlement in **Source coverage**. Confirm webhook receipt at a test receiver before depending on it. The webhook and entitlement-specific APIs require operator configuration.

### Forward paper orders

Use **Actions → Analyze watchlist → Run workflow**, choose `paper_side` of `buy` or `sell` and set `paper_symbol`. Each order represents one virtual share. The idempotency key is the GitHub run ID. The first eligible regular-session quote after submission supplies the simulated fill price. Buys use the ask and sells use the bid. The worker polls on its normal schedule, so processing can occur after the quote's timestamp. This mode uses virtual cash, with long positions only, no fees, and modeled fills at the quoted price.

Current quote access requires a Massive plan that includes US stock quote history and permits the intended processing and storage. A public state branch also requires redistribution rights. Orders can queue before the feed is connected. They expire after seven days without an eligible fill. View the queue, fill timestamps, cash, and positions in **Activity → Paper orders**. All orders stay inside SignalDesk's simulator.

For a local submission, run `python -m signaldesk analyze --paper-side buy --paper-symbol TTWO --paper-id your-unique-order-id`. The local worker processes pending orders on subsequent checks.
