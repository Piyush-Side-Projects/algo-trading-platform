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
   NSE bhavcopy (daily) + Yahoo 1h (4H) ─▶ analysis + 7-stage ─▶ Universe / Radar / Opportunity, calls, alerts
```

| Piece | Where | Notes |
| --- | --- | --- |
| API | Lambda function URL | Refuses any request without a valid Cloudflare Access token (401/403), so the URL is useless on its own. No CORS: the browser only talks to the UI's own address. |
| Evening scan | Lambda, 15 min max | Nifty 200, weekly hard filters, badges; see `backend/app/jobs/evening.py` |
| State | DynamoDB, on-demand, 1 table | Keys in `backend/app/cloud/store.py`; conditional writes so retries never alert twice |
| Candles | S3, Parquet (DuckDB) | `candles/1d/<ISIN>.parquet`, `candles/1h/<ISIN>.parquet` |
| Secrets (Kite, Telegram, push keys; next PRs) | SSM Parameter Store SecureString under `/algo-trading/` | Free. Never in the repo, GitHub or the UI bundle. |
| Deploys | GitHub Actions, `.github/workflows/deploy-aws.yml` | Logs in with GitHub OIDC: no AWS keys stored anywhere |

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

## One-time setup (about 15 minutes, all in the browser)

### 1. AWS account
1. Go to https://aws.amazon.com and click **Create an AWS account**. Use your email, choose the **Free** plan if asked,
   and add a card (AWS needs one even for free use).
2. Sign in to the console as the root user once, then turn on MFA: top-right account menu > **Security credentials** >
   **Assign MFA device**.
3. In the top-right region menu choose **Asia Pacific (Mumbai) ap-south-1**.

### 2. Create the deploy role (one CloudFormation stack)
1. Download `infra/bootstrap.yaml` from GitHub (open the file > **Download raw file**).
2. Console > search **CloudFormation** > **Create stack** > **With new resources (standard)**.
3. **Upload a template file** > choose `bootstrap.yaml` > **Next**.
4. Stack name: `algo-trading-bootstrap`. Parameters: keep the defaults, type your email in **BudgetEmail**
   (leave **CreateOidcProvider** = `yes` unless you've connected GitHub to this AWS account before) > **Next**.
5. On the next page tick **I acknowledge that AWS CloudFormation might create IAM resources with custom names** >
   **Next** > **Submit**. Wait for `CREATE_COMPLETE` (about a minute).
6. Open the **Outputs** tab. You'll see `DeployRoleArn` and `ArtifactsBucketName`. Neither is a secret.

What it creates: GitHub's OIDC login, a role that only GitHub Actions on `main` of this repo can use and that may only
manage resources named `algo-trading-*`, a private bucket for deploy packages (old ones deleted after 30 days), and the
budget alarm. AWS sends a "confirm subscription" email for the budget: confirm it.

### 3. Tell GitHub (variables, not secrets)
GitHub repo > **Settings** > **Secrets and variables** > **Actions** > **Variables** tab > **New repository variable**:
- `AWS_DEPLOY_ROLE_ARN` = the `DeployRoleArn` output
- `AWS_ARTIFACTS_BUCKET` = the `ArtifactsBucketName` output

The deploy reuses the Cloudflare secrets already there (`CLOUDFLARE_API_TOKEN`, `CLOUDFLARE_ACCOUNT_ID`,
`ACCESS_ALLOWED_EMAILS`) to find the Access app's audience tag and to point the UI's `/api` at the Lambda.

### 4. Deploy
GitHub > **Actions** > **Deploy backend to AWS** > **Run workflow** (`main`). After that it runs on every merge to
`main` that touches `backend/` or `infra/`. The job fails if the API answers without a login.

The first scan runs at 6:30 PM IST on the next weekday. To run it now: AWS console > **Lambda** > the
`algo-trading-EveningFunction-…` function > **Test** > event `{"refresh_universe": true}` > **Test**. The first run
backfills history for ~200 stocks and takes several minutes.

## Kite (read-only + price alerts)

The app reads orders, fills, positions and holdings and sets price alerts. It has no code path that places, changes
or cancels an order (no order or GTT method exists in `backend/app/kite/client.py`).

| When (IST, weekdays) | What |
| --- | --- |
| 8:30 AM | Alert with the login link (`/api/kite/login`). You log in on Zerodha's own page; password and TOTP are never stored or automated. |
| after login | Zerodha sends you back to `/api/kite/callback`; the access token is kept in DynamoDB until 6 AM next day. |
| every 5 min, 9:15-15:35 | New fills: a journal entry waiting for your check-in + a "fill" alert. Held stocks with an entry call: alerts when price hits the stop, T1 (sell half, stop to breakeven) or the final target. Each alert once. |
| after the 6:30 PM scan | Kite price alerts at each Radar stock's buy zone (`LTP <= top of zone`), named `algo <SYMBOL> buy zone`. Stale ones are removed. Your own alerts are never touched, and 50 of Kite's 500 slots are always left free for you. |

### One-time Kite setup
1. Go to https://developers.kite.trade, log in, and create an app of type **Personal** (free).
2. **Redirect URL**: `https://algo-trading-ui.pages.dev/api/kite/callback`. Postback URL: leave empty.
3. Copy the **API key** and **API secret** from the app page.
4. AWS console (Mumbai) > **Systems Manager** > **Parameter Store** > **Create parameter**, twice:
   - Name `/algo-trading/kite/api_key`, Tier **Standard**, Type **SecureString**, Value = the API key
   - Name `/algo-trading/kite/api_secret`, Tier **Standard**, Type **SecureString**, Value = the API secret
   Keep the default KMS key (`alias/aws/ssm`, free). Don't paste these anywhere else.
5. Open `https://algo-trading-ui.pages.dev/api/kite/login` once to test: after the Zerodha login you land back on the
   app with `?kite=connected`, and `/api/kite/session` shows your user id.

## Alerts: bell, Telegram, push

Every alert (evening digest, new opportunity, Kite login link, fill, stop / T1 / target, data problems) is written once
to DynamoDB. The bell in the app reads them (`/api/alerts`, with the unread count). At the end of each scheduled run,
new alerts go to Telegram and to every phone / iPad / desktop that allowed notifications, each exactly once.

### Telegram (once, about 3 minutes)
1. In Telegram, open **@BotFather** > send `/newbot` > give it a name and a username ending in `bot`.
   BotFather replies with a token like `123456:ABC...`.
2. AWS console (Mumbai) > **Systems Manager** > **Parameter Store** > **Create parameter**: name
   `/algo-trading/telegram/bot_token`, Tier **Standard**, Type **SecureString**, value = the token.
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
  turnover. Not split-adjusted, so a >35% overnight gap triggers a refetch of adjusted history from Yahoo.
- **Yahoo Finance** (unofficial): 1h bars for 4H (about 730 days back) and the first daily backfill. It can
  rate-limit or block cloud servers; every series then carries `status: stale | missing` and calls say "Daily-only".
- **NSE lists**: Nifty 200 constituents (symbol, ISIN, sector), F&O ban (archive CSV), ASM/GSM and results calendar
  (nseindia.com APIs, which often refuse cloud servers). A list that can't be fetched shows as "not checked" in the
  universe checks and badges; it never silently passes or fails stocks.
- **Instrument masters**: Upstox (`NSE.json.gz`, has ISIN) and Kite (`instruments/NSE`, no ISIN: matched through the
  NSE symbol from the bhavcopy). Everything is keyed by ISIN.

## Removing it

Delete the `algo-trading` stack, then `algo-trading-bootstrap`, in CloudFormation. The state table and candles bucket
are kept on purpose (DeletionPolicy Retain); delete them by hand in DynamoDB and S3 if you want them gone.
