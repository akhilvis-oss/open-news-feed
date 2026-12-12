// Serves the app (from /docs) and the latest news (from Workers KV).
// Optional: put Cloudflare Access in front of this Worker to make it private (see README).
// Every hour, Cloudflare's timer asks GitHub to run "Update news" (GitHub's own timer is unreliable).
export default {
  async fetch(req, env) {
    const url = new URL(req.url);
    if (url.pathname === "/feed.json") {
      const body = await env.FEED.get("feed.json");
      return new Response(body || '{"title":"My News","generated":0,"categories":[],"items":[],"status":[]}', {
        headers: { "content-type": "application/json; charset=utf-8", "cache-control": "no-store" },
      });
    }
    return env.ASSETS.fetch(req);
  },

  async scheduled(event, env) {
    if (!env.GH_TOKEN || !env.GH_REPO) {
      console.log("Hourly timer: GH_DISPATCH_TOKEN not set up yet, skipping");
      return;
    }
    const r = await fetch(`https://api.github.com/repos/${env.GH_REPO}/actions/workflows/update.yml/dispatches`, {
      method: "POST",
      headers: {
        Authorization: `Bearer ${env.GH_TOKEN}`,
        Accept: "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
        "User-Agent": "open-news-feed-timer",
      },
      body: JSON.stringify({ ref: "main" }),
    });
    console.log(r.ok ? "Hourly timer: started Update news" : `Hourly timer failed: ${r.status} ${await r.text()}`);
  },
};
