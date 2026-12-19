# MiniBot

One small Python bot per server; abilities come from modules in `src/modules/`. See `README.md`.

## Rules

- **Always update the version when MiniBot changes.** Every change to MiniBot's code (`src/`, `scripts/`,
  `systemd/`, `requirements.txt`) raises `VERSION` in `src/core.py`, in the same change:
  - a fix or small adjustment: the last number (0.2.0 → 0.2.1)
  - a new ability, setting or module: the middle number (0.2.0 → 0.3.0)
  - a change that breaks existing `.env` files or needs a newer AgentSpace backend: say so in `README.md` too

  Keep the `bot_version` in the example report in `docs/index.html` the same as `VERSION`.
  AgentSpace shows this version for every server, so it is how you see which servers still run old code.
  Changes to documents or tests alone do not need a new version.
- Run the tests before finishing: `.venv/bin/python -m unittest discover tests`.
- A change only takes effect after `sudo systemctl restart mini-bot`.
- Modules never import each other; they only meet through the `Bot` object (`src/core.py`).
