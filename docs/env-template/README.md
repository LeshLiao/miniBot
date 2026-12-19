# The settings file `.env`

Every MiniBot setting lives in `.env` at the top of the project (`miniBot/.env`). The
[`.env.example`](.env.example) in this folder is the template: it lists every setting with its default,
and contains no tokens.

## How to use it

The first time `scripts/install.sh` runs, it copies the template to `miniBot/.env`, so you normally do not
copy it by hand. To do it yourself:

```bash
cd ~/sourceCode/miniBot
cp docs/env-template/.env.example .env
chmod 600 .env
```

A change to `.env` takes effect after a restart:

```bash
sudo systemctl restart mini-bot
journalctl -u mini-bot -n 20 --no-pager     # each module shows as loaded, or skipped with the reason
```

Rules:

- One setting per line, written `NAME=value`, with no spaces around the equals sign and no quotes.
- Empty means "use the default".
- `.env` holds tokens: keep it at mode 600, keep it out of git, and do not copy it between servers.
- A module that is missing a required setting is skipped; the other modules still run.

## The minimum to fill in

| What you want | Required |
| --- | --- |
| Chat over Slack, receive CPU warnings | `SLACK_BOT_TOKEN`, `SLACK_APP_TOKEN`, `ALLOWED_USER_IDS` |
| Report status to AgentSpace | `AGENT_SPACE_URL`, `AGENT_SPACE_TOKEN` |
| Let claude answer free text | `CLAUDE_CODE_OAUTH_TOKEN` (set it with `scripts/set-claude-token.sh`) |
| Only CPU query (`!cpu`) and monitoring | nothing, the defaults are enough (but warnings need Slack to reach you) |

## All settings

### MiniBot itself

| Setting | Default | Description |
| --- | --- | --- |
| `BOT_HOST_NAME` | the computer's hostname | The name of this computer in Slack replies and in AgentSpace |
| `MODULES` | empty = all | Modules to load, comma separated, for example `slack_chat,cpu_monitor` |
| `LOG_LEVEL` | `INFO` | How detailed the log is; use `DEBUG` when looking for a problem |

### slack_chat

How to create the Slack app and get these three values: [`../slack-app-template/README.md`](../slack-app-template/README.md).

| Setting | Default | Description |
| --- | --- | --- |
| `SLACK_BOT_TOKEN` | required | Bot User OAuth Token, starts with `xoxb-` |
| `SLACK_APP_TOKEN` | required | App-Level Token, starts with `xapp-` |
| `ALLOWED_USER_IDS` | required | Slack member IDs allowed to use the bot, comma separated; CPU warnings are sent to these people too |

### cpu_monitor

| Setting | Default | Description |
| --- | --- | --- |
| `CPU_ALERT_ENABLED` | `true` | `false` turns the continuous watch off (`!cpu` still works) |
| `CPU_ALERT_PERCENT` | `20` | Warning threshold (%) |
| `CPU_ALERT_MINUTES` | `60` | How long the CPU must stay above the threshold before a warning (minutes) |
| `CPU_ALERT_SAMPLES` | `6` | How many slices that time is cut into; the average of every slice must be above the threshold |

What the defaults mean: 60 minutes are cut into 6 slices of 10 minutes each. When all 6 are above 20% you get
one message, and one more when the CPU recovers.

### agent_status

| Setting | Default | Description |
| --- | --- | --- |
| `AGENT_SPACE_URL` | `http://127.0.0.1:8790` | Address of the AgentSpace backend. When the backend is on another computer, use that computer's HTTPS address |
| `AGENT_SPACE_TOKEN` | none | The backend's API token: `AGENT_SPACE_TOKEN` in `agent-space/backend/.env`. When the backend is on the same computer, `install.sh` fills it in |
| `AGENT_STATUS_INTERVAL` | `20` | Seconds between two reports (minimum 5). Only the starting value: once an interval is chosen for this computer on the AgentSpace dashboard, MiniBot keeps that one in `state/report_interval` and it wins over this setting. Delete that file to go back to this setting |
| `AGENT_PROCESS_MATCH` | empty | Extra programs to report: any process whose command line contains one of these words, comma separated, for example `node,my-daemon`. Python programs are found automatically |
| `AGENT_PROCESS_IGNORE` | `/tmp/` | Processes whose command line contains one of these words are not reported |
| `CPU_SUSTAINABLE_PERCENT` | empty | For a burstable cloud server (AWS Lightsail, EC2 T instances): the CPU baseline of its plan in percent, for example `20`. AgentSpace draws it as a dashed line on the CPU chart of this computer: below it is the sustainable zone. Empty = no line |
| `AGENT_CLAUDE_SESSIONS` | `1` | Report the running Claude Code sessions of this user, and the conversations of `claude_chat`. `0` turns it off |

With `AGENT_SPACE_URL` or `AGENT_SPACE_TOKEN` empty, `!agents` still works; nothing is reported to the backend.

### claude_chat

| Setting | Default | Description |
| --- | --- | --- |
| `CLAUDE_CODE_OAUTH_TOKEN` | none | The one-year Claude token. Run `claude setup-token`, then write it with `scripts/set-claude-token.sh`, which also records the date so `!token` can count the days left |
| `CLAUDE_BIN` | found on `PATH` | Full path of the `claude` command; the module is skipped when it cannot be found |
| `CLAUDE_WORKDIR` | `./workspace` | The folder claude runs in |
| `CLAUDE_TIMEOUT` | `600` | Longest wait for one answer, in seconds |
| `CLAUDE_MODEL` | claude's default | Use a specific model |
| `CLAUDE_PERMISSION_MODE` | empty | Empty = claude cannot edit files or run commands. Other values: `acceptEdits`, `bypassPermissions`, ... |
| `CLAUDE_ALLOWED_TOOLS` | empty | Tools approved in advance, comma separated, for example `Read,Bash(git status)` |
| `CLAUDE_EXTRA_ARGS` | empty | Any other arguments for `claude -p` |
| `MAX_CONCURRENT` | `2` | How many questions are handled at the same time |

After you loosen `CLAUDE_PERMISSION_MODE` or `CLAUDE_ALLOWED_TOOLS`, everyone in `ALLOWED_USER_IDS` can do those
things on this computer through Slack. Set them with care.

## Adding a setting

In a module, read it with `bot.get("MY_SETTING", "default")`; nothing else needs registering. Then add one line
to `.env.example` and one to this document, so other people know the setting exists.
