"""Minimal Discord webhook client: post (returning the message id) and edit, with image
attachments. Stdlib only."""
import json
import logging
import os
import urllib.request
import uuid

log = logging.getLogger(__name__)
# Discord's Cloudflare front rejects Python's default User-Agent (error 1010, HTTP 403).
UA = "DiscordBot (https://github.com/ennui2342/birdbox, 1.0)"


def _multipart(payload, files):
    boundary = uuid.uuid4().hex
    parts = [f"--{boundary}\r\nContent-Disposition: form-data; name=\"payload_json\"\r\n"
             f"Content-Type: application/json\r\n\r\n{json.dumps(payload)}\r\n".encode()]
    for i, f in enumerate(files):
        with open(f, "rb") as fh:
            parts.append(f"--{boundary}\r\nContent-Disposition: form-data; name=\"files[{i}]\"; "
                         f"filename=\"{os.path.basename(f)}\"\r\nContent-Type: image/jpeg\r\n\r\n".encode()
                         + fh.read() + b"\r\n")
    return b"".join(parts) + f"--{boundary}--\r\n".encode(), boundary


def _send(url, method, payload, files):
    if files:
        # New uploads must be listed as attachments (by upload index) or Discord drops them,
        # and on an edit anything not listed is removed: so the picture is replaced.
        payload = dict(payload, attachments=[{"id": i, "filename": os.path.basename(f)} for i, f in enumerate(files)])
    body, boundary = _multipart(payload, files)
    req = urllib.request.Request(url, data=body, method=method, headers={
        "Content-Type": f"multipart/form-data; boundary={boundary}", "User-Agent": UA})
    with urllib.request.urlopen(req, timeout=20) as r:
        raw = r.read()
    return json.loads(raw) if raw else {}


def post(webhook, payload, files=(), dry_run=False):
    """Post a message; returns its id (or None when off / dry run)."""
    if dry_run or not webhook:
        log.info("discord %s post: %s files=%s", "dry-run" if dry_run else "off",
                 json.dumps(payload)[:300], [os.path.basename(f) for f in files])
        return None
    return _send(f"{webhook}?wait=true", "POST", payload, list(files)).get("id")


def edit(webhook, message_id, payload, files=(), dry_run=False):
    if dry_run or not webhook or not message_id:
        log.info("discord %s edit %s: %s files=%s", "dry-run" if dry_run else "off", message_id,
                 json.dumps(payload)[:300], [os.path.basename(f) for f in files])
        return
    _send(f"{webhook}/messages/{message_id}", "PATCH", payload, list(files))
