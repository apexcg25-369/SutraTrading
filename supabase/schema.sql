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

-- Prevent authenticated users from self-promoting role or license_tier.
create or replace function public.prevent_profile_privilege_escalation()
returns trigger
language plpgsql
security definer
set search_path = public
as $$
begin
  if auth.role() = 'authenticated' then
    new.role := old.role;
    new.license_tier := old.license_tier;
    new.license_key_masked := old.license_key_masked;
  end if;
  new.updated_at := now();
  return new;
end;
$$;

drop trigger if exists trg_prevent_profile_escalation on public.sutra_profiles;
create trigger trg_prevent_profile_escalation
  before update on public.sutra_profiles
  for each row
  execute function public.prevent_profile_privilege_escalation();

-- Lock default inserts to standard user / TRIAL_BYOK for authenticated role.
create or replace function public.force_default_profile_role()
returns trigger
language plpgsql
security definer
set search_path = public
as $$
begin
  if auth.role() = 'authenticated' then
    new.role := 'user';
    new.license_tier := 'TRIAL_BYOK';
    new.license_key_masked := '';
  end if;
  return new;
end;
$$;

drop trigger if exists trg_force_default_profile_role on public.sutra_profiles;
create trigger trg_force_default_profile_role
  before insert on public.sutra_profiles
  for each row
  execute function public.force_default_profile_role();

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

-- 4. Server-Side License Redemption RPC (no service_role needed on client)
create or replace function public.redeem_sutra_license(p_license_key text)
returns jsonb
language plpgsql
security definer
set search_path = public
as $$
declare
  v_uid uuid := auth.uid();
  v_lic public.sutra_licenses%rowtype;
  v_clean text := upper(trim(coalesce(p_license_key, '')));
  v_masked text;
begin
  if v_uid is null then
    return jsonb_build_object('ok', false, 'error', 'Authentication required.');
  end if;

  select * into v_lic
    from public.sutra_licenses
   where license_key = v_clean
     and active = true
   for update;

  if not found then
    return jsonb_build_object('ok', false, 'error', 'License key not found or inactive.');
  end if;

  if v_lic.redeemed_by is not null and v_lic.redeemed_by <> v_uid then
    return jsonb_build_object('ok', false, 'error', 'License key already redeemed by another account.');
  end if;

  update public.sutra_licenses
     set redeemed_by = v_uid,
         redeemed_at = coalesce(redeemed_at, now())
   where license_key = v_clean;

  v_masked := left(v_clean, 10) || '****' || right(v_clean, 4);

  update public.sutra_profiles
     set license_tier = v_lic.tier,
         license_key_masked = v_masked,
         updated_at = now()
   where id = v_uid;

  return jsonb_build_object(
    'ok', true,
    'valid', true,
    'tier', v_lic.tier,
    'status', 'active',
    'key_masked', v_masked,
    'label', 'SutraFlow ' || initcap(lower(v_lic.tier)) || ' License'
  );
end;
$$;

-- 5. Self-Service Account & Data Deletion RPC (Apple 5.1.1(v) & GDPR)
create or replace function public.delete_my_sutra_data()
returns void
language plpgsql
security definer
set search_path = public
as $$
begin
  delete from public.sutra_vaults where user_id = auth.uid();
  delete from public.sutra_profiles where id = auth.uid();
end;
$$;
