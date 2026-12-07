-- ============================================================================
-- SutraFlow Trading Desk — Supabase Zero-Knowledge Schema & Strict RLS
-- Stores ONLY AES-256-GCM encrypted vault envelopes (never plaintext API keys).
-- ============================================================================

create extension if not exists "pgcrypto";

-- 1. User Profiles & Commercial License Tier
create table if not exists public.sutra_profiles (
  id uuid primary key references auth.users(id) on delete cascade,
  email text not null,
  role text not null default 'user' check (role in ('user', 'master')),
  license_tier text not null default 'TRIAL_BYOK',
  license_key_masked text default '',
  accepted_disclaimer boolean not null default false,
  disclaimer_ts timestamptz,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now()
);

alter table public.sutra_profiles enable row level security;

drop policy if exists "Users can read own profile" on public.sutra_profiles;
create policy "Users can read own profile"
  on public.sutra_profiles for select
  using (auth.uid() = id);

drop policy if exists "Users can insert own profile" on public.sutra_profiles;
create policy "Users can insert own profile"
  on public.sutra_profiles for insert
  with check (auth.uid() = id);

drop policy if exists "Users can update own profile" on public.sutra_profiles;
create policy "Users can update own profile"
  on public.sutra_profiles for update
  using (auth.uid() = id)
  with check (auth.uid() = id);

-- 2. Zero-Knowledge Encrypted BYOK Vaults (AES-256-GCM + PBKDF2)
create table if not exists public.sutra_vaults (
  user_id uuid primary key references auth.users(id) on delete cascade,
  version int not null default 1,
  kdf text not null default 'PBKDF2-HMAC-SHA256',
  iterations int not null default 600000,
  cipher text not null default 'AES-256-GCM',
  salt_b64 text not null,
  nonce_b64 text not null,
  ciphertext_b64 text not null,
  updated_at timestamptz not null default now()
);

alter table public.sutra_vaults enable row level security;

drop policy if exists "Users can read own encrypted vault" on public.sutra_vaults;
create policy "Users can read own encrypted vault"
  on public.sutra_vaults for select
  using (auth.uid() = user_id);

drop policy if exists "Users can upsert own encrypted vault" on public.sutra_vaults;
create policy "Users can upsert own encrypted vault"
  on public.sutra_vaults for insert
  with check (auth.uid() = user_id);

drop policy if exists "Users can update own encrypted vault" on public.sutra_vaults;
create policy "Users can update own encrypted vault"
  on public.sutra_vaults for update
  using (auth.uid() = user_id)
  with check (auth.uid() = user_id);

drop policy if exists "Users can delete own encrypted vault" on public.sutra_vaults;
create policy "Users can delete own encrypted vault"
  on public.sutra_vaults for delete
  using (auth.uid() = user_id);

-- 3. Commercial License Registry (Managed by Master / Stripe Webhook)
create table if not exists public.sutra_licenses (
  license_key text primary key,
  tier text not null check (tier in ('TRIAL', 'PRO', 'DESK', 'INSTITUTIONAL', 'FOUNDER')),
  active boolean not null default true,
  redeemed_by uuid references auth.users(id) on delete set null,
  redeemed_at timestamptz,
  created_at timestamptz not null default now()
);

alter table public.sutra_licenses enable row level security;

drop policy if exists "Users can view their redeemed license" on public.sutra_licenses;
create policy "Users can view their redeemed license"
  on public.sutra_licenses for select
  using (auth.uid() = redeemed_by);

-- 4. Self-Service Account & Data Deletion RPC (Apple 5.1.1(v) & GDPR)
create or replace function public.delete_my_sutra_data()
returns void
language plpgsql
security definer
as $$
begin
  delete from public.sutra_vaults where user_id = auth.uid();
  delete from public.sutra_profiles where id = auth.uid();
end;
$$;
