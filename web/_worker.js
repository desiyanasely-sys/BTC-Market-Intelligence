const UPSTREAM = "https://btc-ai-trader-worker.desiyanasely.workers.dev";
const PREFIX = "/api/btc-ai-trader";
const ALLOWED = new Set([
  "/api/paper/state",
  "/api/market",
  "/api/ai/settings"
]);

export default {
  async fetch(request, env) {
    const incoming = new URL(request.url);

    if (incoming.pathname.startsWith(PREFIX + "/")) {
      if (request.method !== "GET") {
        return new Response(JSON.stringify({ error: "Method not allowed" }), {
          status: 405,
          headers: { "content-type": "application/json; charset=utf-8", "cache-control": "no-store" }
        });
      }

      const upstreamPath = incoming.pathname.slice(PREFIX.length);
      if (!ALLOWED.has(upstreamPath)) {
        return new Response(JSON.stringify({ error: "Endpoint not allowed" }), {
          status: 404,
          headers: { "content-type": "application/json; charset=utf-8", "cache-control": "no-store" }
        });
      }

      try {
        const target = new URL(UPSTREAM + upstreamPath);
        target.search = incoming.search;
        const upstream = await fetch(target.toString(), {
          method: "GET",
          headers: { "accept": "application/json" },
          cf: { cacheTtl: 0, cacheEverything: false }
        });
        const headers = new Headers(upstream.headers);
        headers.set("cache-control", "no-store");
        headers.set("content-type", "application/json; charset=utf-8");
        return new Response(upstream.body, {
          status: upstream.status,
          statusText: upstream.statusText,
          headers
        });
      } catch (error) {
        return new Response(JSON.stringify({
          error: "Portfolio API proxy failed",
          detail: String(error && error.message || error)
        }), {
          status: 502,
          headers: { "content-type": "application/json; charset=utf-8", "cache-control": "no-store" }
        });
      }
    }

    return env.ASSETS.fetch(request);
  }
};
