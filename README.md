# MiniBot

One small Python bot per server. It starts on boot (systemd service `mini-bot`) and gets its abilities
from modules, one folder in `src/modules/` each.

| Module | Ability | Chat commands |
| --- | --- | --- |
| `slack_chat` | talk with the user over Slack | forwards all commands |
| `cpu_monitor` | CPU right now; warns when it stays above 20% for an hour | `!cpu` |
| `agent_status` | reports every Docker container, Python program and Claude Code session to the AgentSpace backend | `!agents` |
| `claude_chat` | answers free text with `claude -p` | `!new`, `!token` |
| built in | | `!help`, `!ping` |

A module that is missing its settings is skipped; the others still run. So you can install MiniBot with
only the parts you need.

Architecture and module details (Traditional Chinese): open [`docs/index.html`](docs/index.html).

## Install on another server

### 1. What the server needs

- Ubuntu with systemd, and a normal user that can use `sudo`
- `python3` and `python3-venv`: `sudo apt install python3 python3-venv`
- For `agent_status`: Docker, and your user in the `docker` group (`sudo usermod -aG docker $USER`, then log in again)
- For `claude_chat`: the `claude` CLI, installed and on your `PATH`

### 2. Copy the project

Copy the folder without the files that belong to the old server (`.env` holds its tokens, `.venv` and
`state` are created again by the installer). From the server that already has MiniBot:

```bash
rsync -av --exclude .env --exclude .venv --exclude 'state/*' --exclude workspace --exclude __pycache__ \
      ~/sourceCode/miniBot/  USER@NEW-SERVER:~/miniBot/
```

### 3. Run the installer

On the new server:

```bash
cd ~/miniBot
scripts/install.sh
```

It creates `.env` from `docs/env-template/.env.example`, installs the Python packages into `.venv`, and installs and starts the
`mini-bot` service. It is safe to run again at any time. At this point the bot runs, but most modules are
skipped until you fill in `.env`.

### 4. Create a Slack app for this server

Every server gets **its own Slack app**. That app is how you talk to this one server: in Slack each server
shows up as a separate bot with its own name, and you message the one you want. Two servers must never share
one app: Slack delivers each message to only one of them, so they would answer at random.

1. Open <https://api.slack.com/apps> → *Create New App* → *From a manifest* → choose your workspace.
2. Paste the content of `docs/slack-app-template/slack-app-manifest.yaml`, and change both names (`name` and `display_name`) to the
   server's name, for example `minibot-web01`. This is the name you will see in Slack.
3. *Install App* → *Install to Workspace* → copy the **Bot User OAuth Token** (`xoxb-…`).
4. *Basic Information → App-Level Tokens* → *Generate Token* with the scope `connections:write` → copy it (`xapp-…`).
5. In Slack, open your own profile → *⋮ → Copy member ID* (`U…`).

Put the three values into `~/miniBot/.env` on the new server:

```ini
SLACK_BOT_TOKEN=xoxb-...
SLACK_APP_TOKEN=xapp-...
ALLOWED_USER_IDS=U012ABCDEF
```

### 5. Fill in the rest of `.env`

Every setting is explained in [`docs/env-template/README.md`](docs/env-template/README.md); these are the other ones that differ per server.

**Name of the server**

```ini
BOT_HOST_NAME=my-server      # shown in replies and in AgentSpace; empty = the hostname
```

This is only a display name; you can change it at any time. AgentSpace recognises the server by its
**device ID**, not by this name, so renaming never creates a second device (see "Things to know").

**AgentSpace (`agent_status`)** — the server must be able to reach the backend:

```ini
AGENT_SPACE_URL=https://agent-status.palettex.ca   # public address of the AgentSpace backend
AGENT_SPACE_TOKEN=...                              # AGENT_SPACE_TOKEN from agent-space/backend/.env
```

This address accepts reports from any server that sends the right token. The dashboard is at
<https://agent-space.palettex.ca> (user name and password). Without these two settings `!agents` still
works in Slack; nothing is sent to the backend.

**Claude (`claude_chat`)** — on the new server:

```bash
claude setup-token             # browser login, prints sk-ant-oat01-…
scripts/set-claude-token.sh    # paste it; saves the token and records the date for !token
```

### 6. Restart and check

```bash
sudo systemctl restart mini-bot
journalctl -u mini-bot -n 20 --no-pager
```

The log lists each module as `loaded` or `skipped` with the reason. Then, in Slack, find the new bot under
*Apps* (search for the name from step 4) and send it `!ping`; the reply names the server and its loaded modules.

## Operate

```bash
journalctl -u mini-bot -f              # follow the log
sudo systemctl restart mini-bot        # after editing .env or adding a module
sudo systemctl stop mini-bot           # stop until the next boot
sudo systemctl disable --now mini-bot  # stop and do not start on boot
systemctl is-enabled mini-bot          # "enabled" = starts on boot
scripts/uninstall.sh                   # remove the service (the folder stays)
.venv/bin/python -m unittest discover tests
```

To update a server, copy the project again with the same `rsync` command and run `scripts/install.sh`.

## Choose the modules

`MODULES` in `.env` lists what to load; empty means every folder in `src/modules/`.

```ini
MODULES=slack_chat,cpu_monitor
```

## Add a module

Create `src/modules/<name>/__init__.py` with a `setup(bot)` function and restart the service. What `bot` offers
is listed in the docstring of `src/core.py`, with a complete example in `docs/index.html`.

## Things to know

- **Permissions of claude**: by default `claude -p` cannot edit files or run commands, because nobody can
  approve a prompt from Slack. `CLAUDE_PERMISSION_MODE` and `CLAUDE_ALLOWED_TOOLS` loosen this; anyone in
  `ALLOWED_USER_IDS` then has that power on the server.
- **CPU warning**: 60 minutes are cut into 6 samples of 10 minutes. You get one message when all 6 in a row
  are above 20%, and one more when the CPU recovers. Restarting the bot starts the count again.
- **Which programs are reported**: Python programs run by a normal user, outside containers, that are not
  system tools. Add others with `AGENT_PROCESS_MATCH`, hide some with `AGENT_PROCESS_IGNORE`.
- **Claude Code sessions**: every running session of the user MiniBot runs as is reported, interactive ones
  and `claude -p` runs, with its model. MiniBot reads them from `~/.claude/sessions`, a folder Claude Code
  keeps for itself: after a Claude Code update that changes it, the sessions simply stop showing.
  A session is shown under the name you gave it (`/rename`, or in the desktop app). Without one, its name is
  the folder and the first 7 characters of its session id, like a short git hash: `miniBot 2b34549`. The title
  Claude Code writes after the first message is shown below the name. A session is recognised by its session
  id, so renaming it keeps the same row in AgentSpace.
  Conversations of `claude_chat` are shown one row each and stay as Idle for a day after the last message.
  Turn all of this off with `AGENT_CLAUDE_SESSIONS=0`.
  The AgentSpace backend must be updated before MiniBot: an older backend rejects a report that has a Claude session in it.
- **Report interval**: `AGENT_STATUS_INTERVAL` is only the starting value. On the AgentSpace dashboard you can
  choose 5, 10, 15, 20 or 60 seconds for each server. MiniBot learns the choice from the answer to its next
  report, so it takes effect within one interval, and keeps it in `state/report_interval`.
- **Device ID**: the first time MiniBot starts on a server it creates a random ID (32 hex characters) and
  saves it in `state/device_id`. It is not derived from the hardware or the hostname. Every report to
  AgentSpace carries this ID, and AgentSpace uses it to tell servers apart. See it with `cat state/device_id`.
  - Never copy `state/device_id` to another server: two servers with the same ID are treated as one device.
    The `rsync` command above skips `state/`, so a new server gets its own ID.
  - Deleting the file gives the server a new ID: it then shows up as a new device, and the old one stays
    in AgentSpace as offline.
- **Secrets**: `.env` holds every token and is kept at mode 600. Never copy it between servers.
