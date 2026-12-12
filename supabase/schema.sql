-- BTC Market Intelligence: secure cloud persistence for paper-trading history
-- Run this file in Supabase SQL Editor after creating the project.
-- All rows are private to the authenticated Supabase user (RLS).

create table if not exists public.paper_trade_accounts (
  user_id uuid primary key references auth.users(id) on delete cascade,
  balance numeric(20,8) not null default 10000,
  updated_at timestamptz not null default now()
);

create table if not exists public.paper_trades (
  user_id uuid not null references auth.users(id) on delete cascade,
  id text not null,
  payload jsonb not null,
  updated_at timestamptz not null default now(),
  primary key (user_id, id)
);

create table if not exists public.paper_observations (
  user_id uuid not null references auth.users(id) on delete cascade,
  id text not null,
  payload jsonb not null,
  updated_at timestamptz not null default now(),
  primary key (user_id, id)
);

alter table public.paper_trade_accounts enable row level security;
alter table public.paper_trades enable row level security;
alter table public.paper_observations enable row level security;

drop policy if exists "Users manage their own paper account" on public.paper_trade_accounts;
create policy "Users manage their own paper account"
  on public.paper_trade_accounts for all
  to authenticated
  using (auth.uid() = user_id)
  with check (auth.uid() = user_id);

drop policy if exists "Users manage their own paper trades" on public.paper_trades;
create policy "Users manage their own paper trades"
  on public.paper_trades for all
  to authenticated
  using (auth.uid() = user_id)
  with check (auth.uid() = user_id);

drop policy if exists "Users manage their own observations" on public.paper_observations;
create policy "Users manage their own observations"
  on public.paper_observations for all
  to authenticated
  using (auth.uid() = user_id)
  with check (auth.uid() = user_id);

create index if not exists paper_trades_user_updated_idx
  on public.paper_trades (user_id, updated_at desc);
create index if not exists paper_observations_user_updated_idx
  on public.paper_observations (user_id, updated_at desc);

