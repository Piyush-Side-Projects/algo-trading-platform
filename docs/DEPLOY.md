# Deploying the UI to Cloudflare

The React UI is a static site on **Cloudflare Pages** (free plan), behind **Cloudflare Access**
(Zero Trust, free up to 50 users) so only the allowed emails can open it. A small Pages Function
(`frontend/functions/api/[[path]].ts`) forwards `/api/*` to the FastAPI backend.

| Piece | Where it runs | Status |
| --- | --- | --- |
| UI (React + Vite) | Cloudflare Pages, `https://algo-trading-ui.pages.dev` | deployed by `.github/workflows/deploy-pages.yml` |
| Login wall | Cloudflare Access over `algo-trading-ui.pages.dev` and `*.algo-trading-ui.pages.dev` (previews) | set up by the same workflow, before every deploy |
| `/api/*` | Pages Function -> `API_ORIGIN` | answers 503 "Backend not connected yet" until `API_ORIGIN` is set |
| FastAPI backend | AWS Lambda, see [AWS.md](AWS.md) | deployed by `.github/workflows/deploy-aws.yml` |

**Secrets never go in the repo or the JS bundle.** The UI only ever calls same-origin `/api`. Kite keys
and tokens will live in AWS SSM Parameter Store only, never in Cloudflare Pages variables that the
browser can see, and never in git.

## One-time setup (Cloudflare account owner)

1. Create a free Cloudflare account: https://dash.cloudflare.com/sign-up
2. Turn on Zero Trust: https://one.dash.cloudflare.com -> choose a team name -> **Free** plan.
   Email one-time PIN login is on by default, so no Google/GitHub login setup is needed.
3. Copy the **Account ID** (dash.cloudflare.com -> Workers & Pages -> right sidebar, or the URL).
4. Create an API token: https://dash.cloudflare.com/profile/api-tokens -> Create Token -> Custom token, with
   - Account / **Cloudflare Pages** / Edit
   - Account / **Access: Apps and Policies** / Edit
   - Account resources: only this account.
5. In GitHub: repo -> Settings -> Secrets and variables -> Actions -> New repository secret, add
   - `CLOUDFLARE_API_TOKEN` (from step 4)
   - `CLOUDFLARE_ACCOUNT_ID` (from step 3)
   - `ACCESS_ALLOWED_EMAILS` (your login email; comma-separate to add more)
6. Actions -> "Deploy UI to Cloudflare Pages" -> Run workflow (`main`, or a branch for a preview).

The workflow: puts Access in front of the domain (fails if it can't) -> builds -> creates the Pages
project if missing -> deploys -> **fails if the URL opens without a login**. After that it runs on
every push to `main`.

## The backend

The backend runs on AWS Lambda (decided 2026-12-19); setup, costs and data sources are in [AWS.md](AWS.md). The AWS
deploy workflow sets `API_ORIGIN` to the Lambda function URL and redeploys the UI, and the Pages Function passes the
viewer's Access login token on, which the Lambda checks on every request. No order is ever placed by the app, so no
static IP is needed.
