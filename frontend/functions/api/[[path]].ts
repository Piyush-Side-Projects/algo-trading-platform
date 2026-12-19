// Cloudflare Pages Function: forwards /api/* from the deployed UI to the FastAPI backend.
//
// The UI always calls same-origin /api (see src/api.ts), so the browser never needs the backend's
// address, no CORS is needed, and the Cloudflare Access login that protects the UI covers /api too.
//
// Settings (Pages project > Settings > Variables and secrets; never in the repo or the JS bundle):
//   API_ORIGIN                    e.g. https://api.example.com (the backend, usually behind a Cloudflare Tunnel)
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
  // Don't pass the viewer's Access cookie/JWT or Cloudflare hop headers on to the backend.
  for (const h of ["cookie", "cf-access-jwt-assertion", "host", "cf-connecting-ip", "cf-ray", "cf-visitor"]) {
    headers.delete(h);
  }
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
    return json(502, "Backend unreachable: check that the API server and its tunnel are running.");
  }
};
