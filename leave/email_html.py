"""
Turns a plain-text notification email into a simple HTML version.

The wording stays in Manage › Email wording as plain text, so the super-admin
can edit it without touching HTML. When the email is sent, this file builds a
formatted copy of that text:

- a line holding the approve or reject link becomes a green or red button
- other links become short labelled links ("Open your dashboard")
- "Label:   value" lines become a neat two-column table
- a line ending in ":" becomes a bold heading for the text under it

Both versions go in the same email; mail apps show the HTML one and fall back
to the text one.
"""
import re

from django.utils.html import escape

BUTTONS = {
    "approve_link": ("Approve", "#1e7a4c"),
    "reject_link": ("Reject", "#b3261e"),
}
LINK_LABELS = {
    "dashboard_link": "Open your dashboard",
    "approvals_link": "See all pending requests",
    "password_link": "Choose your password",
    "site_link": "Open the leave system",
}
URL_RE = re.compile(r"https?://[^\s<>\"]+")
ROW_RE = re.compile(r"^([A-Z][A-Za-z ]{1,24}):[ \t]{2,}(\S.*)$")

FONT = "-apple-system,'Segoe UI',Roboto,'Noto Sans',Helvetica,Arial,sans-serif"
INK = "#1d2330"
MUTED = "#5a6273"


def _button(url, label, colour):
    return (
        '<td style="padding:0 10px 0 0">'
        f'<a href="{escape(url)}" style="display:inline-block;padding:11px 26px;border-radius:8px;'
        f"background:{colour};color:#ffffff;font-family:{FONT};font-size:15px;font-weight:600;"
        f'text-decoration:none">{escape(label)}</a></td>'
    )


LABELLED_LINK_RE = re.compile(r"^(?P<text>[^:]{3,80}):\s*(?P<url>https?://\S+)$")


def _linkify(line, labels):
    """Escape a line of text, turning any URL in it into a link."""
    # "See your dashboard: https://…" becomes a link reading "See your dashboard".
    labelled = LABELLED_LINK_RE.match(line.strip())
    if labelled:
        url = labelled.group("url")
        return f'<a href="{escape(url)}" style="color:#1f5fae">{escape(labelled.group("text"))}</a>'
    out, pos = [], 0
    for match in URL_RE.finditer(line):
        url = match.group(0).rstrip(".,)")
        out.append(escape(line[pos:match.start()]))
        label = labels.get(url, url)
        out.append(f'<a href="{escape(url)}" style="color:#1f5fae">{escape(label)}</a>')
        pos = match.start() + len(url)
    out.append(escape(line[pos:]))
    return "".join(out)


def text_to_html(body: str, context: dict) -> str:
    buttons = {context[k]: spec for k, spec in BUTTONS.items() if context.get(k)}
    labels = {context[k]: text for k, text in LINK_LABELS.items() if context.get(k)}

    html_parts = []
    for block in re.split(r"\n[ \t]*\n", body.strip()):
        segments = []  # (kind, payload) in order of appearance
        for raw in block.split("\n"):
            line = raw.rstrip()
            if not line.strip():
                continue
            button = next((spec + (url,) for url, spec in buttons.items() if url in line), None)
            if button:
                label, colour, url = button
                if segments and segments[-1][0] == "buttons":
                    segments[-1][1].append((url, label, colour))
                else:
                    segments.append(("buttons", [(url, label, colour)]))
                continue
            row = ROW_RE.match(line)
            if row and not URL_RE.search(line):
                if segments and segments[-1][0] == "rows":
                    segments[-1][1].append(row.groups())
                else:
                    segments.append(("rows", [row.groups()]))
                continue
            if line.endswith(":") and len(line) < 40 and not URL_RE.search(line):
                segments.append(("heading", line))
                continue
            if segments and segments[-1][0] == "text":
                segments[-1][1].append(line)
            else:
                segments.append(("text", [line]))

        for kind, payload in segments:
            if kind == "buttons":
                cells = "".join(_button(url, label, colour) for url, label, colour in payload)
                html_parts.append(
                    f'<table role="presentation" cellspacing="0" cellpadding="0" style="margin:8px 0 18px"><tr>{cells}</tr></table>'
                )
            elif kind == "rows":
                rows = "".join(
                    f'<tr><td style="padding:4px 16px 4px 0;color:{MUTED};white-space:nowrap;vertical-align:top">{escape(k)}</td>'
                    f'<td style="padding:4px 0;color:{INK};vertical-align:top">{escape(v)}</td></tr>'
                    for k, v in payload
                )
                html_parts.append(
                    f'<table role="presentation" cellspacing="0" cellpadding="0" style="margin:0 0 16px;font-size:15px">{rows}</table>'
                )
            elif kind == "heading":
                html_parts.append(f'<p style="margin:0 0 4px;font-weight:600;color:{INK}">{escape(payload)}</p>')
            else:
                text = "<br>".join(_linkify(line, labels) for line in payload)
                html_parts.append(f'<p style="margin:0 0 16px;color:{INK}">{text}</p>')

    content = "\n".join(html_parts)
    return (
        "<!doctype html><html><head><meta charset=\"utf-8\">"
        "<meta name=\"viewport\" content=\"width=device-width, initial-scale=1\"></head>"
        f'<body style="margin:0;padding:0;background:#f6f7f9">'
        f'<div style="max-width:560px;margin:0 auto;padding:24px 16px">'
        f'<div style="background:#ffffff;border:1px solid #e3e6ec;border-radius:10px;padding:24px;'
        f'font-family:{FONT};font-size:15px;line-height:1.5;color:{INK}">'
        f"{content}</div></div></body></html>"
    )
