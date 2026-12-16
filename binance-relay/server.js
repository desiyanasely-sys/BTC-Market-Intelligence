import http from "node:http";

const PORT = Number(process.env.PORT || 10000);
const TOKEN = process.env.RELAY_TOKEN;
const BINANCE = "https://fapi.binance.com";
const TIMEOUT_MS = 8000;

const allowed = new Map([
  ["/fapi/v1/ticker/24hr", new Set(["symbol"])],
  ["/fapi/v1/openInterest", new Set(["symbol"])],
  ["/fapi/v1/premiumIndex", new Set(["symbol"])],
  ["/futures/data/openInterestHist", new Set(["symbol", "period", "limit"])],
  ["/futures/data/globalLongShortAccountRatio", new Set(["symbol", "period", "limit"])],
  ["/fapi/v1/klines", new Set(["symbol", "interval", "limit"])]
]);

function json(res, status, body) {
  res.writeHead(status, {
    "content-type": "application/json; charset=utf-8",
    "cache-control": "no-store",
    "x-content-type-options": "nosniff"
  });
  res.end(JSON.stringify(body));
}

function authorized(req) {
  return !!TOKEN && (req.headers.authorization || "") === `Bearer ${TOKEN}`;
}

http.createServer(async (req, res) => {
  const url = new URL(req.url || "/", "http://localhost");

  if (req.method !== "GET") {
    return json(res, 405, { error: "method_not_allowed" });
  }

  if (url.pathname === "/health") {
    return json(res, 200, {
      ok: true,
      service: "btc-binance-relay",
      source: "Binance Futures"
    });
  }

  if (!authorized(req)) {
    return json(res, 401, { error: "unauthorized" });
  }

  const path = url.pathname.startsWith("/binance")
    ? url.pathname.slice("/binance".length)
    : url.pathname;
  const params = allowed.get(path);

  if (!params) {
    return json(res, 404, { error: "endpoint_not_allowed" });
  }

  for (const key of url.searchParams.keys()) {
    if (!params.has(key)) {
      return json(res, 400, { error: "query_parameter_not_allowed", key });
    }
  }

  if (url.searchParams.get("symbol") !== "BTCUSDT") {
    return json(res, 400, { error: "only_BTCUSDT_is_allowed" });
  }

  if (path === "/futures/data/openInterestHist") {
    const period = url.searchParams.get("period");
    const limit = url.searchParams.get("limit") || "";
    if (period !== "1h" || !["3", "25"].includes(limit)) {
      return json(res, 400, { error: "invalid_open_interest_parameters" });
    }
  }

  if (path === "/futures/data/globalLongShortAccountRatio") {
    const period = url.searchParams.get("period");
    const limit = url.searchParams.get("limit") || "";
    if (period !== "1h" || limit !== "1") {
      return json(res, 400, { error: "invalid_long_short_ratio_parameters" });
    }
  }

  if (path === "/fapi/v1/klines") {
    const interval = url.searchParams.get("interval") || "";
    const limit = url.searchParams.get("limit") || "";
    const validIntervals = ["5m", "15m", "1h", "4h", "1d"];
    const validLimits = ["3", "120", "240", "260"];
    if (!validIntervals.includes(interval) || !validLimits.includes(limit)) {
      return json(res, 400, { error: "invalid_kline_parameters" });
    }
  }

  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), TIMEOUT_MS);

  try {
    const upstream = await fetch(BINANCE + path + url.search, {
      headers: {
        accept: "application/json",
        "user-agent": "BTC-Market-Intelligence-Relay/1.0"
      },
      signal: controller.signal,
      cache: "no-store"
    });

    const body = await upstream.text();
    res.writeHead(upstream.status, {
      "content-type": upstream.headers.get("content-type") || "application/json",
      "cache-control": "no-store",
      "x-relay-upstream": "binance-futures"
    });
    res.end(body);
  } catch (error) {
    json(res, 502, {
      error: error?.name === "AbortError" ? "binance_timeout" : "binance_connection_failed",
      message: String(error?.message || error)
    });
  } finally {
    clearTimeout(timer);
  }
}).listen(PORT, "0.0.0.0", () => {
  console.log(`Binance relay listening on ${PORT}`);
});
