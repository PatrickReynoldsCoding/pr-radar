# PR Radar

PR Radar watches your open GitHub pull requests. It tells you when someone waits on you.
It is made for people who forget things easily (for example, people with ADHD).

It runs on your Mac. It shows a web page, sends Mac alerts that stay on screen, and shows an icon in the menu bar.

## What it does

- **Do this next.** The top of the page shows the one most important thing to do.
- **One next action per PR.** For example "Reply to 2 comments from sam" or "Fix the failing checks".
- **Alerts when something changes:**
  - 💬 New comment on your PR (bots are ignored)
  - ✏️ Changes requested
  - ❌ Checks failed
  - ⚔️ Merge conflict
  - 🚀 Approved and ready to merge
  - 👀 Someone asked you to review their PR
  - 💤 A PR has gone quiet for some days. It comes again every few days (set in Settings) until the PR changes.
- **Reminders.** A PR that still needs you gets another alert after some days. Each problem has its own time (reviews, changes requested, comments, failed checks, conflicts, approved PRs, drafts, quiet PRs). Change them in Settings. Snooze a PR to stop its reminders.
- **Your own groups.** Sort PRs into groups, one per piece of work (for example a ticket or an epic). Groups can hold groups. New PRs land in **Unsorted** at the bottom of the page. Drag a PR onto a group, or use **Move to…** on the card. A PR can also sit on its own in a lane, in no group. While you drag, **Move here** gaps show between the items of each lane: drop a PR or group there to put it in that spot. Drop a group on **Drop here to put the group inside** to nest it.
- **Back burner.** Click **Park →** on a group or a PR on its own (or drag it to the lane on the right) to move it out of the way. The back burner is never in **Do this next**; Unsorted and Focus are. Alerts still come as normal. **← Focus** brings it back.
- **Claude can sort your PRs.** The install script links the `pr-radar-groups` skill into `~/.claude/skills`. Ask Claude Code, for example, "sort my unsorted PRs" or "park the tidy-ups group". It uses the local API: `GET /api/groups`, `POST /api/groups`, `PUT /api/groups/{id}`, `POST /api/groups/{id}/move-into`, `POST /api/groups/{id}/move-before`, `DELETE /api/groups/{id}`, `POST /api/prs/{pr_id}/move-into`, `POST /api/prs/{pr_id}/move-before`, `DELETE /api/prs/{pr_id}/placement`. Calls that change something need the header `X-PR-Radar: 1`.
- **Silence a PR.** Click **🔕 Silence** on a PR to stop every alert for it (Mac alerts, reminders, page pop-ups and the morning summary) until you click **Unsilence**. The PR stays in its group, with a 🔕 note on its card.
- **Focus mode.** Hold all alerts for 25, 50 or 90 minutes. You get one summary at the end.
- **Work hours.** Mac alerts only come on work days, in work hours.
- **Fast sync that is safe for your GitHub limit.** A quick check every 10 seconds asks "did any PR change?". A full check runs only when something changed, and every 5 minutes as a safety check. Change both speeds in **⚙️ Settings** on the page, or pick a speed in the menu bar under **Sync speed**. The page shows how many GitHub points your choice uses. If points get low, PR Radar slows down by itself.
- **Sync now** in the page and in the menu bar.
- **Morning summary.** One alert each work day with what needs you today.
- **Weekly report.** "What I shipped" in Markdown (merged, reviewed, opened, still open). Copy it into your 1:1 notes.
- **Jira status** next to each PR (optional).
- **Menu bar icon** (with [SwiftBar](https://github.com/swiftbar/SwiftBar)) with a count, links to each PR and focus buttons. The menu also shows how many PRs you have open. Point to that line to see all of them.

## Install

You need [uv](https://docs.astral.sh/uv/), [GitHub CLI](https://cli.github.com/) (logged in with `gh auth login`) and terminal-notifier.

```bash
brew install uv gh terminal-notifier
brew install --cask swiftbar   # optional, for the menu bar icon
./scripts/install.sh
```

The install script:
1. Makes `~/.config/pr-radar/config.toml` from `config.example.toml`. Edit it to set your GitHub orgs.
2. Starts PR Radar now and at every login.
3. Adds the menu bar plugin if SwiftBar is set up.

Then open http://127.0.0.1:4747/.

### Make alerts stay on screen

macOS has two alert styles: **Banners** go away by themselves. **Alerts** stay until you close them.

1. Open **System Settings → Notifications**.
2. Find **terminal-notifier** in the list.
3. Set the style to **Alerts**.
4. On the PR Radar page, click **Send a test Mac alert** to check.

## Settings

Sync speed: use **⚙️ Settings** on the page. It works at once, with no restart.

All other settings are in `~/.config/pr-radar/config.toml`. See `config.example.toml` for each setting.
After a change, restart PR Radar:

```bash
launchctl kickstart -k gui/$(id -u)/com.pr-radar.server
```

## Keep private names out of the repo

Put your employer and org names in `[privacy] forbidden_words` in your config.
The test `tests/test_no_private_words.py` fails if any of these words is in a repo file.
Run the tests before each commit:

```bash
uv run pytest
```

## Remove

```bash
./scripts/uninstall.sh
```

## Where things are

| What | Where |
|---|---|
| Your settings | `~/.config/pr-radar/config.toml` |
| Saved state (alerts, snoozes, silenced PRs) | `~/.local/share/pr-radar/state.json` |
| Log | `~/Library/Logs/pr-radar.log` |

## Privacy and security

- The page only listens on `127.0.0.1`, so other computers cannot open it.
- It rejects requests that use another host name, and actions need a special header. This stops other websites from reading your PRs or changing your settings.
- Tokens are never saved. PR Radar runs a command (such as `gh auth token`) each time it needs one.
