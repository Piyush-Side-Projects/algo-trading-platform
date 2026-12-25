# Backend on AWS (Lambda + DynamoDB + S3)

The backend runs serverless in Mumbai (`ap-south-1`). Nothing here places or changes orders: the app reads data, scans,
and sends calls; trades are placed by hand on Kite.

```
Browser ─▶ algo-trading-ui.pages.dev (Cloudflare Access login)
              └─ /api/* Pages Function ─▶ Lambda function URL (FastAPI)
                   passes the Access login token     └─ checks token signature, audience and email on every request
                                                     ├─ DynamoDB: one state table (scans, calls, alerts, journal, ...)
                                                     └─ S3: candles as Parquet, one file per stock (ISIN) and interval
EventBridge Scheduler, weekdays 6:30 PM IST ─▶ evening Lambda
   NSE bhavcopy (daily) + Upstox 1h (4H) ─▶ analysis + 7-stage ─▶ Universe / Radar / Opportunity, calls, alerts
```

| Piece | Where | Notes |
| --- | --- | --- |
| API | Lambda function URL | Refuses any request without a valid Cloudflare Access token (401/403), so the URL is useless on its own. No CORS: the browser only talks to the UI's own address. |
| Evening scan | Lambda, 15 min max | Every NSE company whose profit grows, plus the Nifty 500 for the Dashboard and the Test tab; see `backend/app/jobs/evening.py` |
| Multibagger filings | Lambda, every 5 min 8 AM-midnight, every day | Links of every results and shareholding file on NSE; for the stocks on the lists the auditor's word, deals with related firms and pledged shares are read from them, and the auditor's word on the year to March 2026 from yearly reports whose links are in `backend/app/growth/reports.py`. Pledges no file answers yet come from public stock pages, 4 stocks a run and 2 seconds between pages: Finology, then Trendlyne, then MoneyWorks4me (`backend/app/picks/pledges.py`). A site that blocks the app is left alone for a day |
| Company news and checks | Lambda, every 30 min 8:25 AM-11:55 PM, every day | Company filings of the Radar and held stocks (NSE's RSS files on nsearchives), and the results behind the company checks (Upstox fundamentals, once a week and after a filing; never during market hours or the evening scan). A check answered here can turn a stock into a buy, with its alert, until the next open |
| Past calls | Lambda, every 20 min 7:00-9:40 PM | For the Test tab: what the app would have said on each past evening, for every Nifty 500 stock. The job calls itself for 20 shares of the stocks, several at a time (at most half of the account's parallel Lambda limit, Service Quotas > Lambda > Concurrent executions), and works out only what is missing: each evening one day, a new or changed rule set only for itself, everything after a change to the shared analysis code. The test's own 3 years of Daily candles come from Upstox once per stock (`candles/1d-3y/`), then grow with the live ones. Shares are `backtest/part-NN.json.gz` in the candles bucket, the result is `backtest/ready.json.gz` |
| State | DynamoDB, on-demand, 1 table | Keys in `backend/app/cloud/store.py`; conditional writes so retries never alert twice |
| Candles | S3, Parquet (DuckDB) | `candles/1d/<ISIN>.parquet`, `candles/1h/<ISIN>.parquet` |
| Secrets (Kite, Telegram, push keys; next PRs) | SSM Parameter Store SecureString under `/algo-trading/` | Free. Never in the repo, GitHub or the UI bundle. |
| Infra | Terraform, `infra/terraform/` | State in a private versioned S3 bucket the workflow creates itself |
| Deploys | GitHub Actions, `.github/workflows/deploy-aws.yml` | `terraform apply` on every merge to `main` that touches `backend/` or `infra/` |

## Monthly cost

Expected: **₹0 to about ₹10**.

| Service | Our use | Free allowance | Cost |
| --- | --- | --- | --- |
| Lambda | ~2,000 API calls + 22 scans a month | 1M requests + 400,000 GB-s, always free | ₹0 |
| DynamoDB on-demand | a few thousand reads/writes a day, < 50 MB | 25 GB storage always free; requests $0.125 (read) to $0.625 (write) per million | under ₹5 |
| S3 | ~30-60 MB of Parquet, ~10,000 requests | not free after the first year | under ₹2 |
| EventBridge Scheduler | 22 runs | 14M a month free | ₹0 |
| CloudWatch Logs | small, kept 30 days | 5 GB free | ₹0 |
| SSM Parameter Store (standard) | a few secrets | free | ₹0 |

Deliberately **not** used because they cost money: NAT gateway (~$32/month + data; Lambda isn't in a VPC so it's not
needed), Secrets Manager ($0.40 per secret a month), API Gateway after its first-year free tier, static IPs
(no automated orders, so Kite doesn't need one). A **$2 monthly budget alarm** emails you if anything changes.

## One-time setup (about 10 minutes, then everything is automatic)

### 1. AWS account
1. Go to https://aws.amazon.com and click **Create an AWS account**. Use your email, choose the **Free** plan if asked,
   and add a card (AWS needs one even for free use).
2. Sign in to the console as the root user once, then turn on MFA: top-right account menu > **Security credentials** >
   **Assign MFA device**.

### 2. A deploy user for GitHub
1. Console > search **IAM** > **Users** > **Create user**. Name: `algo-trading-deployer`. Don't give it console access.
   **Next**.
2. **Attach policies directly** > tick **AdministratorAccess** > **Next** > **Create user**. (Terraform has to create
   IAM roles for the Lambdas, which needs broad rights. Step 5 swaps this user for a narrow role.)
3. Open the user > **Security credentials** > **Create access key** > **Third-party service** > tick the confirmation >
   **Next** > **Create access key**. Keep the page open for the next step.

### 3. GitHub secrets
GitHub repo > **Settings** > **Secrets and variables** > **Actions** > **New repository secret**, one each:

| Secret | Value | Needed |
| --- | --- | --- |
| `AWS_ACCESS_KEY_ID` | the access key from step 2 | yes |
| `AWS_SECRET_ACCESS_KEY` | the secret access key from step 2 | yes |
| `KITE_API_KEY`, `KITE_API_SECRET` | from your Kite Connect app (see Kite below) | when you want Kite |
| `TELEGRAM_BOT_TOKEN` | from @BotFather (see Telegram below) | when you want Telegram |
| `UPSTOX_ACCESS_TOKEN` | Upstox Analytics Token: account.upstox.com/developer/apps > Analytics tab > Generate (valid 1 year) | for 4H candles and live prices |
| `BUDGET_EMAIL` | email for the $2 budget alarm | no: defaults to the first of `ACCESS_ALLOWED_EMAILS` |

The Cloudflare secrets already there (`CLOUDFLARE_API_TOKEN`, `CLOUDFLARE_ACCOUNT_ID`, `ACCESS_ALLOWED_EMAILS`) are
reused to find the Access app's audience tag and to point the UI's `/api` at the Lambda.

### 4. Deploy
GitHub > **Actions** > **Deploy backend to AWS** > **Run workflow** (`main`). After that it runs by itself on every
merge to `main` that touches `backend/` or `infra/`. Each run:
1. creates the Terraform state bucket `algo-trading-tfstate-<account id>` if it doesn't exist (private, versioned);
2. copies the Kite, Telegram and Upstox secrets into SSM Parameter Store (only the ones you set; GitHub never prints them);
3. builds the Lambda package and runs `terraform apply` (DynamoDB table, candles bucket, 5 Lambdas, schedules, IAM
   roles, log groups, budget alarm, and the GitHub deploy role for step 5);
4. fails if the API answers without a Cloudflare login, then points the UI's `/api` at the Lambda.

AWS sends a "confirm subscription" email for the budget alarm: confirm it.

While nothing has been scanned yet, the deploy also runs the evening job once (first data load: Nifty 200 filters
and history for each stock, several minutes) and shows its result in the run summary. After that the schedule keeps
it fresh. To run any job by hand: GitHub > **Actions** > **Run backend job now** > pick `evening`, `growth`, `backtest`, `morning` or
`market` > **Run workflow**.

The UI's `/api` setting (`API_ORIGIN`) lives in the Pages project settings, so the repo has no `wrangler.toml`: a
config file there would replace those settings on every UI deploy and disconnect the backend.

### 5. Optional: drop the stored keys
The run summary shows a role ARN (`algo-trading-github-deploy`) that only GitHub Actions on `main` of this repo can use,
limited to resources named `algo-trading-*`. Add it as the secret `AWS_ROLE_ARN`, then delete the two `AWS_*_KEY*`
secrets and, in IAM, the deploy user's access key. Later runs log in with GitHub's OIDC token instead.

## Kite (read-only + price alerts)

The app reads orders, fills, positions and holdings and sets price alerts. It has no code path that places, changes
or cancels an order (no order or GTT method exists in `backend/app/kite/client.py`).

| When (IST, weekdays) | What |
| --- | --- |
| 8:30 AM | Alert with the login link (`/api/kite/login`). You log in on Zerodha's own page; password and TOTP are never stored or automated. |
| after login | Zerodha sends you back to `/api/kite/callback`; the access token is kept in DynamoDB until 6 AM next day. |
| every 5 min, 9:15-15:35 | New fills: a journal entry waiting for your check-in + a "fill" alert. Held stocks with an entry call: alerts when price hits the stop, T1 (sell half, stop to breakeven) or the final target. Each alert once. |
| after the 6:30 PM scan | The app's old Kite price alerts (`algo <SYMBOL> buy zone`) are removed; the live setup sets none. Your own alerts are never touched. |

### One-time Kite setup
1. Go to https://developers.kite.trade, log in, and create an app of type **Personal** (free).
2. **Redirect URL**: `https://algo-trading-ui.pages.dev/api/kite/callback`. Postback URL: leave empty.
3. Copy the **API key** and **API secret** from the app page.
4. Add them as the GitHub secrets `KITE_API_KEY` and `KITE_API_SECRET`, then run **Deploy backend to AWS** (or wait
   for the next merge). The deploy copies them into SSM (`/algo-trading/kite/*`, SecureString). Don't paste them
   anywhere else.
5. Open `https://algo-trading-ui.pages.dev/api/kite/login` once to test: after the Zerodha login you land back on the
   app with `?kite=connected`, and `/api/kite/session` shows your user id.

## Alerts: bell, Telegram, push

Every alert (evening digest, new opportunity, Kite login link, fill, stop / T1 / target, data problems) is written once
to DynamoDB. The bell in the app reads them (`/api/alerts`, with the unread count). At the end of each scheduled run,
new alerts go to Telegram and to every phone / iPad / desktop that allowed notifications, each exactly once.

### Telegram (once, about 3 minutes)
1. In Telegram, open **@BotFather** > send `/newbot` > give it a name and a username ending in `bot`.
   BotFather replies with a token like `123456:ABC...`.
2. Add it as the GitHub secret `TELEGRAM_BOT_TOKEN` and run **Deploy backend to AWS**. The deploy copies it into SSM
   (`/algo-trading/telegram/bot_token`).
3. Open `https://algo-trading-ui.pages.dev/api/telegram/link`. It opens your bot in Telegram: press **Start**.
4. Open `https://algo-trading-ui.pages.dev/api/telegram/status`: it shows `"linked": true` and the bot says "Linked".
   Only the chat that pressed Start with that one-time code is linked; a stranger who finds the bot gets nothing.

### Push notifications (the app on your phone / iPad)
- **iPhone / iPad**: Safari only shows web notifications for a site added to the Home Screen. Open the app in Safari >
  **Share** > **Add to Home Screen**, then open it from that icon, open the bell and tap **Allow notifications**
  (iOS / iPadOS 16.4+).
- **Android / desktop**: open the bell and tap **Allow notifications**.
- The Home Screen app keeps its own login, so it asks for the Cloudflare email code once (then every 24 hours, like
  the browser).
- The push key is generated by the app on first use and kept in SSM (`/algo-trading/push/vapid_private_key`).

## Data sources and their limits

- **NSE bhavcopy** (`nsearchives.nseindia.com`), daily at about 6 PM IST: official daily OHLCV with ISIN, series and
  turnover. It keeps about 2 years (500 sessions) of daily history, built from the archived daily files (works from AWS).
  They aren't adjusted: splits and bonuses are taken out (next point), and a series starts after its last >35% overnight gap
  that is left (a demerger).
- **Splits and bonuses** (`Bc<date>.csv` in NSE's daily report zip, `app/data/splits.py`): every stored series, daily and
  hourly, NSE's or Upstox's, is checked on the day of each split or bonus and corrected if it is still in the prices.
  `app/data/splits.csv` has those of November 2022 to 24 Dec 2026, the evening job adds new ones. On the day itself the
  chart is right after that evening's run. Demergers aren't corrected (NSE gives no ratio), and a stock that changed its
  symbol since is not matched to its older splits.
- **NSE index close files** (`ind_close_all_DDMMYYYY.csv`): Nifty 50 daily bars for the Report benchmark.
- **Upstox historical candles and live prices** (`api.upstox.com/v3`): needs the Upstox Analytics Token (read-only,
  valid a year) as GitHub secret `UPSTOX_ACCESS_TOKEN`; without it Upstox answers AWS with 403. Used for live prices and today's candle in the app, 1h bars for 4H (about 8 months on first load, then the last few days) and
  split-adjusted daily history for backfills and splits. Hourly comes one quarter per request; calls are spaced under
  Upstox's limits (500 a minute, 2,000 per 30 minutes). After 8 failures in a row the job stops asking for that run;
  series then carry `status: stale | missing` and calls say "Daily-only". Yahoo was dropped: it answers AWS with 429.
- **NSE lists**: Nifty 200 constituents (symbol, ISIN, sector), F&O ban (archive CSV), ASM/GSM (the daily surveillance
  indicator file `REG1_IND`, archive CSV, read every evening) and the results calendar (a nseindia.com API, which often refuses cloud servers). Results dates fall back to the board meetings RSS on
  nsearchives, matched on company name; a results calendar outage only shows on the badge, not as a data alert. A list that can't be fetched shows as "not checked" in the
  universe checks and badges; it never silently passes or fails stocks.
- **Instrument masters**: Upstox (`NSE.json.gz`, has ISIN) and Kite (`instruments/NSE`, no ISIN: matched through the
  NSE symbol from the bhavcopy). Everything is keyed by ISIN.

## Removing it

The state table has deletion protection and `prevent_destroy` (it holds the journal). To remove everything: turn off
deletion protection on `algo-trading-state` in DynamoDB, remove the `prevent_destroy` line in
`infra/terraform/storage.tf`, run `terraform destroy` with the same backend settings as the workflow, then empty and
delete the candles and `algo-trading-tfstate-*` buckets in S3.
