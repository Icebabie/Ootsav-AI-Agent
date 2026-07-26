# Deploying Ootsav Ads (free) — Render + Higgsfield token handling

## The core problem this solves
Higgsfield's OAuth login opens a real browser and needs a local
redirect. A deployed server has neither. And most free hosts (Render
included) wipe the disk on every restart/redeploy, so a token file
saved locally at `~/.config/ootsav-ads/higgsfield_tokens.json` would
vanish constantly.

**The fix:** log in once, locally, where a browser exists. Then hand
the *resulting token file's contents* to the deployed server as a
secret environment variable. On boot, if there's no token file yet but
that env var is set, the server writes it to disk before doing
anything else — so it starts already authorized, and only needs to
silently refresh from then on. It never needs to open a browser again.
This only works if you've applied the `utils/higgsfield_mcp_client.py`
update that adds this seeding step.

## Step 1 — Get your local token ready
If you've already run the app locally and gone through the Higgsfield
login once, you already have this file. Print its contents:

**Windows (PowerShell):**
```powershell
Get-Content "$env:USERPROFILE\.config\ootsav-ads\higgsfield_tokens.json"
```

**Mac/Linux:**
```bash
cat ~/.config/ootsav-ads/higgsfield_tokens.json
```

Copy the full JSON output — you'll paste this as a secret in Step 4.
If you don't have this file yet, run `python -m utils.higgsfield_mcp_client`
locally first (this opens your browser for the one-time login) and
then come back to this step.

## Step 2 — Push everything to GitHub
Make sure `render.yaml`, `requirements.txt`, and the latest
`utils/higgsfield_mcp_client.py` (with the token-seeding change) are
all pushed. `.env` and any local `higgsfield_tokens.json` should NOT be
committed — `.gitignore` already excludes both.

## Step 3 — Create the service on Render
1. Go to [render.com](https://render.com) and sign up (no card needed
   for the free tier).
2. Dashboard → **New** → **Blueprint**.
3. Connect your GitHub account and pick this repo. Render reads
   `render.yaml` automatically and proposes a `ootsav-ads` web service
   on the free plan.
4. Click **Apply** — it'll ask you to fill in the env vars marked
   `sync: false` (the secrets) before the first deploy actually starts.

## Step 4 — Set the two secrets
In the service's **Environment** tab, set:

| Key | Value |
|---|---|
| `GEMINI_API_KEY` | your Gemini API key |
| `HIGGSFIELD_TOKENS_JSON` | the full JSON content from Step 1 |

`HIGGSFIELD_MCP_URL` is already set to the default in `render.yaml` —
no action needed unless you're pointing at a different server.

## Step 5 — Deploy and test
Render builds and starts the service automatically after you save the
env vars. Watch the **Logs** tab for the first boot — you should NOT
see any browser-login prompt or OAuth error; it should go straight into
`Application startup complete`. Once it's live, open the service URL
Render gives you and run through a full generation to confirm the
Higgsfield calls work end-to-end.

---

## Things worth knowing before you hand this to your team

### Cold starts
Render's free tier spins the service down after ~15 minutes with no
traffic, and cold-starts on the next request (10-30s delay before the
first response). This also means every cold start re-seeds the token
file from `HIGGSFIELD_TOKENS_JSON` — expected and fine, not a bug.

### Everyone shares one Higgsfield account
There's only one login baked in — your team isn't getting individual
Higgsfield accounts, they're all drawing from the same one (same
credit pool, same billing). If that's not what you want, this needs a
different auth model entirely (out of scope for tonight, but flag it
if it matters).

### Concurrent use — please read this one
As it stands, `server.py` keeps ONE global `chat_state` dict shared by
every visitor. If two people use the app **at the same time**, they'll
see and interfere with each other's conversation — messages, generated
images, everything is shared state, not per-user. If your team will
only ever use this one at a time (e.g. someone generates an asset, then
hands off), this is fine as-is. If multiple people need to use it
simultaneously, this needs a real fix (session-based state, e.g. a
cookie-keyed dict instead of one global one) before tonight's launch —
let me know and I'll build that next, it's a contained change.

### If auth ever silently stops working weeks from now
OAuth refresh tokens are usually long-lived and stable across
refreshes, so the seeded token should keep working indefinitely without
you touching it again. But if Higgsfield ever rotates/invalidates it
(unconfirmed either way for their implementation), the fix is simple:
run `python -m utils.higgsfield_mcp_client` locally again to re-login,
then update the `HIGGSFIELD_TOKENS_JSON` secret on Render with the new
file contents and redeploy. No code changes needed.

### Uploaded reference images
These live in `uploads/` on the same ephemeral disk. They persist fine
for the life of one warm instance (i.e., a normal conversation), but
won't survive a cold restart mid-session. Not worth solving for
tonight's launch.
