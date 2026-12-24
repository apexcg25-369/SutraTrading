// SutraFlow Trading Desk — Stripe Checkout -> Supabase sutra_licenses Webhook
// Deploy as a Supabase Edge Function (server-side ONLY — holds SUPABASE_SERVICE_ROLE_KEY):
//   supabase functions deploy stripe-webhook --no-verify-jwt
// Required Edge Function secrets:
//   STRIPE_WEBHOOK_SECRET, SUPABASE_URL, SUPABASE_SERVICE_ROLE_KEY
//   Optional: STRIPE_PRICE_PRO, STRIPE_PRICE_DESK, STRIPE_PRICE_INSTITUTIONAL

import { serve } from "https://deno.land/std@0.224.0/http/server.ts";
import { createClient } from "https://esm.sh/@supabase/supabase-js@2";

function randomHex(bytes = 4): string {
  const arr = new Uint8Array(bytes);
  crypto.getRandomValues(arr);
  return Array.from(arr)
    .map((b) => b.toString(16).padStart(2, "0"))
    .join("")
    .toUpperCase();
}

async function sha256Hex(input: string): Promise<string> {
  const data = new TextEncoder().encode(input);
  const digest = await crypto.subtle.digest("SHA-256", data);
  return Array.from(new Uint8Array(digest))
    .map((b) => b.toString(16).padStart(2, "0"))
    .join("");
}

async function verifyStripeSignature(
  rawBody: string,
  sigHeader: string | null,
  secret: string,
): Promise<boolean> {
  if (!sigHeader || !secret) return false;
  const parts = Object.fromEntries(
    sigHeader.split(",").map((kv) => {
      const [k, v] = kv.split("=", 2);
      return [k?.trim(), v?.trim()];
    }),
  );
  const ts = parts["t"];
  const v1 = parts["v1"];
  if (!ts || !v1) return false;

  const key = await crypto.subtle.importKey(
    "raw",
    new TextEncoder().encode(secret),
    { name: "HMAC", hash: "SHA-256" },
    false,
    ["sign"],
  );
  const mac = await crypto.subtle.sign(
    "HMAC",
    key,
    new TextEncoder().encode(`${ts}.${rawBody}`),
  );
  const expected = Array.from(new Uint8Array(mac))
    .map((b) => b.toString(16).padStart(2, "0"))
    .join("");

  if (expected.length !== v1.length) return false;
  let diff = 0;
  for (let i = 0; i < expected.length; i++) {
    diff |= expected.charCodeAt(i) ^ v1.charCodeAt(i);
  }
  return diff === 0;
}

function resolveTier(metadataTier?: string): "PRO" | "DESK" | "INSTITUTIONAL" | "TRIAL" {
  const t = (metadataTier || "PRO").trim().toUpperCase();
  if (t === "DESK" || t === "INSTITUTIONAL" || t === "TRIAL") return t;
  return "PRO";
}

serve(async (req) => {
  if (req.method !== "POST") {
    return new Response("Method Not Allowed", { status: 405 });
  }

  const webhookSecret = Deno.env.get("STRIPE_WEBHOOK_SECRET") ?? "";
  const supabaseUrl = Deno.env.get("SUPABASE_URL") ?? "";
  const serviceRoleKey = Deno.env.get("SUPABASE_SERVICE_ROLE_KEY") ?? "";

  if (!webhookSecret || !supabaseUrl || !serviceRoleKey) {
    return new Response(
      JSON.stringify({ ok: false, error: "Missing required Edge Function secrets." }),
      { status: 500, headers: { "Content-Type": "application/json" } },
    );
  }

  const rawBody = await req.text();
  const valid = await verifyStripeSignature(
    rawBody,
    req.headers.get("stripe-signature"),
    webhookSecret,
  );
  if (!valid) {
    return new Response(JSON.stringify({ ok: false, error: "Invalid Stripe signature." }), {
      status: 400,
      headers: { "Content-Type": "application/json" },
    });
  }

  const event = JSON.parse(rawBody);
  if (event.type !== "checkout.session.completed") {
    return new Response(JSON.stringify({ ok: true, ignored: event.type }), {
      status: 200,
      headers: { "Content-Type": "application/json" },
    });
  }

  const session = event.data?.object ?? {};
  const tier = resolveTier(session.metadata?.sutra_tier);
  const code = randomHex(4);
  const body = `SUTRA-${tier}-${code}`;
  const chk = (await sha256Hex(`${body}:${event.id ?? code}`)).slice(0, 4).toUpperCase();
  const licenseKey = `${body}-${chk}`;

  const supabase = createClient(supabaseUrl, serviceRoleKey);
  const { error } = await supabase.from("sutra_licenses").insert({
    license_key: licenseKey,
    tier,
    active: true,
  });

  if (error) {
    return new Response(JSON.stringify({ ok: false, error: error.message }), {
      status: 500,
      headers: { "Content-Type": "application/json" },
    });
  }

  // Note: Trigger transactional email (Resend/Postmark) here with `licenseKey`
  // to session.customer_details?.email for automated delivery.
  return new Response(
    JSON.stringify({ ok: true, tier, license_key_minted: true }),
    { status: 200, headers: { "Content-Type": "application/json" } },
  );
});
