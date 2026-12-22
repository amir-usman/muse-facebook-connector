# Meta Graph Page Connector

A small, safety-first connector for managing **your own Facebook Pages**
through the official Meta Graph API — built for use with
[Muse](https://muse.ai), and usable as a standalone Python CLI.

It covers Page settings, profile/cover photos, posts and scheduled posts,
video publishing, comments, insights, and Messenger replies — with every
write **dry-run by default** so nothing changes until you explicitly pass
`--execute`.

## Why this exists

Facebook's own tools don't expose everything a Page owner legitimately
needs to automate: reading scheduled posts back, verifying a bio or cover
change actually stuck, or pulling insights in a scriptable form. This
connector uses your own Meta developer app and your own Page permissions —
the official route, with least-privilege scopes.

## Safety design

- **Dry-run first.** Every write prints the planned request and does
  nothing. Add `--execute` only after reviewing the exact values.
- **Readback after writes.** After a change, the helper reads the Page
  back and prints the verified fields.
- **Tokens never leak.** Page access tokens are fetched from
  `/me/accounts` in memory, used for the single requested call to
  `graph.facebook.com`, and never printed or stored. Every output redacts
  `access_token` values.
- **Allowlist by construction.** Writes are allowed only to Pages returned
  by `/me/accounts` for your login — Pages you actually manage.
- **Hard stops.** HTTP 401/403/429 are surfaced immediately, never
  retried around.
- **No secrets in the repo.** Credentials live in Muse's secure
  connection flow, or in a `META_ACCESS_TOKEN` environment variable when
  running standalone. Never commit a token.

## What it can do

| Area | Commands |
|---|---|
| Pages | `list-pages`, `get-settings`, `update-settings` |
| Media | `set-picture`, `set-cover` |
| Content | `posts-list`, `scheduled-list`, `post-create`, `post-delete`, `video-publish` |
| Engagement | `comments-list`, `comment-reply`, `comment-hide`, `comment-delete`, `message-send` |
| Analytics | `insights` |

Run `python3 bin/meta_graph.py --help` for the full command list, and
`python3 bin/meta_graph.py <command> --help` for each command's options.

## Setup

1. Create a Meta developer app at
   [developers.facebook.com](https://developers.facebook.com) under your
   own Facebook account, with the **"Manage everything on your Page"**
   use case.
2. Request these scopes (Standard Access / development mode is enough for
   Pages you manage yourself — no App Review needed):
   - `pages_show_list`
   - `pages_read_engagement`
   - `pages_read_user_content`
   - `pages_manage_metadata`
   - `pages_manage_posts`
   - `pages_manage_engagement`
   - `read_insights`
3. Connect the app through Muse's secure custom-connector flow
   (OAuth2 Facebook Login), **or** set a user access token in your
   environment for standalone use:

   ```bash
   export META_ACCESS_TOKEN="<your-token>"   # never commit this
   ```

4. Verify the connection with a harmless read:

   ```bash
   python3 bin/meta_graph.py list-pages
   ```

## Example: update a Page bio safely

```bash
# 1. Dry-run — prints the planned change, writes nothing
python3 bin/meta_graph.py update-settings --page-id <PAGE_ID> \
  --about "Your new Page bio"

# 2. Execute after reviewing, then read back the verified fields
python3 bin/meta_graph.py update-settings --page-id <PAGE_ID> \
  --about "Your new Page bio" --execute
```

## Limits worth knowing

- **Pages only.** The Graph API cannot post to a personal profile, edit
  profile name/bio/photo, or act in groups for this kind of app. No scope
  restores those capabilities.
- **Username changes are in-app only** — Meta rejects them via the API.
- Owning your own app does not exempt a Page from Meta's content
  policies, AI-content labelling, or recommendation rules. This tool is
  for legitimate Page management, not for evading platform rules.

## Requirements

- Python 3.10+ (standard library only — no dependencies)
- A Meta developer app with the scopes above
- Muse (optional) for the secure credential flow

## License

MIT — see [LICENSE](LICENSE).

---

*Not affiliated with Meta. Facebook and Meta are trademarks of Meta
Platforms, Inc.*
