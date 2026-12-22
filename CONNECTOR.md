# Meta Graph (own Pages) — Muse connector

Manage your own Facebook Pages through the Meta Graph API: settings,
posts and video publish/schedule, comments, insights and Messenger
replies.

- Helper: `bin/meta_graph.py` (Python 3 standard library only)
- Credential: Muse custom connection `custom.meta-graph`
  (OAuth2 Facebook Login, user access token), or `META_ACCESS_TOKEN`
  in the environment when running standalone.

## Connect

1. Create a Meta developer app at developers.facebook.com under your own
   Facebook account, with the "Manage everything on your Page" use case.
2. Register the connector through Muse's secure custom-connector flow
   with these OAuth details:
   - Authorize: `https://www.facebook.com/v22.0/dialog/oauth`
   - Token: `https://graph.facebook.com/v22.0/oauth/access_token`
   - API host: `graph.facebook.com`
3. Request only the scopes the work needs:
   `pages_show_list`, `pages_read_engagement`, `pages_read_user_content`,
   `pages_manage_metadata`, `pages_manage_posts`,
   `pages_manage_engagement`, `read_insights`.
   Standard Access / development mode covers Pages you manage yourself;
   App Review is needed only for Advanced Access (other people's Pages).
4. Verify with a harmless read: `python3 bin/meta_graph.py list-pages`.
   Confirm the Pages returned are the ones you expect before any write.

## Rules

- Never put a key, token, password or cookie in this doc, the helper, a
  command argument, an environment file in the repo, or a log. Never ask
  the user to paste one in chat.
- Page writes need a Page access token. The helper fetches it from
  `/me/accounts` in memory, uses it for the one requested write to
  graph.facebook.com, and never prints or stores it. Every output
  redacts access tokens.
- All writes are dry-run by default and print the planned request with
  no token. Add `--execute` only after the user approves the exact
  values. After a write, read the Page back and report verified fields.
- Writes are allowed only to Pages returned by `/me/accounts` for this
  login. Confirm the exact Page ID from `list-pages` before writing.
- HTTP 401 means the user token is missing, expired or revoked:
  reconnect through the secure setup flow, then run `list-pages` again.
  HTTP 403/429 are hard stops — surface them, never retry around them.

## Limits

- Pages only. The Graph API cannot post to a personal profile, edit
  profile name/bio/photo/cover, read a friends list, or act in groups
  for this kind of app, and no scope restores those capabilities.
- Page username changes are rejected by the API; they are in-app only.
- Owning the app does not exempt a Page from Meta's content policies,
  AI-content labelling, or recommendation eligibility rules. Never use
  this connector to evade labelling, detection, or platform restrictions.
