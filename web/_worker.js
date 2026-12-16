const UPSTREAM = "https://btc-market-intelligence.desiyanasely.workers.dev";
const PREFIX = "/api/btc-market-intelligence";
const USER_API = "https://bit-user-api.desiyanasely.workers.dev";

const MARKET_PREFIX = "/api/market";
const BINANCE_MARKET_PATHS = new Set([
  "/fapi/v1/klines",
  "/fapi/v1/ticker/24hr",
  "/fapi/v1/openInterest",
  "/fapi/v1/premiumIndex",
  "/futures/data/openInterestHist",
  "/futures/data/globalLongShortAccountRatio"
]);
const BYBIT_MARKET_PATHS = new Set([
  "/v5/market/account-ratio",
  "/v5/market/kline"
]);
const OKX_MARKET_PATHS = new Set([
  "/api/v5/market/candles",
  "/api/v5/market/ticker",
  "/api/v5/public/open-interest",
  "/api/v5/public/funding-rate",
  "/api/v5/rubik/stat/contracts/open-interest-history"
]);
const USER_PREFIX = "/api/user";
const ALLOWED = new Set([
  "/status",
  "/events",
  "/health"
]);

export default {
  async fetch(request, env) {
    const incoming = new URL(request.url);

    // Keep the canonical apex host so the manual session cookie is shared
    // consistently by login and dashboard navigation.
    if (incoming.hostname === "www.bitrade.store" && !incoming.pathname.startsWith("/api/")) {
      const canonical = new URL(request.url);
      canonical.hostname = "bitrade.store";
      return Response.redirect(canonical.toString(), 308);
    }

    if (incoming.pathname === MARKET_PREFIX || incoming.pathname.startsWith(MARKET_PREFIX + "/")) {
      if (request.method !== "GET") {
        return new Response(JSON.stringify({ error: "Method not allowed" }), {
          status: 405,
          headers: { "content-type": "application/json; charset=utf-8", "cache-control": "no-store" }
        });
      }

      const upstreamPath = incoming.pathname.slice(MARKET_PREFIX.length) || "/";
      let upstreamBase = null;
      if (BINANCE_MARKET_PATHS.has(upstreamPath)) upstreamBase = "https://fapi.binance.com";
      if (upstreamPath.startsWith("/bybit/")) {
        const bybitPath = upstreamPath.slice("/bybit".length);
        if (BYBIT_MARKET_PATHS.has(bybitPath)) upstreamBase = "https://api.bybit.com";
      }
      if (upstreamPath.startsWith("/okx/")) {
        const okxPath = upstreamPath.slice("/okx".length);
        if (OKX_MARKET_PATHS.has(okxPath)) upstreamBase = "https://www.okx.com";
      }
      const resolvedPath = upstreamPath.startsWith("/bybit/")
        ? upstreamPath.slice("/bybit".length)
        : upstreamPath.startsWith("/okx/")
          ? upstreamPath.slice("/okx".length)
          : upstreamPath;

      if (!upstreamBase) {
        return new Response(JSON.stringify({ error: "Market endpoint not allowed" }), {
          status: 404,
          headers: { "content-type": "application/json; charset=utf-8", "cache-control": "no-store" }
        });
      }

      try {
        const target = new URL(upstreamBase + resolvedPath);
        target.search = incoming.search;
        const upstream = await fetch(target.toString(), {
          method: "GET",
          headers: { "accept": "application/json", "user-agent": "BITRADE-Market-Feed/1.0" },
          cf: { cacheTtl: 0, cacheEverything: false }
        });
        const headers = new Headers(upstream.headers);
        headers.set("cache-control", "no-store, no-cache, must-revalidate");
        headers.set("content-type", "application/json; charset=utf-8");
        headers.delete("content-length");
        return new Response(upstream.body, {
          status: upstream.status,
          statusText: upstream.statusText,
          headers
        });
      } catch (error) {
        return new Response(JSON.stringify({
          error: "Market data upstream unavailable",
          detail: String(error && error.message || error)
        }), {
          status: 502,
          headers: { "content-type": "application/json; charset=utf-8", "cache-control": "no-store" }
        });
      }
    }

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
        const upstream = await fetch(new Request(target.toString(), init));
        const responseHeaders = new Headers(upstream.headers);

        // The account API originally sets a host-only cookie. Normalize it to
        // the site domain so Safari carries the same Manual session between
        // apex and www hostnames.
        const setCookies = typeof upstream.headers.getSetCookie === "function"
          ? upstream.headers.getSetCookie()
          : [upstream.headers.get("set-cookie")].filter(Boolean);
        if (setCookies.length) {
          responseHeaders.delete("set-cookie");
          for (const value of setCookies) {
            const normalized = value
              .replace(/;\s*Domain=[^;]*/ig, "")
              .replace(/;\s*Path=[^;]*/ig, "")
              .replace(/;\s*SameSite=[^;]*/ig, "")
              + "; Domain=bitrade.store; Path=/; SameSite=Lax";
            responseHeaders.append("Set-Cookie", normalized);
          }
        }

        // Upgrade an already-active host-only session to the shared domain
        // cookie when the browser requests its authenticated snapshot. Never
        // recreate a cookie on logout.
        const isLogout = incoming.pathname === USER_PREFIX + "/auth/logout";
        if (!isLogout && incoming.pathname === USER_PREFIX + "/bootstrap") {
          const cookieHeader = request.headers.get("cookie") || "";
          const session = cookieHeader.split(";").map(x => x.trim())
            .find(x => x.startsWith("bit_session="));
          if (session) {
            responseHeaders.append(
              "Set-Cookie",
              session + "; Domain=bitrade.store; Path=/; HttpOnly; Secure; SameSite=Lax; Max-Age=2592000"
            );
          }
        }

        responseHeaders.set("cache-control", "no-store");
        return new Response(upstream.body, {
          status: upstream.status,
          statusText: upstream.statusText,
          headers: responseHeaders
        });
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
