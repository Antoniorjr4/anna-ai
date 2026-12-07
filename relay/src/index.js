// ΛNNA.ai · relay (Cloudflare Workers, plano gratuito)
//
// 1) Despertador: o agendamento do GitHub Actions não é confiável em repositório novo. A cada 10 min este Worker
//    pede ao GitHub para rodar o ciclo (tick.yml) e, às 05:30 de Brasília, o lote diário (daily.yml).
// 2) Clique instantâneo: o Telegram entrega cada clique/mensagem aqui (webhook). O Worker guarda no KV e acorda o
//    ciclo na hora. O ciclo busca os cliques em GET /updates, com a mesma semântica do getUpdates do Telegram
//    (offset confirma e apaga os anteriores).
//
// Segredos (wrangler secret put): GH_TOKEN (fine-grained, só Actions deste repositório), RELAY_SECRET (o ciclo usa
// para ler os cliques), TG_WEBHOOK_SECRET (o Telegram envia no cabeçalho; impede cliques falsos).

const DAILY_CRON = "30 8 * * *";
const DEBOUNCE_MS = 20_000;

async function dispatch(env, workflow) {
  const r = await fetch(`https://api.github.com/repos/${env.GH_REPO}/actions/workflows/${workflow}/dispatches`, {
    method: "POST",
    headers: {
      Authorization: `Bearer ${env.GH_TOKEN}`,
      Accept: "application/vnd.github+json",
      "User-Agent": "anna-relay",
      "X-GitHub-Api-Version": "2022-11-28",
    },
    body: JSON.stringify({ ref: "main" }),
  });
  if (r.status !== 204) console.log(`dispatch ${workflow} falhou: ${r.status} ${await r.text()}`);
  return r.status === 204;
}

// Ciclo só das 06:00 às 23:59 de Brasília (09:00–02:59 UTC), como na operação original.
function tickWindow(date) {
  const h = date.getUTCHours();
  return h >= 9 || h <= 2;
}

const key = (id) => `u:${String(id).padStart(14, "0")}`;

async function listUpdates(env) {
  const out = [];
  let cursor;
  do {
    const page = await env.UPDATES.list({ prefix: "u:", cursor });
    out.push(...page.keys);
    cursor = page.list_complete ? undefined : page.cursor;
  } while (cursor);
  return out;
}

function authorized(req, env) {
  return req.headers.get("Authorization") === `Bearer ${env.RELAY_SECRET}`;
}

export default {
  async scheduled(event, env, ctx) {
    if (event.cron === DAILY_CRON) {
      ctx.waitUntil(dispatch(env, "daily.yml"));
    } else if (tickWindow(new Date(event.scheduledTime))) {
      ctx.waitUntil(dispatch(env, "tick.yml"));
    }
  },

  async fetch(req, env, ctx) {
    const url = new URL(req.url);

    // Telegram → Worker
    if (url.pathname === "/tg" && req.method === "POST") {
      if (req.headers.get("X-Telegram-Bot-Api-Secret-Token") !== env.TG_WEBHOOK_SECRET) {
        return new Response("forbidden", { status: 403 });
      }
      const update = await req.json();
      if (typeof update.update_id !== "number") return new Response("ok");
      await env.UPDATES.put(key(update.update_id), JSON.stringify(update), { expirationTtl: 7 * 86400 });
      const last = Number((await env.UPDATES.get("last_dispatch")) || 0);
      if (Date.now() - last > DEBOUNCE_MS) {
        await env.UPDATES.put("last_dispatch", String(Date.now()));
        ctx.waitUntil(dispatch(env, "tick.yml"));
      }
      return new Response("ok");
    }

    // Ciclo → Worker: mesmos parâmetros do getUpdates (offset confirma e apaga os anteriores)
    if (url.pathname === "/updates" && req.method === "GET") {
      if (!authorized(req, env)) return new Response("forbidden", { status: 403 });
      const offset = Number(url.searchParams.get("offset") || 0);
      const keys = await listUpdates(env);
      const result = [];
      for (const k of keys) {
        const id = Number(k.name.slice(2));
        if (offset && id < offset) {
          await env.UPDATES.delete(k.name);
          continue;
        }
        const v = await env.UPDATES.get(k.name);
        if (v) result.push(JSON.parse(v));
      }
      result.sort((a, b) => a.update_id - b.update_id);
      return Response.json({ ok: true, result });
    }

    if (url.pathname === "/health") return Response.json({ ok: true });
    return new Response("ΛNNA relay", { status: 404 });
  },
};
