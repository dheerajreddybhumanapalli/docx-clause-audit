"""Email notifications through AWS SES.

Bodies are small HTML documents with a plain-text alternative. Templates are
kept here so both jobs send the same wording.
"""

from __future__ import annotations

import html
import re
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from email.utils import formatdate, make_msgid
from urllib.parse import quote

GREETING_SPLIT = re.compile(r"[._+\-]")


class EmailError(RuntimeError):
    """SES rejected the message or could not be reached."""


def greeting_name(address: str) -> str:
    """``taro.yamada@example.com`` -> ``Taro``."""
    local = (address or "").split("@", 1)[0]
    first = GREETING_SPLIT.split(local)[0] or local
    return first[:1].upper() + first[1:]


def build_document_link(
    hostname: str,
    site_relative_path: str,
    username: str,
    folder: str,
    filename: str,
) -> str:
    """Deep link to a document in the user's SharePoint folder."""
    site = "/" + (site_relative_path or "").strip("/")
    if site == "/":
        site = ""
    folder_path = "/".join(quote(part, safe="") for part in folder.split("/") if part)
    return (
        f"https://{hostname}{site}/Shared%20Documents/Users/"
        f"{quote(username, safe='')}/{folder_path}/{quote(filename, safe='')}"
    )


def send_email(
    *,
    subject: str,
    body: str,
    to: str,
    sender: str,
    region: str,
    reply_to: str = "",
    html: bool = True,
    client=None,
) -> None:
    """Send one message. Raises :class:`EmailError` on failure."""
    message = MIMEMultipart("alternative")
    message["Subject"] = subject
    message["From"] = sender
    message["To"] = to
    message["Date"] = formatdate(localtime=True)
    message["Message-ID"] = make_msgid()
    if reply_to:
        message["Reply-To"] = reply_to
    message.attach(MIMEText(body, "html" if html else "plain", "utf-8"))

    if client is None:
        import boto3

        client = boto3.client("ses", region_name=region)
    try:
        client.send_raw_email(
            Source=sender,
            Destinations=[to],
            RawMessage={"Data": message.as_string()},
        )
    except Exception as exc:  # boto3 raises botocore exceptions
        raise EmailError(f"SES could not send the message: {exc}") from exc


def _page(title: str, paragraphs: list[str]) -> str:
    body = "".join(f"<p>{paragraph}</p>" for paragraph in paragraphs if paragraph)
    return (
        '<html><body style="font-family: sans-serif; line-height: 1.5;">'
        f"<h2>{html.escape(title)}</h2>{body}</body></html>"
    )


def start_email(job_name: str, greeting: str) -> tuple[str, str]:
    subject = f"{job_name} started"
    return subject, _page(
        f"{job_name} started",
        [
            f"Dear {html.escape(greeting)},",
            (
                "Your job has started. You will receive an email every 60 minutes "
                "until the job completes."
            ),
        ],
    )


def periodic_email(job_name: str, greeting: str) -> tuple[str, str]:
    subject = f"{job_name} is still running"
    return subject, _page(
        f"{job_name} is still running",
        [f"Dear {html.escape(greeting)},", "The job is still running. No action is needed."],
    )


def completion_email(
    job_name: str,
    greeting: str,
    link: str,
    elapsed_seconds: float,
    feedback_url: str = "",
) -> tuple[str, str]:
    minutes = max(0, round(elapsed_seconds / 60, 1))
    paragraphs = [
        f"Dear {html.escape(greeting)},",
        f"The job has completed. Processing time: {minutes} minutes.",
        f'<a href="{html.escape(link, quote=True)}">Open the result</a>',
    ]
    if feedback_url:
        paragraphs.append(
            f'<a href="{html.escape(feedback_url, quote=True)}">Tell us how it went</a>'
        )
    return f"{job_name} completed", _page(f"{job_name} completed", paragraphs)


def failure_email(
    job_name: str,
    greeting: str,
    run_link: str = "",
    support_contact: str = "",
) -> tuple[str, str]:
    paragraphs = [
        f"Dear {html.escape(greeting)},",
        "The job failed and could not produce a result.",
    ]
    if run_link:
        paragraphs.append(f'<a href="{html.escape(run_link, quote=True)}">Job run details</a>')
    if support_contact:
        paragraphs.append(f"Please contact support: {html.escape(support_contact)}")
    return f"{job_name} failed", _page(f"{job_name} failed", paragraphs)


def monitoring_error_email(job_name: str, greeting: str) -> tuple[str, str]:
    subject = f"{job_name} status check failed"
    return subject, _page(
        subject,
        [
            f"Dear {html.escape(greeting)},",
            (
                "The job is running, but its status could not be checked. "
                "You will not receive further status emails for this run."
            ),
        ],
    )
