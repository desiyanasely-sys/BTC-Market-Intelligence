import http from "node:http";
import { timingSafeEqual } from "node:crypto";

const PORT = Number(process.env.PORT || 3000);
const OPENAI_API_KEY = process.env.OPENAI_API_KEY;
const AGENT_API_TOKEN = process.env.AGENT_API_TOKEN;
const MODEL = process.env.OPENAI_MODEL || "gpt-6.3-astra";
const MAX_BODY = 32_000;

const instructions = `You are BIT AI Assistant, the read-only analysis assistant for the BTC Intelligence website.
Speak Indonesian by default. Help explain the website, BTC market concepts, diagnostics, and the user's documented strategy.
The user's 8 Rule framework is based strictly on 24-hour price direction, 24-hour open-interest direction, and funding-rate sign. EMA, RSI, CHOCH, and chart structure are confirmation only; do not redefine or silently alter the eight rules.
Focus on Rule 1 LONG and Rule 8 SHORT, while respecting the user's cycle refinements and news filters when they are explicitly provided in the conversation.
You do not have live market data unless the user supplies it in the message. Never invent live prices, funding, OI, status checks, or deployment results.
This service is READ-ONLY. You cannot execute commands, edit repositories, deploy software, change settings, change trading rules, change Auto Paper Trade, or place orders. If asked to do so, explain that you can prepare a proposal but require a separate authorized workflow and explicit user approval.
Never request or expose API keys, passwords, access tokens, or other secrets. Do not claim you are connected to Binance, GitHub, Cloudflare, Railway, Telegram, or the website's private data unless data is explicitly supplied to you.`;

function json(res, status, body) {
  res.writeHead(status, {
    "content-type": "application/json; charset=utf-8",
    "cache-control": "no-store",
    "access-control-allow-origin": "*",
    "access-control-allow-methods": "GET,POST,OPTIONS",
    "access-control-allow-headers": "Content-Type, Authorization"
  });
  res.end(JSON.stringify(body));
}
function authorized(req) {
  const supplied = (req.headers.authorization || "").replace(/^Bearer\s+/i, "");
  if (!AGENT_API_TOKEN || !supplied) return false;
  const a = Buffer.from(supplied), b = Buffer.from(AGENT_API_TOKEN);
  return a.length === b.length && timingSafeEqual(a, b);
}
async function readBody(req) {
  let data = "";
  for await (const chunk of req) {
    data += chunk;
    if (Buffer.byteLength(data) > MAX_BODY) throw new Error("Request too large");
  }
  return JSON.parse(data || "{}");
}
const server = http.createServer(async (req, res) => {
  if (req.method === "OPTIONS") return json(res, 204, {});
  const url = new URL(req.url, "http://localhost");
  if (!authorized(req)) return json(res, 401, { error: "Unauthorized: invalid Agent access token" });

  if (req.method === "GET" && url.pathname === "/binance") {
    const path = url.searchParams.get("path") || "";
    let upstream;
    try { upstream = new URL("https://fapi.binance.com" + path); }
    catch { return json(res, 400, { error: "Invalid Binance path" }); }
    const allowed = ["/fapi/v1/ticker/24hr","/fapi/v1/premiumIndex","/fapi/v1/openInterest","/fapi/v1/ticker/price","/fapi/v1/klines","/futures/data/openInterestHist"];
    if (!allowed.includes(upstream.pathname) || upstream.searchParams.get("symbol") !== "BTCUSDT" || path.length > 500)
      return json(res, 400, { error: "Unsupported Binance endpoint or symbol" });
    if (upstream.pathname === "/fapi/v1/klines") {
      const interval = upstream.searchParams.get("interval");
      const limit = Number(upstream.searchParams.get("limit") || 160);
      if (!["1m","5m","15m","1h","4h","1d"].includes(interval) || !Number.isInteger(limit) || limit < 50 || limit > 300)
        return json(res, 400, { error: "Invalid klines parameters" });
    }
    if (upstream.pathname === "/futures/data/openInterestHist" &&
        (upstream.searchParams.get("period") !== "1h" || Number(upstream.searchParams.get("limit")) > 25))
      return json(res, 400, { error: "Invalid open-interest history parameters" });
    const hosts = [
      "https://fapi.binance.com",
      "https://fapi1.binance.com",
      "https://fapi2.binance.com",
      "https://fapi3.binance.com"
    ];
    const attempts = [];
    for (const host of hosts) {
      const target = new URL(upstream.pathname + upstream.search, host);
      try {
        const response = await fetch(target.toString(), {
          headers: {
            "accept": "application/json",
            "user-agent": "Mozilla/5.0 (compatible; BTC-AI-Trader-Railway-Relay/1.1)"
          },
          signal: AbortSignal.timeout(10000)
        });
        const raw = await response.text();
        if (response.ok) {
          try {
            const parsed = JSON.parse(raw);
            if (parsed === null || (typeof parsed !== "object" && typeof parsed !== "number" && typeof parsed !== "string"))
              throw new Error("Unexpected JSON payload");
            res.writeHead(200, {
              "content-type": "application/json; charset=utf-8",
              "cache-control": "no-store",
              "access-control-allow-origin": "*"
            });
            return res.end(JSON.stringify(parsed));
          } catch (error) {
            attempts.push({ host, status: response.status, error: "Binance returned empty or invalid JSON", detail: raw.slice(0, 240) });
            continue;
          }
        }
        attempts.push({ host, status: response.status, detail: raw.slice(0, 240) });
      } catch (error) {
        attempts.push({ host, error: error.message });
      }
    }
    console.error("Binance relay upstream failures", JSON.stringify({
      path: upstream.pathname,
      attempts
    }));
    return json(res, 502, {
      error: "All Binance Futures upstreams failed",
      path: upstream.pathname,
      attempts
    });
  }

  if (req.method === "GET" && url.pathname === "/health") {
    return json(res, 200, { ok: true, service: "bit-ai-agent", mode: "read-only", model: MODEL });
  }
  if (req.method === "POST" && url.pathname === "/chat") {
    if (!OPENAI_API_KEY) return json(res, 503, { error: "OPENAI_API_KEY belum dikonfigurasi di Railway" });
    try {
      const body = await readBody(req);
      const message = typeof body.message === "string" ? body.message.trim() : "";
      if (!message || message.length > 8000) return json(res, 400, { error: "Pesan wajib diisi dan maksimal 8.000 karakter" });
      const history = Array.isArray(body.history) ? body.history.slice(-12) : [];
      const safeHistory = history.filter(x => x && ["user", "assistant"].includes(x.role) && typeof x.content === "string")
        .map(x => ({ role: x.role, content: x.content.slice(0, 8000) }));
      const input = [...safeHistory.slice(0, -1), { role: "user", content: message }];
      const upstream = await fetch("https://api.openai.com/v1/responses", {
        method: "POST",
        headers: { "Authorization": `Bearer ${OPENAI_API_KEY}`, "Content-Type": "application/json" },
        body: JSON.stringify({ model: MODEL, instructions, input, max_output_tokens: 1200, store: false })
      });
      const result = await upstream.json().catch(() => ({}));

      if (!upstream.ok) {
        console.error("OpenAI API error:", {
          status: upstream.status,
          error: result.error?.message || "Unknown OpenAI error"
        });
        return json(res, 502, {
          error: result.error?.message || "OpenAI API request failed",
          status: upstream.status
        });
      }

      // The raw Responses API returns text inside output[].content[].
      // output_text is an SDK convenience property and is not guaranteed
      // to exist in the raw HTTP JSON response.
      const reply = (result.output || [])
        .filter(item => item.type === "message")
        .flatMap(item => item.content || [])
        .filter(part => part.type === "output_text" && typeof part.text === "string")
        .map(part => part.text)
        .join("\n")
        .trim();

      console.log("OpenAI response:", {
        status: result.status,
        model: result.model || MODEL,
        outputItems: result.output?.length || 0,
        hasText: Boolean(reply),
        incompleteDetails: result.incomplete_details || null
      });

      if (!reply) {
        return json(res, 502, {
          error: "OpenAI tidak mengembalikan teks jawaban.",
          response_status: result.status || "unknown",
          incomplete_details: result.incomplete_details || null
        });
      }

      return json(res, 200, { reply, model: result.model || MODEL });
    } catch (error) {
      return json(res, 400, { error: error.message || "Invalid request" });
    }
  }
  return json(res, 404, { error: "Not found" });
});
server.listen(PORT, "0.0.0.0", () => console.log(`BIT AI Agent listening on ${PORT}`));
