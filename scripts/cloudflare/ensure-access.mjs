// Puts the Cloudflare Pages site behind Cloudflare Access (Zero Trust), before anything is deployed.
// Idempotent: creates or updates one reusable "allow" policy and one self-hosted Access application
// covering <project>.pages.dev and every preview/branch URL (*.<project>.pages.dev).
//
// Run by .github/workflows/deploy-pages.yml. Inputs come from GitHub secrets, never from the repo:
//   CLOUDFLARE_API_TOKEN   token with Account > Access: Apps and Policies > Edit (plus Pages > Edit for the deploy)
//   CLOUDFLARE_ACCOUNT_ID  the account id
//   ACCESS_ALLOWED_EMAILS  comma-separated emails allowed to sign in (one-time PIN by email works out of the box)
//   PAGES_PROJECT          Pages project name (defaults to algo-trading-ui)
// Node 18+ (uses global fetch). No dependencies.

const token = process.env.CLOUDFLARE_API_TOKEN;
const account = process.env.CLOUDFLARE_ACCOUNT_ID;
const emails = (process.env.ACCESS_ALLOWED_EMAILS ?? "").split(",").map((e) => e.trim()).filter(Boolean);
const project = process.env.PAGES_PROJECT || "algo-trading-ui";

const APP_NAME = `${project} (UI)`;
const POLICY_NAME = `${project}: allowed people`;

function fail(msg) {
  console.error(`::error::${msg}`);
  process.exit(1);
}
if (!token || !account) fail("CLOUDFLARE_API_TOKEN and CLOUDFLARE_ACCOUNT_ID secrets are required.");
if (emails.length === 0) fail("ACCESS_ALLOWED_EMAILS secret is empty: refusing to deploy a site nobody is allowed into (or everyone).");

async function cf(method, path, body) {
  const res = await fetch(`https://api.cloudflare.com/client/v4/accounts/${account}${path}`, {
    method,
    headers: { Authorization: `Bearer ${token}`, "Content-Type": "application/json" },
    body: body ? JSON.stringify(body) : undefined,
  });
  const data = await res.json().catch(() => ({}));
  if (!res.ok || data.success === false) {
    const errs = (data.errors ?? []).map((e) => `${e.code}: ${e.message}`).join("; ") || `HTTP ${res.status}`;
    if (path.startsWith("/access") && /not.*enabled|organization/i.test(errs)) {
      fail(`Cloudflare Zero Trust isn't set up on this account yet (${errs}). Open https://one.dash.cloudflare.com, pick a team name and the Free plan, then re-run.`);
    }
    if (/does not belong to zone/i.test(errs)) {
      fail(`Cloudflare won't attach Access to ${project}.pages.dev yet (${errs}). The Pages project must exist in this account first.`);
    }
    fail(`${method} ${path} failed: ${errs}`);
  }
  return data.result;
}

const include = emails.map((email) => ({ email: { email } }));

// 1. Reusable policy: allow only the listed emails.
const policies = (await cf("GET", "/access/policies")) ?? [];
let policy = policies.find((p) => p.name === POLICY_NAME);
const policyBody = { name: POLICY_NAME, decision: "allow", include, session_duration: "24h" };
policy = policy
  ? await cf("PUT", `/access/policies/${policy.id}`, policyBody)
  : await cf("POST", "/access/policies", policyBody);

// 2. Application over the production URL and all preview URLs. Cloudflare may give the project a
// suffixed subdomain (e.g. name-abc.pages.dev) when the plain name is taken, so ask for the real one.
const domain = (await cf("GET", `/pages/projects/${project}`)).subdomain;
if (!domain) fail(`Pages project ${project} has no pages.dev subdomain yet.`);
const appBody = {
  name: APP_NAME,
  type: "self_hosted",
  domain,
  destinations: [
    { type: "public", uri: domain },
    { type: "public", uri: `*.${domain}` },
  ],
  session_duration: "24h",
  app_launcher_visible: false,
  policies: [{ id: policy.id, precedence: 1 }],
};
const apps = (await cf("GET", "/access/apps")) ?? [];
const existing = apps.find((a) => a.name === APP_NAME);
const app = existing
  ? await cf("PUT", `/access/apps/${existing.id}`, appBody)
  : await cf("POST", "/access/apps", appBody);

if (process.env.GITHUB_OUTPUT) {
  const { appendFileSync } = await import("node:fs");
  appendFileSync(process.env.GITHUB_OUTPUT, `domain=${domain}\n`);
}
console.log(`Access app "${app.name}" protects ${domain} and *.${domain}; allowed: ${emails.length} email(s).`);
