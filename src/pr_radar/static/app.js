"use strict";

const REFRESH_MS = 20000;
const ACTION_HEADERS = { "X-PR-Radar": "1" };

const CHECK_CHIPS = {
  SUCCESS: ["green", "✅ Checks pass"],
  FAILURE: ["red", "❌ Checks fail"],
  ERROR: ["red", "❌ Checks error"],
  PENDING: ["amber", "⏳ Checks running"],
  EXPECTED: ["amber", "⏳ Checks waiting"],
};
const REVIEW_CHIPS = {
  APPROVED: ["green", "👍 Approved"],
  CHANGES_REQUESTED: ["red", "✏️ Changes requested"],
  REVIEW_REQUIRED: ["", "👀 Needs review"],
};
const EVENT_ICONS = {
  new_comment: "💬",
  changes_requested: "✏️",
  ci_failed: "❌",
  merge_conflict: "⚔️",
  ready_to_merge: "🚀",
  review_requested: "👀",
  stale: "💤",
};
const SUMMARY_CHIPS = [
  ["to_reply", "red", "💬 to reply"],
  ["to_review", "red", "👀 to review"],
  ["to_fix", "red", "🛠️ to fix"],
  ["ready_to_merge", "green", "🚀 ready to merge"],
  ["waiting", "", "⏳ waiting"],
  ["stale", "amber", "💤 gone quiet"],
];

let seenEventIds = null;
let latestDashboard = null;
let draggedItem = null;

function el(tag, attributes = {}, children = []) {
  const node = document.createElement(tag);
  for (const [name, value] of Object.entries(attributes)) {
    if (name === "text") node.textContent = value;
    else if (name === "className") node.className = value;
    else if (name.startsWith("on")) node.addEventListener(name.slice(2), value);
    else node.setAttribute(name, value);
  }
  for (const child of [].concat(children)) {
    if (child) node.append(child);
  }
  return node;
}

function externalLink(url, children, className = "") {
  return el("a", { href: url, target: "_blank", rel: "noopener noreferrer", className }, children);
}

function chip(colour, text, url) {
  const className = `chip ${colour}`.trim();
  return url ? externalLink(url, text, className) : el("span", { className, text });
}

function timeAgo(isoText) {
  const minutes = Math.round((Date.now() - new Date(isoText).getTime()) / 60000);
  if (minutes < 1) return "just now";
  if (minutes < 60) return `${minutes} min ago`;
  const hours = Math.round(minutes / 60);
  if (hours < 24) return `${hours} h ago`;
  return `${Math.round(hours / 24)} days ago`;
}

function clockTime(isoText) {
  return new Date(isoText).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
}

async function api(path, method = "GET", body = null) {
  const headers = method === "GET" ? {} : { ...ACTION_HEADERS, ...(body ? { "Content-Type": "application/json" } : {}) };
  const response = await fetch(path, { method, headers, body: body ? JSON.stringify(body) : undefined });
  if (!response.ok) throw new Error(`${method} ${path} failed: ${response.status}`);
  const type = response.headers.get("content-type") || "";
  if (type.includes("application/json")) return response.json();
  return response.text();
}

function minutesUntilTomorrowMorning() {
  const tomorrow = new Date();
  tomorrow.setDate(tomorrow.getDate() + 1);
  tomorrow.setHours(9, 0, 0, 0);
  return Math.round((tomorrow - Date.now()) / 60000);
}

const SNOOZE_CHOICES = [
  ["1 hour", () => 60],
  ["4 hours", () => 240],
  ["Until tomorrow 9:00", minutesUntilTomorrowMorning],
  ["1 week", () => 60 * 24 * 7],
];

function snoozeMenu(view) {
  const wrapper = el("div", { className: "snooze-menu" });
  const options = el("div", { hidden: "" });
  for (const [label, minutes] of SNOOZE_CHOICES) {
    options.append(
      el("button", {
        className: "link-button",
        type: "button",
        text: label,
        onclick: async () => {
          await api(`/api/snooze/${encodeURIComponent(view.id)}?minutes=${minutes()}`, "POST");
          await refreshView();
        },
      }),
    );
  }
  const toggle = el("button", {
    className: "button small",
    type: "button",
    text: "😴 Snooze",
    onclick: () => options.toggleAttribute("hidden"),
  });
  wrapper.append(toggle, options);
  return wrapper;
}

function cardChips(view) {
  const chips = [chip("", `${view.repo.split("/").pop()} #${view.number}`)];
  if (view.role === "review") chips.push(chip("blue", `👤 by ${view.author}`));
  if (view.is_draft) chips.push(chip("", "📝 Draft"));
  if (view.check_state && CHECK_CHIPS[view.check_state]) chips.push(chip(...CHECK_CHIPS[view.check_state]));
  if (view.role === "mine" && view.review_decision && REVIEW_CHIPS[view.review_decision]) {
    chips.push(chip(...REVIEW_CHIPS[view.review_decision]));
  }
  if (view.mergeable === "CONFLICTING") chips.push(chip("red", "⚔️ Conflict"));
  const idleText = view.days_idle === 0 ? "🕒 Active today" : `🕒 Quiet ${view.days_idle} day(s)`;
  chips.push(chip(view.is_stale ? "amber" : "", idleText));
  for (const issue of view.jira) chips.push(chip("blue", `🎫 ${issue.key}: ${issue.status}`, issue.url));
  return chips;
}

function plainText(markdown) {
  return markdown.replace(/[*`#>]+/g, "").replace(/\s+/g, " ").trim();
}

function waitingComments(view) {
  if (!view.waiting_comments.length) return null;
  const items = view.waiting_comments.slice(-3).map((comment) =>
    el("li", {}, externalLink(comment.url, [el("strong", { text: comment.author }), plainText(comment.body).slice(0, 160)])),
  );
  return el("ul", { className: "comments" }, items);
}

function actionButton(text, path, method) {
  return el("button", {
    className: "button small",
    type: "button",
    text,
    onclick: async () => {
      await api(path, method);
      await refreshView();
    },
  });
}

function card(view, snoozedUntil, isSilenced, placeControlNodes) {
  const buttons = [externalLink(view.url, "Open PR ↗", "button small primary")];
  const silencePath = `/api/silence/${encodeURIComponent(view.id)}`;
  if (isSilenced) {
    buttons.push(el("span", { className: "muted", text: "🔕 Silenced: no alerts" }));
    buttons.push(actionButton("Unsilence", silencePath, "DELETE"));
  } else if (snoozedUntil) {
    buttons.push(el("span", { className: "muted", text: `Snoozed until ${new Date(snoozedUntil).toLocaleString()}` }));
    buttons.push(
      el("button", {
        className: "button small",
        type: "button",
        text: "Wake up",
        onclick: async () => {
          await api(`/api/snooze/${encodeURIComponent(view.id)}`, "DELETE");
          await refreshView();
        },
      }),
    );
  } else if (view.bucket === "needs_you") {
    buttons.push(snoozeMenu(view));
  }
  if (!isSilenced) buttons.push(actionButton("🔕 Silence", silencePath, "POST"));
  buttons.push(...placeControlNodes);
  const isResting = isSilenced || Boolean(snoozedUntil);
  const article = el("article", { className: `card ${view.bucket}${isResting ? " resting" : ""}`, draggable: "true" }, [
    el("div", { className: "action" }, [el("span", { className: "grip", "aria-hidden": "true", text: "⋮⋮" }), " ", view.next_action]),
    el("div", { className: "title" }, externalLink(view.url, view.title)),
    el("div", { className: "meta" }, cardChips(view)),
    waitingComments(view),
    el("div", { className: "buttons" }, buttons),
  ]);
  makeDraggable(article, { kind: "pr", id: view.id });
  return article;
}

function renderNextUp(views, snoozed, silenced, hasChecked, focusPrIds, groupPathByPr) {
  const box = document.getElementById("next-up");
  if (!hasChecked) {
    box.replaceChildren(el("div", { className: "action", text: "📡 Checking GitHub…" }));
    return;
  }
  const active = views.filter((view) => focusPrIds.has(view.id) && !snoozed[view.id] && !silenced.has(view.id));
  const next = active.find((view) => view.bucket === "needs_you") || active.find((view) => view.bucket === "easy_win");
  box.replaceChildren();
  box.classList.toggle("done", !next);
  if (!next) {
    box.append(
      el("div", { className: "label", text: "Do this next" }),
      el("div", { className: "action", text: "🎉 Nothing needs you right now" }),
      el("div", { className: "pr-title", text: "Good time for deep work. I will tell you when something changes." }),
    );
    return;
  }
  box.append(
    el("div", { className: "label", text: "Do this next" }),
    el("div", { className: "action", text: next.next_action }),
    el("div", { className: "pr-title", text: `${next.title} · ${next.repo.split("/").pop()} #${next.number} · ${groupPathByPr.get(next.id) || "Unsorted"}` }),
    externalLink(next.url, "Open PR ↗", "button primary"),
  );
}

function renderSummary(summary) {
  const chips = [];
  for (const [field, colour, label] of SUMMARY_CHIPS) {
    if (summary[field]) chips.push(chip(colour, `${summary[field]} ${label}`));
  }
  document.getElementById("summary").replaceChildren(...chips);
}

const AREA_FOCUS = "focus";
const AREA_BACK_BURNER = "back_burner";
const AREA_NAMES = { [AREA_FOCUS]: "Focus", [AREA_BACK_BURNER]: "Back burner" };
const UNSORTED_PLACE = "unsorted";
const GROUP_PLACE_PREFIX = "group:";
const CLOSED_GROUPS_KEY = "pr-radar-closed-groups";
const OPEN_PARKED_GROUPS_KEY = "pr-radar-open-parked-groups";
const BUCKET_COUNT_LABELS = [
  ["needs_you", "need you"],
  ["easy_win", "easy win"],
  ["waiting", "waiting"],
];
const NOTICE_MS = 6000;
const closedGroupIds = new Set(JSON.parse(localStorage.getItem(CLOSED_GROUPS_KEY) || "[]"));
const openParkedGroupIds = new Set(JSON.parse(localStorage.getItem(OPEN_PARKED_GROUPS_KEY) || "[]"));
let saveGroupDetails = null;

const isPr = (item) => item.kind === "pr";
const isAnyItem = () => true;
const isOtherGroup = (groupId) => (item) => item.kind === "group" && item.id !== groupId;
const isOtherItem = (laneItem) => (item) => !(item.kind === laneItem.kind && item.id === laneItem.id);
const groupsIn = (laneItems) => laneItems.filter((item) => item.kind === "group");

function allPrsOf(laneItem) {
  if (laneItem.kind === "pr") return [laneItem];
  return laneItem.prs.concat(...laneItem.groups.map(allPrsOf));
}

function focusPrIdsOf(tree) {
  const focusPrs = tree.unsorted.concat(...tree.focus.map(allPrsOf));
  return new Set(focusPrs.map((pr) => pr.id));
}

function groupPathByPrOf(tree) {
  const pathByPr = new Map();
  const visit = (node, parentPath) => {
    const path = parentPath ? `${parentPath} › ${node.name}` : node.name;
    for (const pr of node.prs) pathByPr.set(pr.id, path);
    for (const subgroup of node.groups) visit(subgroup, path);
  };
  for (const area of [AREA_FOCUS, AREA_BACK_BURNER]) {
    for (const laneItem of tree[area]) {
      if (laneItem.kind === "pr") pathByPr.set(laneItem.id, AREA_NAMES[area]);
      else visit(laneItem, "");
    }
  }
  return pathByPr;
}

function placeChoicesOf(tree) {
  const choices = [
    { place: UNSORTED_PLACE, label: "Unsorted" },
    { place: AREA_FOCUS, label: "Focus, in no group" },
    { place: AREA_BACK_BURNER, label: "Back burner, in no group" },
  ];
  const visit = (node, depth, areaLabel) => {
    choices.push({ place: `${GROUP_PLACE_PREFIX}${node.id}`, label: `${"— ".repeat(depth)}${node.name}${areaLabel}` });
    for (const subgroup of node.groups) visit(subgroup, depth + 1, areaLabel);
  };
  for (const node of groupsIn(tree.focus)) visit(node, 0, "");
  for (const node of groupsIn(tree.back_burner)) visit(node, 0, " (back burner)");
  return choices;
}

function groupSummary(prs) {
  const parts = [`${prs.length} PR${prs.length === 1 ? "" : "s"}`];
  for (const [bucket, label] of BUCKET_COUNT_LABELS) {
    const count = prs.filter((pr) => pr.bucket === bucket).length;
    if (count > 0) parts.push(`${count} ${label}`);
  }
  return parts.join(" · ");
}

async function groupApi(path, method, body = null) {
  const headers = { ...ACTION_HEADERS, "Content-Type": "application/json" };
  const response = await fetch(path, { method, headers, body: body ? JSON.stringify(body) : undefined });
  if (response.ok) return;
  const problem = await response.json().catch(() => ({}));
  throw new Error(typeof problem.detail === "string" ? problem.detail : `PR Radar answered ${response.status}`);
}

function itemPath(item) {
  return `/api/${item.kind === "pr" ? "prs" : "groups"}/${encodeURIComponent(item.id)}`;
}

function moveItemInto(item, move) {
  return groupApi(`${itemPath(item)}/move-into`, "POST", move);
}

function moveItemBefore(item, nextItem) {
  const move = nextItem.kind === "pr" ? { before_pr_id: nextItem.id } : { before_group_id: nextItem.id };
  return groupApi(`${itemPath(item)}/move-before`, "POST", move);
}

function sendPrToUnsorted(prId) {
  return groupApi(`/api/prs/${encodeURIComponent(prId)}/placement`, "DELETE");
}

function movePrToPlace(prId, place) {
  const pr = { kind: "pr", id: prId };
  if (place === UNSORTED_PLACE) return sendPrToUnsorted(prId);
  if (place.startsWith(GROUP_PLACE_PREFIX)) return moveItemInto(pr, { parent_id: place.slice(GROUP_PLACE_PREFIX.length) });
  return moveItemInto(pr, { parent_id: null, area: place });
}

function showNotice(text) {
  const notice = el("div", { className: "toast", role: "status", text });
  document.getElementById("toasts").prepend(notice);
  setTimeout(() => notice.remove(), NOTICE_MS);
}

async function runGroupAction(action) {
  try {
    await action();
  } catch (error) {
    showNotice(`⚠️ Could not do that: ${error.message}`);
  }
  if (document.activeElement) document.activeElement.blur();
  await refreshView();
}

function isUserBusyWithGroups() {
  const isChoosingPlace = document.activeElement && document.activeElement.classList.contains("move-select");
  return draggedItem !== null || isChoosingPlace || document.querySelector(".group-menu[open]") !== null;
}

function clearDropHighlights() {
  for (const node of document.querySelectorAll(".drop-here")) node.classList.remove("drop-here");
}

function endDrag() {
  draggedItem = null;
  document.body.classList.remove("dragging-pr", "dragging-group");
  clearDropHighlights();
}

function makeDraggable(node, item) {
  node.addEventListener("dragstart", (event) => {
    event.stopPropagation();
    draggedItem = item;
    event.dataTransfer.effectAllowed = "move";
    event.dataTransfer.setData("text/plain", item.id);
    document.body.classList.add(`dragging-${item.kind}`);
  });
  node.addEventListener("dragend", endDrag);
}

function acceptDrops(node, accepts, dropItem) {
  node.addEventListener("dragover", (event) => {
    if (draggedItem === null || !accepts(draggedItem)) return;
    event.preventDefault();
    event.stopPropagation();
    if (!node.classList.contains("drop-here")) {
      clearDropHighlights();
      node.classList.add("drop-here");
    }
  });
  node.addEventListener("dragleave", (event) => {
    if (!node.contains(event.relatedTarget)) node.classList.remove("drop-here");
  });
  node.addEventListener("drop", (event) => {
    if (draggedItem === null || !accepts(draggedItem)) return;
    event.preventDefault();
    event.stopPropagation();
    const item = draggedItem;
    endDrag();
    runGroupAction(() => dropItem(item));
  });
}

function placeSelect(view, currentPlace, placeChoices) {
  const select = el("select", { className: "move-select", "aria-label": `Move "${view.title}"` });
  select.append(el("option", { value: "", text: "Move to…", disabled: "", selected: "" }));
  for (const choice of placeChoices) {
    if (choice.place !== currentPlace) select.append(el("option", { value: choice.place, text: choice.label }));
  }
  select.addEventListener("change", () => runGroupAction(() => movePrToPlace(view.id, select.value)));
  return select;
}

function parkButton(item, area) {
  const isParked = area === AREA_BACK_BURNER;
  return el("button", {
    className: "button small",
    type: "button",
    text: isParked ? "← Focus" : "Park →",
    title: isParked ? "Move back to Focus" : "Move to the back burner",
    onclick: () => runGroupAction(() => moveItemInto(item, { parent_id: null, area: isParked ? AREA_FOCUS : AREA_BACK_BURNER })),
  });
}

function placeControls(view, currentPlace, placeChoices) {
  const controls = [];
  if (currentPlace === AREA_FOCUS || currentPlace === AREA_BACK_BURNER) controls.push(parkButton({ kind: "pr", id: view.id }, currentPlace));
  controls.push(placeSelect(view, currentPlace, placeChoices));
  return controls;
}

function cardFor(prId, currentPlace, context) {
  const view = context.viewById.get(prId);
  if (!view) return null;
  return card(view, context.snoozed[view.id], context.silenced.has(view.id), placeControls(view, currentPlace, context.placeChoices));
}

function laneGap(nextItem, area) {
  const isLaneEnd = nextItem === null;
  const text = isLaneEnd && area === AREA_BACK_BURNER ? "Drop a group or PR here to park it" : "Move here";
  const gap = el("div", { className: isLaneEnd && area === AREA_BACK_BURNER ? "gap drop-zone" : "gap" }, el("span", { text }));
  if (isLaneEnd) acceptDrops(gap, isAnyItem, (item) => moveItemInto(item, { parent_id: null, area }));
  else acceptDrops(gap, isOtherItem(nextItem), (item) => moveItemBefore(item, nextItem));
  return gap;
}

function subgroupGap(subgroup) {
  const gap = el("div", { className: "gap" }, el("span", { text: "Move here" }));
  acceptDrops(gap, isOtherGroup(subgroup.id), (item) => moveItemBefore(item, subgroup));
  return gap;
}

function isGroupOpen(node, isTopLevel) {
  if (isTopLevel && node.area === AREA_BACK_BURNER) return openParkedGroupIds.has(node.id);
  return !closedGroupIds.has(node.id);
}

function toggleGroup(node, isTopLevel) {
  const isParkedTopLevel = isTopLevel && node.area === AREA_BACK_BURNER;
  const ids = isParkedTopLevel ? openParkedGroupIds : closedGroupIds;
  if (ids.has(node.id)) ids.delete(node.id);
  else ids.add(node.id);
  localStorage.setItem(isParkedTopLevel ? OPEN_PARKED_GROUPS_KEY : CLOSED_GROUPS_KEY, JSON.stringify([...ids]));
  renderGroups(latestDashboard, new Set(latestDashboard.silenced));
}

function menuButton(text, action) {
  return el("button", {
    className: "link-button",
    type: "button",
    text,
    onclick: (click) => {
      click.target.closest("details").open = false;
      action();
    },
  });
}

function confirmDeleteGroup(node) {
  const question = `Delete the group "${node.name}"? Its PRs go to Unsorted. Groups inside it move up one level.`;
  if (confirm(question)) runGroupAction(() => groupApi(`/api/groups/${encodeURIComponent(node.id)}`, "DELETE"));
}

function groupMenu(node, isTopLevel) {
  const items = [
    menuButton("Rename", () =>
      openGroupDialog({
        heading: "Rename group",
        name: node.name,
        jiraKey: node.jira_key,
        save: (details) => groupApi(`/api/groups/${encodeURIComponent(node.id)}`, "PUT", details),
      }),
    ),
    menuButton("Add a group inside", () =>
      openGroupDialog({
        heading: `New group inside "${node.name}"`,
        name: "",
        jiraKey: null,
        save: (details) => groupApi("/api/groups", "POST", { ...details, parent_id: node.id }),
      }),
    ),
  ];
  if (!isTopLevel) items.push(menuButton("Move to top level", () => runGroupAction(() => moveItemInto(node, { parent_id: null }))));
  items.push(menuButton("Delete group", () => confirmDeleteGroup(node)));
  return el("details", { className: "group-menu" }, [
    el("summary", { className: "button small", "aria-label": `Actions for ${node.name}`, text: "⋯" }),
    el("div", {}, items),
  ]);
}

function groupBody(node, depth, context) {
  const body = el("div", { className: "group-body" });
  for (const pr of node.prs) {
    const prCard = cardFor(pr.id, `${GROUP_PLACE_PREFIX}${node.id}`, context);
    if (prCard) body.append(prCard);
  }
  for (const subgroup of node.groups) body.append(subgroupGap(subgroup), groupSection(subgroup, depth + 1, context));
  if (node.prs.length === 0 && node.groups.length === 0) body.append(el("div", { className: "empty", text: "Empty. Drag PRs here." }));
  const insideZone = el("div", { className: "drop-zone inside-zone", text: `Drop here to put the group inside "${node.name}"` });
  acceptDrops(insideZone, isOtherGroup(node.id), (item) => moveItemInto(item, { parent_id: node.id }));
  body.append(insideZone);
  return body;
}

function groupSection(node, depth, context) {
  const isTopLevel = depth === 0;
  const isOpen = isGroupOpen(node, isTopLevel);
  const head = el("div", { className: "group-head", draggable: "true" }, [
    el("span", { className: "grip", "aria-hidden": "true", text: "⋮⋮" }),
    el("button", {
      className: "icon-button",
      type: "button",
      "aria-expanded": String(isOpen),
      "aria-label": `Open or close ${node.name}`,
      text: isOpen ? "▾" : "▸",
      onclick: () => toggleGroup(node, isTopLevel),
    }),
    el(isTopLevel ? "h3" : "h4", { text: node.name }),
    node.jira_key ? chip("blue", `🎫 ${node.jira_key}`) : null,
    el("span", { className: "muted group-summary", text: groupSummary(allPrsOf(node)) }),
    el("span", { className: "spacer" }),
    isTopLevel ? parkButton(node, node.area) : null,
    groupMenu(node, isTopLevel),
  ]);
  makeDraggable(head, { kind: "group", id: node.id });
  const section = el("section", { className: isTopLevel ? "pr-group" : "pr-group subgroup" }, [head]);
  if (isOpen) section.append(groupBody(node, depth, context));
  acceptDrops(section, isPr, (item) => moveItemInto(item, { parent_id: node.id }));
  return section;
}

function renderLane(laneItems, area, context) {
  const nodes = [];
  for (const laneItem of laneItems) {
    nodes.push(laneGap(laneItem, area));
    nodes.push(laneItem.kind === "group" ? groupSection(laneItem, 0, context) : cardFor(laneItem.id, area, context));
  }
  nodes.push(laneGap(null, area));
  return nodes.filter(Boolean);
}

function renderGroups(dashboard, silenced) {
  const tree = dashboard.groups;
  const context = {
    viewById: new Map(dashboard.views.map((view) => [view.id, view])),
    snoozed: dashboard.snoozed_until,
    silenced,
    placeChoices: placeChoicesOf(tree),
  };
  const unsortedCards = tree.unsorted.map((pr) => cardFor(pr.id, UNSORTED_PLACE, context)).filter(Boolean);
  document.getElementById("unsorted-cards").replaceChildren(
    ...(unsortedCards.length ? unsortedCards : [el("div", { className: "empty", text: "Nothing new to sort 👌" })]),
  );
  document.getElementById("unsorted-count").textContent = unsortedCards.length ? `(${unsortedCards.length})` : "";
  const focusHint = tree.focus.length ? [] : [el("div", { className: "empty", text: "Nothing here yet. Click + New group, drag PRs up from Unsorted, or ask Claude to sort them." })];
  document.getElementById("focus-groups").replaceChildren(...focusHint, ...renderLane(tree.focus, AREA_FOCUS, context));
  document.getElementById("back-burner-groups").replaceChildren(...renderLane(tree.back_burner, AREA_BACK_BURNER, context));
}

function openGroupDialog({ heading, name, jiraKey, save }) {
  document.getElementById("group-dialog-heading").textContent = heading;
  document.getElementById("group-name").value = name;
  document.getElementById("group-jira-key").value = jiraKey || "";
  saveGroupDetails = save;
  document.getElementById("group-dialog").showModal();
}

function wireGroups() {
  const dialog = document.getElementById("group-dialog");
  document.getElementById("new-group-button").addEventListener("click", () =>
    openGroupDialog({ heading: "New group", name: "", jiraKey: null, save: (details) => groupApi("/api/groups", "POST", details) }),
  );
  document.getElementById("group-form").addEventListener("submit", (submit) => {
    submit.preventDefault();
    const details = {
      name: document.getElementById("group-name").value.trim(),
      jira_key: document.getElementById("group-jira-key").value.trim() || null,
    };
    if (!details.name) return;
    dialog.close();
    runGroupAction(() => saveGroupDetails(details));
  });
  acceptDrops(document.getElementById("unsorted"), isPr, (item) => sendPrToUnsorted(item.id));
}

function renderStatus(dashboard) {
  const parts = [];
  if (dashboard.login) parts.push(`@${dashboard.login}`);
  if (dashboard.checked_at) parts.push(`synced ${clockTime(dashboard.checked_at)}`);
  parts.push(`every ${dashboard.light_check_seconds_now} s`);
  if (dashboard.light_check_seconds_now > dashboard.sync.light_check_seconds) parts.push("slowed down: GitHub points are low");
  if (!dashboard.is_work_time) parts.push("outside work hours: Mac alerts are off");
  document.getElementById("status").textContent = parts.join(" · ");

  const errorBanner = document.getElementById("error-banner");
  errorBanner.hidden = !dashboard.error;
  errorBanner.textContent = dashboard.error ? `⚠️ Could not check GitHub: ${dashboard.error}` : "";

  const focusBanner = document.getElementById("focus-banner");
  focusBanner.hidden = !dashboard.focus_until;
  focusBanner.replaceChildren();
  if (dashboard.focus_until) {
    focusBanner.append(
      `🎯 Focus mode until ${clockTime(dashboard.focus_until)}. Mac alerts are on hold.`,
      el("button", { className: "button small", type: "button", text: "End focus", onclick: endFocus }),
    );
  }

  const unread = document.getElementById("unread");
  unread.hidden = dashboard.unread === 0;
  unread.textContent = String(dashboard.unread);
  const needsYou = dashboard.summary.to_reply + dashboard.summary.to_review + dashboard.summary.to_fix;
  document.title = needsYou ? `(${needsYou}) PR Radar` : "PR Radar";
}

async function openEvent(event) {
  window.open(event.url, "_blank", "noopener");
  await api(`/api/events/${encodeURIComponent(event.id)}/read`, "POST");
  await refreshView();
}

function eventContent(event) {
  return [
    el("span", { className: "what", text: `${EVENT_ICONS[event.kind] || "•"} ${event.pr_title}` }),
    el("span", { text: event.message }),
    el("div", { className: "when", text: `${event.repo.split("/").pop()} · ${timeAgo(event.created_at)}` }),
  ];
}

function renderFeed(events) {
  const items = events.map((event) =>
    el("li", { className: event.read ? "" : "unread" }, [
      el("a", { href: event.url, onclick: (click) => { click.preventDefault(); openEvent(event); } }, eventContent(event)),
    ]),
  );
  document.getElementById("feed-list").replaceChildren(...(items.length ? items : [el("li", { className: "empty", text: "No updates yet." })]));
}

function showToasts(events) {
  if (seenEventIds === null) {
    seenEventIds = new Set(events.map((event) => event.id));
    return;
  }
  const container = document.getElementById("toasts");
  for (const event of events) {
    if (seenEventIds.has(event.id)) continue;
    seenEventIds.add(event.id);
    if (event.read) continue;
    const toast = el("div", { className: "toast" });
    toast.append(
      el("a", { href: event.url, onclick: (click) => { click.preventDefault(); toast.remove(); openEvent(event); } }, eventContent(event)),
      el("button", { className: "icon-button", type: "button", "aria-label": "Close", text: "✕", onclick: () => toast.remove() }),
    );
    container.prepend(toast);
  }
}

function render(dashboard) {
  latestDashboard = dashboard;
  renderStatus(dashboard);
  const silenced = new Set(dashboard.silenced);
  const tree = dashboard.groups;
  renderNextUp(dashboard.views, dashboard.snoozed_until, silenced, Boolean(dashboard.checked_at), focusPrIdsOf(tree), groupPathByPrOf(tree));
  renderSummary(dashboard.summary);
  renderGroups(dashboard, silenced);
  renderFeed(dashboard.events);
  showToasts(dashboard.events);
}

async function refreshView() {
  if (isUserBusyWithGroups()) return;
  try {
    render(await api("/api/dashboard"));
  } catch (error) {
    document.getElementById("status").textContent = "⚠️ PR Radar is not running";
  }
}

async function endFocus() {
  await api("/api/focus", "DELETE");
  await refreshView();
}

function wireDialogs() {
  for (const dialog of document.querySelectorAll("dialog")) {
    for (const closer of dialog.querySelectorAll("[data-close]")) closer.addEventListener("click", () => dialog.close());
  }
  const focusDialog = document.getElementById("focus-dialog");
  document.getElementById("focus-button").addEventListener("click", () => focusDialog.showModal());
  for (const button of focusDialog.querySelectorAll("[data-minutes]")) {
    button.addEventListener("click", async () => {
      await api(`/api/focus?minutes=${button.dataset.minutes}`, "POST");
      focusDialog.close();
      await refreshView();
    });
  }
  const reportDialog = document.getElementById("report-dialog");
  const reportText = document.getElementById("report-text");
  document.getElementById("report-button").addEventListener("click", async () => {
    reportText.textContent = "Loading…";
    reportDialog.showModal();
    try {
      reportText.textContent = await api("/api/report/weekly");
    } catch (error) {
      reportText.textContent = `Could not build the report: ${error.message}`;
    }
  });
  document.getElementById("copy-report").addEventListener("click", async (click) => {
    await navigator.clipboard.writeText(reportText.textContent);
    click.target.textContent = "Copied ✓";
    setTimeout(() => { click.target.textContent = "Copy"; }, 2000);
  });
}

function pointsEstimate(lightSeconds, fullMinutes, budget) {
  return Math.round((3600 / lightSeconds) * budget.light_cost + (60 / fullMinutes) * budget.full_cost);
}

function showEstimate() {
  const lightSeconds = Number(document.getElementById("light-seconds").value);
  const fullMinutes = Number(document.getElementById("full-minutes").value);
  const box = document.getElementById("settings-estimate");
  if (!lightSeconds || !fullMinutes || !latestDashboard) return;
  const limit = latestDashboard.rate_limit ? latestDashboard.rate_limit.limit : 5000;
  const estimate = pointsEstimate(lightSeconds, fullMinutes, latestDashboard.budget);
  const share = Math.round((estimate / limit) * 100);
  box.className = `estimate${share > 60 ? " danger" : share > 30 ? " warn" : ""}`;
  const advice = share > 60 ? " Too fast: GitHub may block your account for the rest of the hour." : "";
  box.textContent = `About ${estimate.toLocaleString()} of ${limit.toLocaleString()} GitHub points per hour (${share}%), plus a full check for each change.${advice}`;
}

function wireSettings() {
  const dialog = document.getElementById("settings-dialog");
  const lightInput = document.getElementById("light-seconds");
  const fullInput = document.getElementById("full-minutes");
  const reminderInputs = document.querySelectorAll("[data-reminder]");
  document.getElementById("settings-button").addEventListener("click", () => {
    lightInput.value = latestDashboard.sync.light_check_seconds;
    fullInput.value = latestDashboard.sync.full_check_minutes;
    reminderInputs.forEach((input) => (input.value = latestDashboard.reminders[input.dataset.reminder]));
    const rate = latestDashboard.rate_limit;
    document.getElementById("settings-points").textContent = rate
      ? `GitHub points left now: ${rate.remaining.toLocaleString()} of ${rate.limit.toLocaleString()}. More come at ${clockTime(rate.reset_at)}.`
      : "";
    showEstimate();
    dialog.showModal();
  });
  lightInput.addEventListener("input", showEstimate);
  fullInput.addEventListener("input", showEstimate);
  document.getElementById("settings-form").addEventListener("submit", async (submit) => {
    submit.preventDefault();
    await api(`/api/settings/sync?light_check_seconds=${lightInput.value}&full_check_minutes=${fullInput.value}`, "POST");
    const reminders = Object.fromEntries([...reminderInputs].map((input) => [input.dataset.reminder, Number(input.value)]));
    await api("/api/settings/reminders", "POST", reminders);
    dialog.close();
    await refreshView();
  });
}

function wireButtons() {
  const feed = document.getElementById("feed");
  document.getElementById("feed-button").addEventListener("click", () => feed.toggleAttribute("hidden"));
  document.getElementById("feed-close").addEventListener("click", () => feed.setAttribute("hidden", ""));
  document.getElementById("read-all-button").addEventListener("click", async () => {
    await api("/api/events/read", "POST");
    await refreshView();
  });
  document.getElementById("refresh-button").addEventListener("click", async (click) => {
    click.target.disabled = true;
    try {
      render(await api("/api/refresh", "POST"));
    } finally {
      click.target.disabled = false;
    }
  });
  document.getElementById("test-alert-button").addEventListener("click", () => api("/api/test-alert", "POST"));
}

wireDialogs();
wireButtons();
wireSettings();
wireGroups();
refreshView();
setInterval(refreshView, REFRESH_MS);
