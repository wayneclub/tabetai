/**
 * Cloudflare Worker relay for anonymous, user-consented Tabetai bug reports.
 *
 * Environment secrets / variables to set in Cloudflare Dashboard:
 * - GITHUB_TOKEN: fine-grained PAT with Issues: Read and Write on GITHUB_REPO only
 * - GITHUB_REPO: e.g. "wayneclub/tabetai"
 */
export default {
  async fetch(request, env) {
    if (request.method !== "POST") {
      return new Response("Method Not Allowed", { status: 405 });
    }
    if (!env.GITHUB_TOKEN || !env.GITHUB_REPO) {
      return Response.json({ error: "Relay not configured" }, { status: 500 });
    }

    let payload;
    try {
      payload = await request.json();
    } catch {
      return Response.json({ error: "Invalid JSON" }, { status: 400 });
    }

    const title = String(payload?.title || "").trim().slice(0, 140);
    const body = String(payload?.body || "").trim().slice(0, 8000);
    if (!title || !body) {
      return Response.json({ error: "title and body are required" }, { status: 400 });
    }

    // Auto-classification labels from the client, strictly allowlisted so a
    // report can never attach arbitrary labels to the repo.
    const LABEL_RE = /^(user-report|(provider|area|type|severity):[a-z0-9][a-z0-9-]{0,40})$/;
    const labels = [...new Set(
      (Array.isArray(payload?.labels) ? payload.labels : [])
        .map((l) => String(l).trim().toLowerCase())
        .filter((l) => LABEL_RE.test(l))
    )].slice(0, 8);
    if (!labels.includes("user-report")) labels.unshift("user-report");

    const ghResp = await fetch(`https://api.github.com/repos/${env.GITHUB_REPO}/issues`, {
      method: "POST",
      headers: {
        Authorization: `Bearer ${env.GITHUB_TOKEN}`,
        Accept: "application/vnd.github+json",
        "User-Agent": "tabetai-bug-report-worker/1.0",
        "Content-Type": "application/json",
      },
      body: JSON.stringify({
        title,
        body,
        labels,
      }),
    });

    if (!ghResp.ok) {
      return Response.json({ error: `GitHub API ${ghResp.status}` }, { status: 502 });
    }

    const issue = await ghResp.json();
    return Response.json({
      ok: true,
      issue_number: issue.number,
      issue_url: issue.html_url,
    });
  },
};
