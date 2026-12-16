const COOKIE = "bit_session";
const SESSION_TTL = 30 * 24 * 60 * 60;
const INITIAL_BALANCE = 10000;
const json = (data, status = 200, headers = {}) => new Response(JSON.stringify(data), {
  status,
  headers: { "content-type": "application/json; charset=utf-8", "cache-control": "no-store, no-cache, must-revalidate", "pragma": "no-cache", ...headers }
});
const getCookie = request => {
  const item = (request.headers.get("cookie") || "").split(";").map(value => value.trim()).find(value => value.startsWith(COOKIE + "="));
  return item ? item.slice(COOKIE.length + 1) : null;
};
const setCookie = token => COOKIE + "=" + token + "; Path=/; HttpOnly; Secure; SameSite=Lax; Max-Age=" + (token ? SESSION_TTL : 0);
const randomHex = length => {
  const bytes = crypto.getRandomValues(new Uint8Array(length));
  return [...bytes].map(value => value.toString(16).padStart(2, "0")).join("");
};
async function derivePassword(password, saltHex) {
  const salt = saltHex ? Uint8Array.from(saltHex.match(/.{2}/g).map(value => parseInt(value, 16))) : crypto.getRandomValues(new Uint8Array(16));
  const key = await crypto.subtle.importKey("raw", new TextEncoder().encode(password), "PBKDF2", false, ["deriveBits"]);
  const bits = await crypto.subtle.deriveBits({ name: "PBKDF2", salt, iterations: 100000, hash: "SHA-256" }, key, 256);
  return {
    hash: [...new Uint8Array(bits)].map(value => value.toString(16).padStart(2, "0")).join(""),
    salt: [...salt].map(value => value.toString(16).padStart(2, "0")).join("")
  };
}
const timingSafeEqual = (left, right) => {
  if (!left || !right || left.length !== right.length) return false;
  let mismatch = 0;
  for (let index = 0; index < left.length; index++) mismatch |= left.charCodeAt(index) ^ right.charCodeAt(index);
  return mismatch === 0;
};
async function findUserByEmail(env, email) {
  return env.AUTH_DB.prepare("SELECT id,email,password_hash,password_salt FROM users WHERE email=? COLLATE NOCASE").bind(email).first();
}
async function getManualAccount(env, userId) {
  return env.PORTFOLIO_DB.prepare("SELECT user_id,initial_balance,balance,version,created_at,updated_at FROM manual_accounts WHERE user_id=?").bind(userId).first();
}
async function ensureManualAccount(env, userId) {
  await env.PORTFOLIO_DB.prepare("INSERT OR IGNORE INTO manual_accounts(user_id,initial_balance,balance,version) VALUES(?,?,?,0)").bind(userId, INITIAL_BALANCE, INITIAL_BALANCE).run();
  const account = await getManualAccount(env, userId);
  if (!account || !Number.isFinite(Number(account.balance)) || Number(account.balance) < 0) throw new Error("Manual portfolio account could not be initialized.");
  await env.PORTFOLIO_DB.prepare("INSERT OR IGNORE INTO manual_ledger(id,user_id,event_type,amount,balance_after,reference_id,detail_json) VALUES(?,?,?,?,?,?,?)").bind(
    "initial-" + userId, userId, "INITIAL_BALANCE", INITIAL_BALANCE, INITIAL_BALANCE, null,
    JSON.stringify({ source: "BITRADE_MANUAL_PORTFOLIO_V2" })
  ).run();
  return account;
}
async function readSession(request, env) {
  const token = getCookie(request);
  if (!token) return null;
  const user = await env.AUTH_DB.prepare(
    "SELECT s.user_id AS id,u.email FROM user_sessions s JOIN users u ON u.id=s.user_id WHERE s.token=? AND s.expires_at>?"
  ).bind(token, Math.floor(Date.now() / 1000)).first();
  return user ? { id: user.id, email: user.email, token } : null;
}
async function createSession(user, env) {
  const token = randomHex(32);
  await env.AUTH_DB.prepare("INSERT INTO user_sessions(token,user_id,expires_at) VALUES(?,?,?)").bind(
    token, user.id, Math.floor(Date.now() / 1000) + SESSION_TTL
  ).run();
  await ensureManualAccount(env, user.id);
  return json({ ok: true, user: { id: user.id, email: user.email } }, 200, { "set-cookie": setCookie(token) });
}
async function readPortfolioSnapshot(user, env) {
  const account = await ensureManualAccount(env, user.id);
  const [trades, ledger] = await Promise.all([
    env.PORTFOLIO_DB.prepare("SELECT trade_id AS id,status,payload,updated_at FROM manual_trades WHERE user_id=? ORDER BY updated_at DESC LIMIT 1000").bind(user.id).all(),
    env.PORTFOLIO_DB.prepare("SELECT id,event_type,amount,balance_after,reference_id,detail_json,created_at FROM manual_ledger WHERE user_id=? ORDER BY created_at DESC LIMIT 100").bind(user.id).all()
  ]);
  return {
    ok: true,
    user: { id: user.id, email: user.email },
    account,
    trades: (trades.results || []).map(row => ({ id: row.id, status: row.status, updated_at: row.updated_at, payload: JSON.parse(row.payload) })),
    ledger: (ledger.results || []).map(row => ({ ...row, detail: JSON.parse(row.detail_json || "{}") }))
  };
}
function validateTradeRows(trades) {
  if (!Array.isArray(trades) || trades.length > 50) return false;
  return trades.every(row => {
    if (!row || row.id == null || !row.payload || typeof row.payload !== "object") return false;
    if (String(row.id) !== String(row.payload.id)) return false;
    if (!["OPEN", "CLOSED"].includes(String(row.payload.status || "").toUpperCase())) return false;
    const updatedAt = Number(row.payload.updatedAt || row.payload.exitTime || row.payload.entryTime || 0);
    return Number.isFinite(updatedAt) && updatedAt >= 0;
  });
}
async function applyPortfolioMutation(user, env, body) {
  const mutationId = String(body.mutationId || "");
  const expectedVersion = Number(body.expectedVersion);
  const delta = Number(body.balanceDelta ?? 0);
  const trades = Array.isArray(body.trades) ? body.trades : [];
  if (!/^[A-Za-z0-9_-]{12,100}$/.test(mutationId) || !Number.isSafeInteger(expectedVersion) || expectedVersion < 0 || !Number.isFinite(delta) || !validateTradeRows(trades)) {
    return json({ error: "Invalid manual portfolio mutation." }, 400);
  }
  const db = env.PORTFOLIO_DB;
  const prior = await db.prepare("SELECT id FROM manual_mutations WHERE id=? AND user_id=?").bind(mutationId, user.id).first();
  if (prior) return json({ ok: true, duplicate: true, account: await getManualAccount(env, user.id) });

  const statements = [
    db.prepare(
      "INSERT INTO manual_mutations(id,user_id,balance_delta,expected_version) SELECT ?,?,?,? "
      + "WHERE EXISTS(SELECT 1 FROM manual_accounts WHERE user_id=? AND version=? AND balance+? >= 0) ON CONFLICT(id) DO NOTHING"
    ).bind(mutationId, user.id, delta, expectedVersion, user.id, expectedVersion, delta),
    db.prepare(
      "UPDATE manual_accounts SET balance=balance+?,version=version+1,updated_at=CURRENT_TIMESTAMP "
      + "WHERE user_id=? AND version=? AND EXISTS(SELECT 1 FROM manual_mutations WHERE id=? AND user_id=?)"
    ).bind(delta, user.id, expectedVersion, mutationId, user.id)
  ];

  for (const row of trades) {
    const payload = JSON.stringify(row.payload);
    const status = String(row.payload.status).toUpperCase();
    const updatedAt = Number(row.payload.updatedAt || row.payload.exitTime || row.payload.entryTime || 0);
    statements.push(db.prepare(
      "INSERT INTO manual_trades(user_id,trade_id,status,payload,updated_at) SELECT ?,?,?,?,? "
      + "WHERE EXISTS(SELECT 1 FROM manual_mutations WHERE id=? AND user_id=?) "
      + "AND EXISTS(SELECT 1 FROM manual_accounts WHERE user_id=? AND version=?+1) "
      + "ON CONFLICT(user_id,trade_id) DO UPDATE SET status=excluded.status,payload=excluded.payload,updated_at=excluded.updated_at "
      + "WHERE excluded.updated_at>manual_trades.updated_at OR (excluded.updated_at=manual_trades.updated_at AND manual_trades.status<>'CLOSED' AND excluded.status='CLOSED')"
    ).bind(user.id, String(row.id), status, payload, updatedAt, mutationId, user.id, user.id, expectedVersion));
  }

  statements.push(db.prepare(
    "INSERT OR IGNORE INTO manual_ledger(id,user_id,event_type,amount,balance_after,reference_id,detail_json) "
    + "SELECT ?,?,?,?,balance,?,? FROM manual_accounts WHERE user_id=? AND version=?+1 "
    + "AND EXISTS(SELECT 1 FROM manual_mutations WHERE id=? AND user_id=?)"
  ).bind(
    mutationId, user.id, String(body.eventType || "PAPER_TRADE_UPDATE").slice(0, 60), delta,
    String(body.referenceId || ""), JSON.stringify(body.detail || {}), user.id, expectedVersion, mutationId, user.id
  ));

  const results = await db.batch(statements);
  const mutationWritten = Number(results?.[0]?.meta?.changes || 0);
  const account = await getManualAccount(env, user.id);
  if (!mutationWritten) {
    if (account && Number(account.version) === expectedVersion + 1) return json({ ok: true, duplicate: true, account });
    return json({
      error: "Portfolio changed in another tab or device. Reload the latest Cloudflare balance before retrying.",
      code: "PORTFOLIO_VERSION_CONFLICT",
      account
    }, 409);
  }
  if (!account) throw new Error("Manual portfolio account missing after mutation.");
  return json({ ok: true, duplicate: false, account, savedTrades: trades.length });
}
async function handle(request, env) {
  if (!env.AUTH_DB || !env.PORTFOLIO_DB) return json({ error: "Cloudflare D1 bindings are not configured." }, 503);
  const path = new URL(request.url).pathname;
  const method = request.method;
  if (path === "/health" && method === "GET") {
    const [authCheck, portfolioCheck] = await Promise.all([
      env.AUTH_DB.prepare("SELECT 1 AS ok").first(),
      env.PORTFOLIO_DB.prepare("SELECT 1 AS ok").first()
    ]);
    return json({ ok: authCheck?.ok === 1 && portfolioCheck?.ok === 1, service: "bitrade-manual-portfolio-api", storage: "cloudflare-d1", portfolioVersion: 2 });
  }
  if (path === "/diagnostics" && method === "GET") {
    const [auth, portfolio, tables] = await Promise.all([
      env.AUTH_DB.prepare("SELECT COUNT(*) AS users FROM users").first(),
      env.PORTFOLIO_DB.prepare("SELECT COUNT(*) AS accounts FROM manual_accounts").first(),
      env.PORTFOLIO_DB.prepare("SELECT COUNT(*) AS tables FROM sqlite_master WHERE type='table' AND name LIKE 'manual_%'").first()
    ]);
    return json({ ok: Number(auth?.users) >= 0 && Number(portfolio?.accounts) >= 0 && Number(tables?.tables) >= 4, authUsers: Number(auth?.users || 0), manualAccounts: Number(portfolio?.accounts || 0), manualTables: Number(tables?.tables || 0), storage: "Cloudflare D1 only" });
  }
  if (path === "/auth/signup" && method === "POST") {
    const body = await request.json();
    const email = String(body.email || "").trim().toLowerCase();
    const password = String(body.password || "");
    if (!email.includes("@") || email.includes(" ") || email.startsWith("@") || email.endsWith("@") || !email.split("@")[1].includes(".")) return json({ error: "Format email tidak valid." }, 400);
    
    if (password.length < 8 || password.length > 128) return json({ error: "Password harus 8–128 karakter." }, 400);
    if (await findUserByEmail(env, email)) return json({ error: "Akun sudah ada. Silakan masuk." }, 409);
    const hash = await derivePassword(password);
    const user = { id: crypto.randomUUID(), email };
    await env.AUTH_DB.prepare("INSERT INTO users(id,email,password_hash,password_salt) VALUES(?,?,?,?)").bind(user.id, email, hash.hash, hash.salt).run();
    return createSession(user, env);
  }
  if (path === "/auth/login" && method === "POST") {
    const body = await request.json();
    const email = String(body.email || "").trim().toLowerCase();
    const password = String(body.password || "");
    const user = await findUserByEmail(env, email);
    if (!user) return json({ error: "Email atau password salah.", code: "INVALID_CREDENTIALS" }, 401);
    const supplied = await derivePassword(password, user.password_salt);
    if (!timingSafeEqual(supplied.hash, user.password_hash)) return json({ error: "Email atau password salah.", code: "INVALID_CREDENTIALS" }, 401);
    return createSession({ id: user.id, email: user.email }, env);
  }
  if (path === "/auth/logout" && method === "POST") {
    const token = getCookie(request);
    if (token) await env.AUTH_DB.prepare("DELETE FROM user_sessions WHERE token=?").bind(token).run();
    return json({ ok: true }, 200, { "set-cookie": setCookie("") });
  }
  if (path === "/auth/me" && method === "GET") {
    const user = await readSession(request, env);
    return user ? json({ ok: true, user: { id: user.id, email: user.email } }) : json({ ok: false, user: null, code: "LOGIN_REQUIRED" }, 401);
  }
  if (path === "/bootstrap" && method === "GET") {
    const user = await readSession(request, env);
    if (!user) return json({ error: "Login Portofolio Manual diperlukan.", code: "LOGIN_REQUIRED" }, 401);
    return json(await readPortfolioSnapshot(user, env));
  }
  if (path === "/portfolio/mutation" && method === "POST") {
    const user = await readSession(request, env);
    if (!user) return json({ error: "Login Portofolio Manual diperlukan.", code: "LOGIN_REQUIRED" }, 401);
    return applyPortfolioMutation(user, env, await request.json());
  }
  if (path === "/portfolio" || path.startsWith("/portfolio/") || path === "/observations") {
    return json({ error: "Legacy manual portfolio storage has been retired. Use the Cloudflare D1 v2 portfolio API.", code: "LEGACY_PORTFOLIO_RETIRED" }, 410);
  }
  return json({ error: "Not found" }, 404);
}
export default {
  async fetch(request, env) {
    try {
      return await handle(request, env);
    } catch (error) {
      console.error("BITRADE_MANUAL_PORTFOLIO_API_ERROR", JSON.stringify({
        path: new URL(request.url).pathname,
        message: String(error && error.message || error)
      }));
      return json({ error: "Internal error", detail: String(error && error.message || error) }, 500);
    }
  }
};