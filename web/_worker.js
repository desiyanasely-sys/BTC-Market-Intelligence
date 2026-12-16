const UPSTREAM = "https://btc-market-intelligence.desiyanasely.workers.dev";
const PREFIX = "/api/btc-market-intelligence";
const USER_API = "https://bit-user-api.desiyanasely.workers.dev";

const MARKET_PREFIX = "/api/market";
const OKX_BASE = "https://www.okx.com";
const OKX_INST = "BTC-USDT-SWAP";
const BINANCE_MARKET_PATHS = new Set([
  "/fapi/v1/klines",
  "/fapi/v1/ticker/24hr",
  "/fapi/v1/openInterest",
  "/fapi/v1/premiumIndex",
  "/futures/data/openInterestHist",
  "/futures/data/globalLongShortAccountRatio"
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
      if (!BINANCE_MARKET_PATHS.has(upstreamPath)) {
        return new Response(JSON.stringify({ error: "Market endpoint not allowed" }), {
          status: 404,
          headers: { "content-type": "application/json; charset=utf-8", "cache-control": "no-store" }
        });
      }

      const params = incoming.searchParams;
      const limit = Math.max(1, Math.min(300, Number(params.get("limit") || 100)));
      const instrument = OKX_INST;
      let okxPath = "";
      const query = new URLSearchParams({ instId: instrument });
      if (upstreamPath === "/fapi/v1/ticker/24hr") {
        okxPath = "/api/v5/market/ticker";
      } else if (upstreamPath === "/fapi/v1/openInterest") {
        okxPath = "/api/v5/public/open-interest";
        query.set("instType", "SWAP");
      } else if (upstreamPath === "/fapi/v1/premiumIndex") {
        okxPath = "/api/v5/public/funding-rate";
      } else if (upstreamPath === "/futures/data/openInterestHist") {
        okxPath = "/api/v5/rubik/stat/contracts/open-interest-history";
        query.set("period", "1H");
        query.set("limit", String(limit));
      } else if (upstreamPath === "/futures/data/globalLongShortAccountRatio") {
        okxPath = "/api/v5/rubik/stat/contracts/long-short-account-ratio-contract";
        query.set("period", "1H");
        query.set("limit", "1");
      } else if (upstreamPath === "/fapi/v1/klines") {
        okxPath = "/api/v5/market/candles";
        const interval = params.get("interval") || "15m";
        const bars = { "5m": "5m", "15m": "15m", "1h": "1H", "4h": "4H", "1d": "1D" };
        query.set("bar", bars[interval] || "15m");
        query.set("limit", String(limit));
      } else {
        return new Response(JSON.stringify({ error: "This market metric is not supported by the OKX public adapter" }), {
          status: 501,
          headers: { "content-type": "application/json; charset=utf-8", "cache-control": "no-store" }
        });
      }

      try {
        const target = new URL(OKX_BASE + okxPath);
        target.search = query.toString();
        const upstream = await fetch(target.toString(), {
          method: "GET",
          headers: { "accept": "application/json", "user-agent": "BITRADE-OKX-Market-Feed/1.0" },
          cf: { cacheTtl: 0, cacheEverything: false }
        });
        const payload = await upstream.json();
        if (!upstream.ok || payload?.code !== "0") {
          return new Response(JSON.stringify({
            error: "OKX market data request failed",
            status: upstream.status,
            code: payload?.code || null,
            detail: payload?.msg || "Unexpected OKX response"
          }), {
            status: upstream.ok ? 502 : upstream.status,
            headers: { "content-type": "application/json; charset=utf-8", "cache-control": "no-store" }
          });
        }

        const rows = Array.isArray(payload.data) ? payload.data : [];
        let result = null;
        if (upstreamPath === "/fapi/v1/ticker/24hr") {
          const t = rows[0];
          if (t) {
            const last = Number(t.last), open = Number(t.open24h);
            result = {
              symbol: "BTCUSDT",
              lastPrice: t.last,
              priceChangePercent: open > 0 ? String((last / open - 1) * 100) : null,
              quoteVolume: String(Number(t.volCcy24h || 0) * last),
              closeTime: Number(t.ts || Date.now())
            };
          }
        } else if (upstreamPath === "/fapi/v1/openInterest") {
          const oi = rows[0];
          if (oi) result = {
            symbol: "BTCUSDT",
            openInterest: oi.oiCcy || oi.oi,
            openInterestCurrency: oi.oiCcy || null,
            openInterestContracts: oi.oi || null,
            openInterestUsd: oi.oiUsd || null,
            time: oi.ts
          };
        } else if (upstreamPath === "/fapi/v1/premiumIndex") {
          const f = rows[0];
          if (f) result = { symbol: "BTCUSDT", lastFundingRate: f.fundingRate, nextFundingTime: f.nextFundingTime };
        } else if (upstreamPath === "/futures/data/openInterestHist") {
          result = rows.map(x => {
            const row = Array.isArray(x)
              ? { ts: x[0], oi: x[1], oiCcy: x[2], oiUsd: x[3] }
              : x;
            const oiCurrency = row.oiCcy || null;
            const oiContracts = row.oi || null;
            return {
              symbol: "BTCUSDT",
              sumOpenInterest: oiCurrency || oiContracts,
              sumOpenInterestCurrency: oiCurrency,
              sumOpenInterestContracts: oiContracts,
              sumOpenInterestValue: row.oiUsd || null,
              timestamp: Number(row.ts || row.timestamp)
            };
          }).filter(x => Number.isFinite(x.timestamp) && Number(x.sumOpenInterest) > 0).reverse();
        } else if (upstreamPath === "/futures/data/globalLongShortAccountRatio") {
          const row = rows[0];
          if (row) {
            // OKX returns the contract long/short ratio, not separate account percentages.
            // Derive normalized shares for the existing dashboard response contract.
            const values = Array.isArray(row)
              ? { timestamp: row[0], longShortRatio: row[1] }
              : row;
            const ratio = Number(values.longShortRatio);
            if (Number.isFinite(ratio) && ratio > 0) {
              result = [{
                symbol: "BTCUSDT",
                longShortRatio: String(ratio),
                longAccount: String(ratio / (1 + ratio)),
                shortAccount: String(1 / (1 + ratio)),
                timestamp: Number(values.ts || values.timestamp || Date.now())
              }];
            }
          }
        } else if (upstreamPath === "/fapi/v1/klines") {
          const interval = params.get("interval") || "15m";
          const ms = { "5m": 300000, "15m": 900000, "1h": 3600000, "4h": 14400000, "1d": 86400000 }[interval] || 900000;
          result = rows.map(k => {
            const ts = Number(k[0]);
            return [ts, k[1], k[2], k[3], k[4], k[6] || k[5], ts + ms - 1, k[7] || "0", 0, k[5] || "0", k[7] || "0", k[8] || "0"];
          }).reverse();
        }

        const headers = new Headers({
          "content-type": "application/json; charset=utf-8",
          "cache-control": "no-store, no-cache, must-revalidate"
        });
        return new Response(JSON.stringify(result), { status: 200, headers });
      } catch (error) {
        return new Response(JSON.stringify({
          error: "OKX market data upstream unavailable",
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
