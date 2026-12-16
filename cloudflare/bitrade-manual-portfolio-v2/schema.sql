CREATE TABLE IF NOT EXISTS manual_accounts (
  user_id TEXT PRIMARY KEY,
  initial_balance REAL NOT NULL DEFAULT 10000 CHECK(initial_balance >= 0),
  balance REAL NOT NULL DEFAULT 10000 CHECK(balance >= 0),
  version INTEGER NOT NULL DEFAULT 0,
  created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
  updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS manual_trades (
  user_id TEXT NOT NULL REFERENCES manual_accounts(user_id) ON DELETE CASCADE,
  trade_id TEXT NOT NULL,
  status TEXT NOT NULL,
  payload TEXT NOT NULL CHECK(json_valid(payload)),
  updated_at INTEGER NOT NULL DEFAULT 0,
  created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
  PRIMARY KEY(user_id, trade_id)
);

CREATE TABLE IF NOT EXISTS manual_mutations (
  id TEXT PRIMARY KEY,
  user_id TEXT NOT NULL REFERENCES manual_accounts(user_id) ON DELETE CASCADE,
  balance_delta REAL NOT NULL,
  expected_version INTEGER NOT NULL,
  created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS manual_ledger (
  id TEXT PRIMARY KEY,
  user_id TEXT NOT NULL REFERENCES manual_accounts(user_id) ON DELETE CASCADE,
  event_type TEXT NOT NULL,
  amount REAL NOT NULL,
  balance_after REAL NOT NULL,
  reference_id TEXT,
  detail_json TEXT NOT NULL DEFAULT '{}',
  created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX IF NOT EXISTS idx_manual_trades_user_updated ON manual_trades(user_id, updated_at DESC);
CREATE INDEX IF NOT EXISTS idx_manual_ledger_user_created ON manual_ledger(user_id, created_at DESC);
