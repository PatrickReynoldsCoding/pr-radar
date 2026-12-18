---
name: pr-radar-groups
description: See and change the user's PR groups in PR Radar (the local PR tracker on http://127.0.0.1:4747). Use when the user asks to sort, group, park or reorganise their open PRs, make or rename a group (for example one per ticket or epic), put a PR in a group, move a group to the back burner or back to focus, or asks what is in a group.
---

# PR Radar groups

PR Radar runs on this Mac at `http://127.0.0.1:4747`. The user sorts open PRs into groups, one per piece of work (a ticket, an epic). Groups can hold groups. The page has two lanes: **Focus** (`focus`) and the **Back burner** (`back_burner`). Each lane is an ordered list of top-level groups and of PRs that sit on their own, in no group. A subgroup, or a PR in a group, is in the lane of its top-level group. A PR is in one place at most. A PR with no place is **Unsorted** (shown at the bottom of the page); every new PR starts there. "Do this next" picks from Unsorted and Focus, never from the Back burner.

## Calls

Every call that changes something needs the header `X-PR-Radar: 1`, or PR Radar answers 403.

```bash
R=http://127.0.0.1:4747
H=(-H "X-PR-Radar: 1" -H "Content-Type: application/json")
```

| Call | Body | Does |
|---|---|---|
| `GET /api/groups` | | The whole tree: `unsorted` PRs, and the `focus` and `back_burner` lanes in order. A lane item has `kind`: `"group"` (with `prs` and `groups`, its subgroups) or `"pr"` (a PR on its own). Each PR has `id`, `repo`, `number`, `title`, `bucket`, `next_action`. PRs inside a group are sorted by PR Radar, not by you. |
| `POST /api/groups` | `{"name", "parent_id"?, "area"?, "jira_key"?}` | Makes a group. Its `id` is made from the name (`"Faster search"` → `faster-search`) and comes back in the answer. |
| `PUT /api/groups/{id}` | `{"name", "jira_key"}` | Renames a group and sets its Jira key (`null` clears it). Send both. |
| `POST /api/groups/{id}/move-into` | `{"parent_id"?, "area"?}` | Puts the group at the end of `parent_id`, or at the end of a lane when `parent_id` is `null`. `area` only counts in a lane; left out, the group stays in the lane it is in. |
| `POST /api/groups/{id}/move-before` | `{"before_group_id"}` or `{"before_pr_id"}` | Puts the group just before a group or a lane PR, with its parent and lane. Give exactly one. |
| `DELETE /api/groups/{id}` | | Deletes the group. Its PRs go to Unsorted; its subgroups move up one level. |
| `POST /api/prs/{pr_id}/move-into` | `{"parent_id"?, "area"?}` | Puts a PR in a group (`parent_id`), or on its own at the end of a lane (`parent_id` `null`, `area` `focus` or `back_burner`). URL-encode `pr_id`. |
| `POST /api/prs/{pr_id}/move-before` | `{"before_group_id"}` or `{"before_pr_id"}` | Puts a PR on its own just before a group or another lane PR. |
| `DELETE /api/prs/{pr_id}/placement` | | Sends a PR back to Unsorted. |

Errors come back as `{"detail": "..."}`: 404 for an unknown group or PR, 409 for putting a group inside itself or going before an Unsorted PR, 422 for a bad body.

## How to work

1. Always `GET /api/groups` first. Use the ids it gives; never guess one.
2. Match PRs to groups by ticket key, branch topic or title. If a match is unclear, ask the user rather than guess.
3. Make the changes, then `GET /api/groups` again to check them.
4. Tell the user in a few lines what moved where. The page shows the change at its next refresh (within 20 s).
5. Ask before deleting a group the user made, unless they asked for that delete.

## Examples

```bash
curl -s $R/api/groups | python3 -m json.tool
curl -s -X POST $R/api/groups "${H[@]}" -d '{"name": "Faster search", "jira_key": "PROJ-398"}'
curl -s -X POST $R/api/groups "${H[@]}" -d '{"name": "Backend", "parent_id": "faster-search"}'
curl -s -X POST "$R/api/prs/PR_kwDOAbc123/move-into" "${H[@]}" -d '{"parent_id": "backend"}'
curl -s -X POST "$R/api/prs/PR_kwDOXyz789/move-into" "${H[@]}" -d '{"parent_id": null, "area": "back_burner"}'
curl -s -X POST "$R/api/prs/PR_kwDOXyz789/move-before" "${H[@]}" -d '{"before_group_id": "faster-search"}'
curl -s -X POST $R/api/groups/tidy-ups/move-into "${H[@]}" -d '{"parent_id": null, "area": "back_burner"}'
```

If PR Radar does not answer, it is not running: tell the user to start it (`./scripts/start.sh` in the pr-radar repo, or the PR Radar app).
