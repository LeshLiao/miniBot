# Create the Slack app

The `slack_chat` module needs a Slack app to send and receive messages. The
[`slack-app-manifest.yaml`](slack-app-manifest.yaml) in this folder is the template for that app: paste it
when you create the app and Slack sets everything up in one go. MiniBot never reads this file when it runs.

**Every computer needs its own Slack app.** In Slack each computer is a separate bot with its own name, and
you message the bot of the computer you want to talk to. Two computers cannot share one app: Slack delivers
each message to only one of them, so the answers would come from a random one.

At the end you have three values for `miniBot/.env` on that computer:

| Setting in `.env` | Looks like | Where you get it |
| --- | --- | --- |
| `SLACK_BOT_TOKEN` | `xoxb-…` | Step 2 |
| `SLACK_APP_TOKEN` | `xapp-…` | Step 3 |
| `ALLOWED_USER_IDS` | `U012ABCDEF` | Step 4 |

## Step 1: create the app from the template

1. Open <https://api.slack.com/apps> and press **Create New App**.
2. Choose **From a manifest**, then choose your workspace.
3. Switch to the **YAML** tab and paste the whole content of `slack-app-manifest.yaml`.
4. Change both names to the name of this computer, for example `minibot-web01`:
   - `display_information.name`
   - `features.bot_user.display_name`

   This is the bot name you will see in Slack.
5. Press **Next**, check the summary, and press **Create**.

## Step 2: install to the workspace and get the bot token

1. In the left menu: **Install App** → **Install to Workspace** → **Allow**.
2. Copy the **Bot User OAuth Token** (starts with `xoxb-`). This is `SLACK_BOT_TOKEN`.

## Step 3: create the app-level token

1. In the left menu: **Basic Information** → scroll to **App-Level Tokens** → **Generate Token and Scopes**.
2. Give it any name (for example `socket`), press **Add Scope**, add `connections:write`, and press **Generate**.
3. Copy the token (starts with `xapp-`). This is `SLACK_APP_TOKEN`.

## Step 4: get your member ID

Only people in `ALLOWED_USER_IDS` can use the bot; messages from anyone else are refused.

1. In Slack, click your own picture → **Profile**.
2. Press **⋮ (More)** → **Copy member ID** (starts with `U`). This is `ALLOWED_USER_IDS`.

For several people, separate the IDs with commas: `ALLOWED_USER_IDS=U012ABCDEF,U045GHIJKL`

## Step 5: fill in `.env` and restart

On that computer, edit `miniBot/.env`:

```ini
SLACK_BOT_TOKEN=xoxb-...
SLACK_APP_TOKEN=xapp-...
ALLOWED_USER_IDS=U012ABCDEF
```

```bash
sudo systemctl restart mini-bot
journalctl -u mini-bot -n 20 --no-pager     # should show "module slack_chat loaded"
```

## Step 6: test

1. In Slack, under **Apps** on the left, search for the name from step 1 and open a direct message with it.
2. Send `!ping`. It replies with the name of this computer and the modules it loaded.
3. To use it in a channel: add it with `/invite @bot-name`, then write `@bot-name !cpu`.

## What the template sets

| Setting | Effect |
| --- | --- |
| `socket_mode_enabled: true` | The computer connects out to Slack, so it needs no public URL and no open port |
| `bot_events: app_mention, message.im` | Slack tells MiniBot when someone @mentions the bot or sends it a direct message |
| `messages_tab_enabled: true` | You can send the bot a direct message |
| `always_online: true` | The bot always shows as online (this does not prove the computer is on; use `!ping`) |

The bot's permissions (the smallest set: it cannot read channel messages that do not @mention it, nor other
people's direct messages):

| Permission | Used for |
| --- | --- |
| `im:history` | reading direct messages sent to it |
| `app_mentions:read` | reading channel messages that @mention it |
| `chat:write` | replying, and sending CPU warnings |
| `reactions:write` | adding reactions to a message (👀 working on it, ✅ done) |

## Troubleshooting

| What you see | Cause and fix |
| --- | --- |
| The log shows `module slack_chat skipped` | One of the three values is empty; check `.env` and restart |
| No reply to a message | Make sure you sent a direct message, or @mentioned the bot in a channel; watch `journalctl -u mini-bot -f` to see whether it arrived |
| The reply is "you are not allowed to use this bot" | Your member ID is not in `ALLOWED_USER_IDS` |
| It answers only sometimes, or the wrong computer answers | Two computers use the same app; create one app for each |
| The direct message screen says you cannot send messages | In the app's settings open **App Home**, allow users to send messages from the Messages tab, then reinstall the app |
| A changed permission or event has no effect | Go to **Install App** and press **Reinstall to Workspace** |

A token is the bot's password: keep it only in `.env` (mode 600), never paste it into a chat or commit it to git.
