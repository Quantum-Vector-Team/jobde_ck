# jobde_ck — switch posting from Windsor.ai to direct (GitHub Actions)

Nothing about finding jobs or making posters changes. Only the last step does:

```
OLD  Claude task → poster → push → Windsor.ai posts → Claude logs
NEW  Claude task → poster + queue/<name>.yaml → push → GitHub Action posts via Meta APIs → Action logs
```

| | Old (live) | New (copy) |
|---|---|---|
| Scheduled task | `jobde_ck – post 1 DevOps job to Instagram + Threads` | `jobde_ck – post 1 DevOps job (direct via GitHub)` (created paused) |
| Runbook | `RUNBOOK.md` | `RUNBOOK-direct.md` (sections 0–2 identical) |
| Posting | Windsor.ai connector | `.github/workflows/publish.yml` |
| @devops__community | @mention only | real Instagram collab invite + @mention |

Both use the same schedule (8:50 AM and 5:50 PM IST). Only one is ever on.

## 1. Collect values (one time)

| Secret | How |
|---|---|
| `META_ACCESS_TOKEN` | business.facebook.com → Settings → Users → **System users** → (create one, Admin) → **Assign assets**: the jobde_ck Instagram account + the Facebook Page it's linked to → **Generate token** for your Meta app, expiry **Never**, permissions `instagram_basic, instagram_content_publish, pages_show_list, pages_read_engagement, business_management` |
| `IG_USER_ID` | `17841414093079899` (the same jobde_ck ID Windsor uses). Double-check in Graph API Explorer: `GET /17841414093079899?fields=username` → `jobde_ck` |
| `THREADS_ACCESS_TOKEN` | developers.facebook.com → app with the **Access the Threads API** use case → permissions `threads_basic, threads_content_publish` → App roles → add the jobde_ck Threads profile as **Threads Tester** → accept in Threads app (Settings → Account → Website permissions → Invites) → **User Token Generator** → exchange for 60-day token: `curl "https://graph.threads.net/access_token?grant_type=th_exchange_token&client_secret=<APP_SECRET>&access_token=<SHORT_TOKEN>"` |
| `THREADS_USER_ID` | `curl "https://graph.threads.net/v1.0/me?fields=id,username&access_token=<LONG_TOKEN>"` → username must be jobde_ck |
| `GH_SECRETS_PAT` | github.com → Settings → Developer settings → Fine-grained token → only repo `Quantum-Vector-Team/jobde_ck` → **Secrets: Read and write** (lets the weekly job renew the Threads token) |

Prerequisites: jobde_ck is a Business/Creator account (it is, since Windsor needs that) and is linked to a Facebook Page.
No App Review is needed. Development mode is fine because you only post to accounts you admin.

## 2. GitHub (repo settings)

1. Merge the PR. Safe: the live task never writes to `queue/`, so the new action never fires for it.
2. Settings → Secrets and variables → Actions → add the 5 secrets above.
3. Settings → Actions → General → Workflow permissions → **Read and write permissions**.
4. Actions → **Token refresh & health** → Run workflow → Instagram, IG quota and Threads all ✓.

## 3. Test without touching the live schedule

Ask Claude in chat: *"Run the jobde_ck direct task once now."* That fires the paused copy one time.
Check that the post appears on both platforms, the @devops__community collab invite shows up, and a new line
lands in `posted-jobs.md`. If a slot is close, run the test right after a live run so the two
posts aren't back to back.

## 4. Switch over (when the test is good)

Ask Claude: *"Switch jobde_ck to direct posting."* That means:
- old task → **disabled** (kept, not deleted, so you can switch back in one step)
- new task → schedule `CRON_TZ=Asia/Kolkata 50 8,17 * * *`

Rollback = the reverse. Keep Windsor connected for the first week: `RUNBOOK-direct.md` lets a run fall
back to Windsor for one platform only if the action recorded a real failure.

## Limits
Instagram 100 API posts/24h, Threads 250/24h. You post 2/day, far below either.
