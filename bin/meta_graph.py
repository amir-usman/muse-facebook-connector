#!/usr/bin/env python3
"""Meta Graph API helper for managing your own Facebook Pages.

Credential: a registered Muse connection (default custom.meta-graph,
OAuth2 Facebook Login, user access token), or a META_ACCESS_TOKEN
environment variable when running outside Muse. The token must never
appear in files, args or logs; inside Muse the dynamic_credentials
surrogate is swapped on approved egress to graph.facebook.com only.

Page writes need a Page access token. This helper fetches it from
/me/accounts in memory, uses it for the single requested write, and never
prints or stores it. All Page tokens are redacted from every output.

Writes are dry-run by default: they print the planned request (no token)
and do nothing. Pass --execute to perform the write, then the helper
reads the Page back and prints the verified fields.

Endpoints follow the Meta Graph API Page node reference:
  GET  /me/accounts                     list Pages (pages_show_list)
  GET  /{page-id}?fields=...            read settings
  POST /{page-id}                       update about/description/username
  POST /{page-id}/picture               set profile picture
  POST /{page-id}/photos (unpublished)  upload cover photo, then
  POST /{page-id} cover=<photo-id>      set cover
Permissions (own-Page set): pages_show_list, pages_read_engagement,
pages_read_user_content, pages_manage_metadata, pages_manage_posts,
pages_manage_engagement, read_insights.
Personal profile posting/settings/groups/friends are NOT Graph API
capabilities for this kind of app; this connector is Pages only.
"""

import argparse
import json
import mimetypes
import os
import sys
import urllib.error
import urllib.parse
import urllib.request
import uuid

try:
    sys.path.insert(0, "/opt/muse/skills/custom-connector-setup/bin")
    from dynamic_credentials import add_surrogate_to_request, read_json_response
except ImportError:  # Running outside Muse: use META_ACCESS_TOKEN instead.
    add_surrogate_to_request = None

    def read_json_response(response):
        return json.loads(response.read().decode("utf-8"))

CREDENTIAL = os.environ.get("META_GRAPH_CREDENTIAL", "custom.meta-graph")
HOST = "graph.facebook.com"
API_VERSION = "v22.0"
BASE = f"https://{HOST}/{API_VERSION}"
SETTINGS_FIELDS = (
    "id,name,username,about,description,category,category_list,"
    "link,picture{url},cover{source,offset_x,offset_y},fan_count,"
    "followers_count,is_published,verification_status"
)


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args):
        raise RuntimeError("redirect refused, verify the endpoint")


OPENER = urllib.request.build_opener(NoRedirect())


SENSITIVE_KEY_PARTS = ("token", "secret", "password", "authorization")


def redact(obj):
    """Strip any credential values before printing."""
    if isinstance(obj, dict):
        return {
            k: ("<redacted>"
                if any(part in k.lower() for part in SENSITIVE_KEY_PARTS)
                else redact(v))
            for k, v in obj.items()
        }
    if isinstance(obj, list):
        return [redact(v) for v in obj]
    return obj


def valid_id(value, label="id"):
    """Graph object IDs are digits, optionally joined by underscores
    (e.g. page-id_post-id). Reject anything else so a crafted ID can
    never alter the request path."""
    text = str(value)
    if not text or any(not (c.isdigit() or c == "_") for c in text):
        raise SystemExit(f"invalid {label}: expected a numeric Graph ID")
    return text


def request_json(method, path, params=None, page_token=None, body=None,
                 content_type=None):
    """One Graph API call. page_token, when given, is used in memory only."""
    url = BASE + path
    if params:
        url += "?" + urllib.parse.urlencode(params)
    req = urllib.request.Request(url, data=body, method=method)
    if content_type:
        req.add_header("Content-Type", content_type)
    if page_token:
        # Provider-issued Page token, same host only, never logged.
        req.add_header("Authorization", f"Bearer {page_token}")
    elif add_surrogate_to_request is not None:
        add_surrogate_to_request(req, CREDENTIAL, allowed_hosts=[HOST])
    elif os.environ.get("META_ACCESS_TOKEN"):
        req.add_header(
            "Authorization", f"Bearer {os.environ['META_ACCESS_TOKEN']}"
        )
    else:
        raise SystemExit(
            "No credential available: connect the Muse connector or set "
            "META_ACCESS_TOKEN in the environment (never commit it)."
        )
    try:
        with OPENER.open(req, timeout=60) as response:
            return read_json_response(response)
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", "replace")
        try:
            detail = json.dumps(redact(json.loads(detail)))
        except json.JSONDecodeError:
            detail = "<non-JSON error body withheld>"
        # 429 and 403 are hard stops: surface, never retry around them.
        raise SystemExit(f"Graph API HTTP {exc.code} on {method} {path}: {detail}")


def form_body(fields):
    return urllib.parse.urlencode(fields).encode("utf-8")


def multipart_body(fields, file_field, file_path):
    boundary = uuid.uuid4().hex
    chunks = []
    for name, value in fields.items():
        chunks.append(
            f"--{boundary}\r\nContent-Disposition: form-data; "
            f'name="{name}"\r\n\r\n{value}\r\n'.encode("utf-8")
        )
    mime = mimetypes.guess_type(file_path)[0] or "application/octet-stream"
    safe_name = "".join(
        c for c in os.path.basename(file_path)
        if c.isalnum() or c in "._-"
    ) or "upload"
    with open(file_path, "rb") as fh:
        data = fh.read()
    chunks.append(
        f"--{boundary}\r\nContent-Disposition: form-data; "
        f'name="{file_field}"; filename="{os.path.basename(file_path)}"\r\n'
        f"Content-Type: {mime}\r\n\r\n".encode("utf-8") + data + b"\r\n"
    )
    chunks.append(f"--{boundary}--\r\n".encode("utf-8"))
    return b"".join(chunks), f"multipart/form-data; boundary={boundary}"


def fetch_pages():
    """Pages the user manages. Tokens stay in memory, never printed."""
    result = request_json(
        "GET", "/me/accounts",
        params={"fields": "id,name,category,access_token", "limit": 100},
    )
    return result.get("data", [])


def page_token_for(page_id):
    page_id = valid_id(page_id, "page-id")
    for page in fetch_pages():
        if str(page.get("id")) == str(page_id):
            token = page.get("access_token")
            if not token:
                raise SystemExit(f"Page {page_id} returned no access token")
            return token
    raise SystemExit(
        f"Page {page_id} is not in /me/accounts for this login. "
        "Writes are allowed only to Pages you name and manage."
    )


def get_settings(page_id):
    page_id = valid_id(page_id, "page-id")
    return request_json(
        "GET", f"/{page_id}", params={"fields": SETTINGS_FIELDS},
        page_token=page_token_for(page_id),
    )


def print_json(obj):
    print(json.dumps(redact(obj), indent=2, ensure_ascii=False))


def dry_run(plan):
    print("DRY RUN, nothing sent. Re-run with --execute to perform:")
    print_json(plan)


def cmd_list_pages(_args):
    pages = fetch_pages()
    print_json([
        {"id": p.get("id"), "name": p.get("name"),
         "category": p.get("category")}
        for p in pages
    ])


def cmd_get_settings(args):
    print_json(get_settings(args.page_id))


def cmd_update_settings(args):
    fields = {}
    if args.about is not None:
        fields["about"] = args.about
    if args.description is not None:
        fields["description"] = args.description
    if args.bio is not None:
        # Graph API has no separate bio field on the Page node in current
        # docs; about is the short text shown as bio. Map explicitly.
        fields["about"] = args.bio
    if args.username is not None:
        fields["username"] = args.username
    if not fields:
        raise SystemExit("nothing to update: pass --about/--bio/--description/--username")
    plan = {"method": "POST", "path": f"/{args.page_id}", "fields": fields}
    if not args.execute:
        dry_run(plan)
        return
    token = page_token_for(args.page_id)
    result = request_json(
        "POST", f"/{args.page_id}", page_token=token,
        body=form_body(fields),
        content_type="application/x-www-form-urlencoded",
    )
    print_json({"write_result": result})
    print("Readback:")
    print_json(get_settings(args.page_id))


def cmd_set_picture(args):
    if not os.path.isfile(args.file):
        raise SystemExit(f"file not found: {args.file}")
    plan = {"method": "POST", "path": f"/{args.page_id}/picture",
            "file": args.file}
    if not args.execute:
        dry_run(plan)
        return
    token = page_token_for(args.page_id)
    body, ctype = multipart_body({}, "source", args.file)
    result = request_json(
        "POST", f"/{args.page_id}/picture", page_token=token,
        body=body, content_type=ctype,
    )
    print_json({"write_result": result})
    print("Readback:")
    print_json(get_settings(args.page_id))


def cmd_set_cover(args):
    if not os.path.isfile(args.file):
        raise SystemExit(f"file not found: {args.file}")
    plan = {
        "steps": [
            {"method": "POST", "path": f"/{args.page_id}/photos",
             "fields": {"published": "false"}, "file": args.file},
            {"method": "POST", "path": f"/{args.page_id}",
             "fields": {"cover": "<photo-id from step 1>",
                        "no_feed_story": "true"}},
        ]
    }
    if not args.execute:
        dry_run(plan)
        return
    token = page_token_for(args.page_id)
    body, ctype = multipart_body({"published": "false"}, "source", args.file)
    photo = request_json(
        "POST", f"/{args.page_id}/photos", page_token=token,
        body=body, content_type=ctype,
    )
    photo_id = photo.get("id")
    if not photo_id:
        raise SystemExit(f"cover upload returned no photo id: {redact(photo)}")
    result = request_json(
        "POST", f"/{args.page_id}", page_token=token,
        body=form_body({"cover": photo_id, "no_feed_story": "true"}),
        content_type="application/x-www-form-urlencoded",
    )
    print_json({"photo_id": photo_id, "write_result": result})
    print("Readback:")
    print_json(get_settings(args.page_id))


# --- Expanded own-Page operations (writes are dry-run by default) ---

def cmd_insights(args):
    params = {"metric": args.metric, "period": args.period}
    if args.since: params["since"] = args.since
    if args.until: params["until"] = args.until
    token = page_token_for(args.page_id)
    print_json(request_json("GET", f"/{args.page_id}/insights",
                            params=params, page_token=token))

def cmd_posts_list(args):
    token = page_token_for(args.page_id)
    print_json(request_json("GET", f"/{args.page_id}/posts", page_token=token,
        params={"fields": "id,message,created_time,permalink_url,shares",
                "limit": args.limit}))

def cmd_scheduled_list(args):
    token = page_token_for(args.page_id)
    print_json(request_json("GET", f"/{args.page_id}/scheduled_posts",
        page_token=token,
        params={"fields": "id,message,created_time,scheduled_publish_time,is_published,permalink_url",
                "limit": args.limit}))

def cmd_post_create(args):
    fields = {"message": args.message}
    if args.link: fields["link"] = args.link
    if args.scheduled:
        fields["published"] = "false"
        fields["scheduled_publish_time"] = str(args.scheduled)
    plan = {"method": "POST", "path": f"/{args.page_id}/feed", "fields": fields}
    if not args.execute:
        dry_run(plan); return
    token = page_token_for(args.page_id)
    result = request_json("POST", f"/{args.page_id}/feed", page_token=token,
        body=form_body(fields), content_type="application/x-www-form-urlencoded")
    print_json({"write_result": result})
    post_id = result.get("id")
    if post_id:
        print("Readback:")
        print_json(request_json("GET", f"/{post_id}", page_token=token,
            params={"fields": "id,message,created_time,permalink_url,is_published,scheduled_publish_time"}))

def cmd_post_delete(args):
    args.post_id = valid_id(args.post_id, "post-id")
    plan = {"method": "DELETE", "path": f"/{args.post_id}",
            "note": "irreversible; only a post you named"}
    if not args.execute:
        dry_run(plan); return
    token = page_token_for(args.page_id)
    print_json(request_json("DELETE", f"/{args.post_id}", page_token=token))

def cmd_comments_list(args):
    args.object_id = valid_id(args.object_id, "object-id")
    token = page_token_for(args.page_id)
    print_json(request_json("GET", f"/{args.object_id}/comments",
        page_token=token,
        params={"fields": "id,message,from,created_time,is_hidden,like_count",
                "limit": args.limit}))

def cmd_comment_reply(args):
    args.object_id = valid_id(args.object_id, "object-id")
    plan = {"method": "POST", "path": f"/{args.object_id}/comments",
            "fields": {"message": args.message}}
    if not args.execute:
        dry_run(plan); return
    token = page_token_for(args.page_id)
    result = request_json("POST", f"/{args.object_id}/comments",
        page_token=token, body=form_body({"message": args.message}),
        content_type="application/x-www-form-urlencoded")
    print_json({"write_result": result})

def cmd_comment_hide(args):
    args.comment_id = valid_id(args.comment_id, "comment-id")
    plan = {"method": "POST", "path": f"/{args.comment_id}",
            "fields": {"is_hidden": "true"}}
    if not args.execute:
        dry_run(plan); return
    token = page_token_for(args.page_id)
    print_json(request_json("POST", f"/{args.comment_id}", page_token=token,
        body=form_body({"is_hidden": "true"}),
        content_type="application/x-www-form-urlencoded"))

def cmd_comment_delete(args):
    args.comment_id = valid_id(args.comment_id, "comment-id")
    plan = {"method": "DELETE", "path": f"/{args.comment_id}",
            "note": "irreversible; hide is gentler"}
    if not args.execute:
        dry_run(plan); return
    token = page_token_for(args.page_id)
    print_json(request_json("DELETE", f"/{args.comment_id}", page_token=token))

def cmd_video_publish(args):
    if not os.path.isfile(args.file):
        raise SystemExit(f"file not found: {args.file}")
    fields = {}
    if args.title: fields["title"] = args.title
    if args.description: fields["description"] = args.description
    if args.scheduled:
        fields["published"] = "false"
        fields["scheduled_publish_time"] = str(args.scheduled)
    plan = {"method": "POST", "path": f"/{args.page_id}/videos",
            "fields": fields, "file": args.file,
            "note": "vertical video may surface as Reel; Graph Reels "
                    "resumable protocol not implemented"}
    if not args.execute:
        dry_run(plan); return
    token = page_token_for(args.page_id)
    body, ctype = multipart_body(fields, "source", args.file)
    result = request_json("POST", f"/{args.page_id}/videos",
                          page_token=token, body=body, content_type=ctype)
    print_json({"write_result": result})
    vid = result.get("id")
    if vid:
        print("Readback:")
        print_json(request_json("GET", f"/{vid}", page_token=token,
            params={"fields": "id,title,description,permalink_url,published"}))

def cmd_message_send(args):
    args.recipient_id = valid_id(args.recipient_id, "recipient-id")
    plan = {"method": "POST", "path": "/me/messages",
            "fields": {"recipient_id": args.recipient_id,
                       "message": args.message},
            "note": "PSID only, 24h messaging window rules apply"}
    if not args.execute:
        dry_run(plan); return
    token = page_token_for(args.page_id)
    payload = json.dumps({"recipient": {"id": args.recipient_id},
                          "message": {"text": args.message},
                          "messaging_type": "RESPONSE"}).encode()
    print_json(request_json("POST", "/me/messages", page_token=token,
                            body=payload, content_type="application/json"))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser("list-pages", help="list managed Pages (no tokens printed)")

    p = sub.add_parser("get-settings", help="read Page settings fields")
    p.add_argument("--page-id", required=True)

    p = sub.add_parser("update-settings",
                       help="update about/bio/description/username (dry-run default)")
    p.add_argument("--page-id", required=True)
    p.add_argument("--about")
    p.add_argument("--bio", help="mapped to Graph API about field")
    p.add_argument("--description")
    p.add_argument("--username")
    p.add_argument("--execute", action="store_true")

    p = sub.add_parser("set-picture",
                       help="set profile picture from a local file (dry-run default)")
    p.add_argument("--page-id", required=True)
    p.add_argument("--file", required=True)
    p.add_argument("--execute", action="store_true")

    p = sub.add_parser("set-cover",
                       help="set cover photo from a local file (dry-run default)")
    p.add_argument("--page-id", required=True)
    p.add_argument("--file", required=True)
    p.add_argument("--execute", action="store_true")


    p = sub.add_parser("insights", help="read Page insights (read_insights)")
    p.add_argument("--page-id", required=True)
    p.add_argument("--metric", default="page_impressions,page_engaged_users,page_fans")
    p.add_argument("--period", default="day")
    p.add_argument("--since"); p.add_argument("--until")

    p = sub.add_parser("posts-list", help="list Page posts")
    p.add_argument("--page-id", required=True); p.add_argument("--limit", type=int, default=10)

    p = sub.add_parser("scheduled-list", help="list scheduled (unpublished) Page posts")
    p.add_argument("--page-id", required=True); p.add_argument("--limit", type=int, default=25)

    p = sub.add_parser("post-create", help="publish/schedule Page post (dry-run default)")
    p.add_argument("--page-id", required=True); p.add_argument("--message", required=True)
    p.add_argument("--link"); p.add_argument("--scheduled", type=int, help="unix seconds")
    p.add_argument("--execute", action="store_true")

    p = sub.add_parser("post-delete", help="delete Page post (dry-run default)")
    p.add_argument("--page-id", required=True); p.add_argument("--post-id", required=True)
    p.add_argument("--execute", action="store_true")

    p = sub.add_parser("comments-list", help="list comments on a post/object")
    p.add_argument("--page-id", required=True); p.add_argument("--object-id", required=True)
    p.add_argument("--limit", type=int, default=20)

    p = sub.add_parser("comment-reply", help="reply/comment as Page (dry-run default)")
    p.add_argument("--page-id", required=True); p.add_argument("--object-id", required=True)
    p.add_argument("--message", required=True); p.add_argument("--execute", action="store_true")

    p = sub.add_parser("comment-hide", help="hide a comment (dry-run default)")
    p.add_argument("--page-id", required=True); p.add_argument("--comment-id", required=True)
    p.add_argument("--execute", action="store_true")

    p = sub.add_parser("comment-delete", help="delete a comment (dry-run default)")
    p.add_argument("--page-id", required=True); p.add_argument("--comment-id", required=True)
    p.add_argument("--execute", action="store_true")

    p = sub.add_parser("video-publish", help="publish/schedule Page video (dry-run default)")
    p.add_argument("--page-id", required=True); p.add_argument("--file", required=True)
    p.add_argument("--title"); p.add_argument("--description")
    p.add_argument("--scheduled", type=int, help="unix seconds")
    p.add_argument("--execute", action="store_true")

    p = sub.add_parser("message-send", help="Messenger reply to PSID (dry-run default)")
    p.add_argument("--page-id", required=True); p.add_argument("--recipient-id", required=True)
    p.add_argument("--message", required=True); p.add_argument("--execute", action="store_true")

    args = parser.parse_args()
    if getattr(args, "page_id", None) is not None:
        args.page_id = valid_id(args.page_id, "page-id")
    {
        "list-pages": cmd_list_pages,
        "get-settings": cmd_get_settings,
        "update-settings": cmd_update_settings,
        "set-picture": cmd_set_picture,
        "set-cover": cmd_set_cover,
        "insights": cmd_insights,
        "posts-list": cmd_posts_list,
        "scheduled-list": cmd_scheduled_list,
        "post-create": cmd_post_create,
        "post-delete": cmd_post_delete,
        "comments-list": cmd_comments_list,
        "comment-reply": cmd_comment_reply,
        "comment-hide": cmd_comment_hide,
        "comment-delete": cmd_comment_delete,
        "video-publish": cmd_video_publish,
        "message-send": cmd_message_send,
    }[args.command](args)


if __name__ == "__main__":
    main()
