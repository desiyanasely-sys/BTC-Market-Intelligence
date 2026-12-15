const UPSTREAM = "https://btc-market-intelligence.desiyanasely.workers.dev";
const PREFIX = "/api/btc-market-intelligence";
const USER_API = "https://bit-user-api.desiyanasely.workers.dev";
const USER_PREFIX = "/api/user";
const ALLOWED = new Set([
  "/status",
  "/events",
  "/health"
]);

export default {
  async fetch(request, env) {
    const incoming = new URL(request.url);

    if (incoming.pathname === USER_PREFIX || incoming.pathname.startsWith(USER_PREFIX + "/")) {
      const target = new URL(USER_API);
      target.pathname = incoming.pathname.slice(USER_PREFIX.length) || "/";
      target.search = incoming.search;
      const headers = new Headers(request.headers);
      headers.delete("host");
      // Let the platform recalculate the streamed body length for the upstream request.
      headers.delete("content-length");
      try {
        const init = {
          method: request.method,
          headers,
          redirect: "manual"
        };
        if (request.method !== "GET" && request.method !== "HEAD") {
          init.body = request.body;
        }
        return await fetch(new Request(target.toString(), init));
      } catch (error) {
        return new Response(JSON.stringify({ error: "BIT account API proxy failed", detail: String(error && error.message || error) }), {
          status: 502,
          headers: { "content-type": "application/json; charset=utf-8", "cache-control": "no-store" }
        });
      }
    }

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
