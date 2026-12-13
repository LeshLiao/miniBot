"""slack-chat: talk with the user over Slack (Socket Mode: no public URL needed).

- DMs and @mentions from ALLOWED_USER_IDS are handled: `!commands` by the module that
  registered them, any other text by bot.text_handler (the claude_chat module) when present.
- Becomes the bot's notifier: bot.notify(text) sends a DM to every allowed user.
"""
from __future__ import annotations

import html
import logging
import re

from slack_bolt import App
from slack_bolt.adapter.socket_mode import SocketModeHandler
from slack_sdk.errors import SlackApiError

from core import ModuleSkipped

log = logging.getLogger(__name__)
_MENTION = re.compile(r"<@[A-Z0-9]+>")
CHUNK_SIZE = 3500


def clean_prompt(text: str) -> str:
    """Strip @mentions and undo Slack's &lt; &gt; &amp; escaping."""
    return html.unescape(_MENTION.sub("", text or "")).strip()


def split_message(text: str, size: int = CHUNK_SIZE) -> list[str]:
    """Split long text into Slack-sized chunks, preferring line breaks."""
    chunks: list[str] = []
    while len(text) > size:
        cut = text.rfind("\n", 0, size)
        if cut < size // 2:
            cut = size
        chunks.append(text[:cut])
        text = text[cut:].lstrip("\n")
    if text:
        chunks.append(text)
    return chunks


def setup(bot) -> None:
    bot_token, app_token = bot.get("SLACK_BOT_TOKEN"), bot.get("SLACK_APP_TOKEN")
    allowed = frozenset(bot.get("ALLOWED_USER_IDS").replace(",", " ").split())
    if not (bot_token and app_token and allowed):
        raise ModuleSkipped("set SLACK_BOT_TOKEN, SLACK_APP_TOKEN and ALLOWED_USER_IDS in .env")

    app = App(token=bot_token)

    def post(client, channel: str, thread_ts: str | None, text: str) -> None:
        for chunk in split_message(text):
            try:
                client.chat_postMessage(channel=channel, thread_ts=thread_ts, markdown_text=chunk)
            except SlackApiError:  # Slack rejected the Markdown form; fall back to plain text
                client.chat_postMessage(channel=channel, thread_ts=thread_ts, text=chunk)

    def react(client, event, name: str, remove: bool = False) -> None:
        try:
            call = client.reactions_remove if remove else client.reactions_add
            call(channel=event["channel"], timestamp=event["ts"], name=name)
        except SlackApiError:
            pass  # reactions are decoration only

    def handle(event: dict, client, is_dm: bool) -> None:
        user = event.get("user")
        if event.get("bot_id") or event.get("subtype") or not user:
            return
        channel = event["channel"]
        # DMs are one continuous conversation; in channels each thread is its own.
        thread_ts = event.get("thread_ts") or (None if is_dm else event["ts"])
        conversation = f"{channel}:{thread_ts or 'dm'}"

        if user not in allowed:
            log.warning("rejected message from non-allowed user %s", user)
            post(client, channel, thread_ts, f"Sorry <@{user}>, you are not allowed to use this bot.")
            return

        text = clean_prompt(event.get("text", ""))
        reply = bot.run_command(text, conversation) if text else "Send me a message, or `!help`."
        if reply is None and bot.text_handler is None:
            reply = "I only understand commands here. Try `!help`."
        if reply is not None:
            post(client, channel, thread_ts, reply)
            return

        react(client, event, "eyes")  # free text: can take a while
        try:
            post(client, channel, thread_ts, bot.text_handler(text, conversation))
            react(client, event, "white_check_mark")
        except Exception as exc:  # keep the bot alive whatever happens to one message
            log.exception("failed to handle message")
            post(client, channel, thread_ts, f":warning: {exc}")
            react(client, event, "x")
        finally:
            react(client, event, "eyes", remove=True)

    @app.event("app_mention")
    def on_mention(event, client):
        handle(event, client, is_dm=False)

    @app.event("message")
    def on_message(event, client):
        if event.get("channel_type") == "im":
            handle(event, client, is_dm=True)

    def notify(text: str) -> None:
        for user_id in sorted(allowed):
            app.client.chat_postMessage(channel=user_id, text=text)

    bot.notifiers.append(notify)
    SocketModeHandler(app, app_token).connect()  # background threads; reconnects on its own
