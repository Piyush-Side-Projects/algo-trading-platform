// Connects the deployed UI to the AWS backend. Run by .github/workflows/deploy-aws.yml.
//
//   node api-wiring.mjs aud              prints the audience tag of the Access app that protects the UI
//                                        (the Lambda accepts only Access tokens issued for that app)
//   node api-wiring.mjs origin <url>     sets the Pages variable API_ORIGIN (production + preview) to the
//                                        Lambda function URL; writes changed=true|false to $GITHUB_OUTPUT
//
// Env: CLOUDFLARE_API_TOKEN, CLOUDFLARE_ACCOUNT_ID, PAGES_PROJECT (default algo-trading-ui). Node 18+, no dependencies.
import { appendFileSync } from "node:fs";

const token = process.env.CLOUDFLARE_API_TOKEN;
const account = process.env.CLOUDFLARE_ACCOUNT_ID;
const project = process.env.PAGES_PROJECT || "algo-trading-ui";
const APP_NAME = `${project} (UI)`; // same name scripts/cloudflare/ensure-access.mjs gives the app

function fail(msg) {
  console.error(`::error::${msg}`);
  process.exit(1);
}
if (!token || !account) fail("CLOUDFLARE_API_TOKEN and CLOUDFLARE_ACCOUNT_ID are required.");

async function cf(method, path, body) {
  const res = await fetch(`https://api.cloudflare.com/client/v4/accounts/${account}${path}`, {
    method,
    headers: { Authorization: `Bearer ${token}`, "Content-Type": "application/json" },
    body: body ? JSON.stringify(body) : undefined,
  });
  const data = await res.json().catch(() => ({}));
  if (!res.ok || data.success === false) {
    fail(`${method} ${path} failed: ${(data.errors ?? []).map((e) => `${e.code}: ${e.message}`).join("; ") || res.status}`);
  }
  return data.result;
}

const [mode, arg] = process.argv.slice(2);
if (mode === "aud") {
  const app = ((await cf("GET", "/access/apps")) ?? []).find((a) => a.name === APP_NAME);
  if (!app?.aud) fail(`Access app "${APP_NAME}" not found: run "Deploy UI to Cloudflare Pages" first.`);
  console.log(app.aud);
} else if (mode === "origin") {
  const url = (arg ?? "").trim().replace(/\/+$/, "");
  if (!/^https:\/\/[a-z0-9-]+\.lambda-url\.[a-z0-9-]+\.on\.aws$/.test(url)) fail(`Not a Lambda function URL: ${url}`);
  const p = await cf("GET", `/pages/projects/${project}`);
  const current = p.deployment_configs?.production?.env_vars?.API_ORIGIN?.value;
  const changed = current !== url;
  if (changed) {
    const env_vars = { API_ORIGIN: { type: "plain_text", value: url } };
    await cf("PATCH", `/pages/projects/${project}`, {
      deployment_configs: { production: { env_vars }, preview: { env_vars } },
    });
  }
  console.log(changed ? `API_ORIGIN set to ${url}` : "API_ORIGIN already up to date");
  if (process.env.GITHUB_OUTPUT) appendFileSync(process.env.GITHUB_OUTPUT, `changed=${changed}\n`);
} else {
  fail("usage: api-wiring.mjs aud | origin <url>");
}
