// Cloudflare Pages Function: forwards /api/* from the deployed UI to the FastAPI backend.
//
// The UI always calls same-origin /api (see src/api.ts), so the browser never needs the backend's
// address, no CORS is needed, and the Cloudflare Access login that protects the UI covers /api too.
// The viewer's Access login token (Cf-Access-Jwt-Assertion) is passed on: the backend on AWS Lambda
// checks its signature, audience and email on every request, so its URL is useless without a login.
//
// Settings (Pages project > Settings > Variables and secrets; never in the repo or the JS bundle):
//   API_ORIGIN                    the Lambda function URL, set by .github/workflows/deploy-aws.yml
//   CF_ACCESS_CLIENT_ID / SECRET  optional Access service token, when the backend is itself behind Access
//
// With no API_ORIGIN set, every /api call answers 503 with a plain message the UI shows as its error.

interface Env {
  API_ORIGIN?: string;
  CF_ACCESS_CLIENT_ID?: string;
  CF_ACCESS_CLIENT_SECRET?: string;
}

interface Ctx {
  request: Request;
  env: Env;
}

const json = (status: number, detail: string) =>
  new Response(JSON.stringify({ detail }), {
    status,
    headers: { "Content-Type": "application/json", "Cache-Control": "no-store" },
  });

export const onRequest = async ({ request, env }: Ctx): Promise<Response> => {
  const origin = (env.API_ORIGIN ?? "").trim().replace(/\/+$/, "");
  if (!origin) {
    return json(503, "Backend not connected yet: this deployment has the UI only (API_ORIGIN is not set).");
  }

  const url = new URL(request.url);
  const target = origin + url.pathname + url.search; // backend routes already start with /api

  const headers = new Headers(request.headers);
  // The Access token travels as its own header; the token is also in the CF_Authorization cookie,
  // used when the header is absent. Other cookies and Cloudflare hop headers stay behind.
  const jwt =
    request.headers.get("cf-access-jwt-assertion") ??
    /(?:^|;\s*)CF_Authorization=([^;]+)/.exec(request.headers.get("cookie") ?? "")?.[1];
  for (const h of ["cookie", "cf-access-jwt-assertion", "host", "cf-connecting-ip", "cf-ray", "cf-visitor"]) {
    headers.delete(h);
  }
  if (jwt) headers.set("Cf-Access-Jwt-Assertion", jwt);
  if (env.CF_ACCESS_CLIENT_ID && env.CF_ACCESS_CLIENT_SECRET) {
    headers.set("CF-Access-Client-Id", env.CF_ACCESS_CLIENT_ID);
    headers.set("CF-Access-Client-Secret", env.CF_ACCESS_CLIENT_SECRET);
  }

  try {
    const res = await fetch(target, {
      method: request.method,
      headers,
      body: ["GET", "HEAD"].includes(request.method) ? undefined : request.body,
      redirect: "manual",
    });
    const out = new Response(res.body, res);
    out.headers.set("Cache-Control", "no-store");
    return out;
  } catch {
    return json(502, "Backend unreachable: check the AWS deploy (Actions > Deploy backend to AWS).");
  }
};
