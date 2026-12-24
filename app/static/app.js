// Lotodo front end.
// All user text is inserted with textContent (never innerHTML), so input
// such as <script> is shown as plain text.
//
// The tabs (Home, Today, Upcoming, Overdue, Important, Completed) are filters over
// the same list of tasks. "Today" is the user's own calendar day, so the tabs
// are worked out here and not on the server. Clicking a task opens the drawer
// to edit it; the ⋯ menu next to the star has edit and delete ("Delete?" to
// confirm), so deleting does not need the drawer.

"use strict";

const TITLE_MAX = 100;
const DESCRIPTION_MAX = 500;
const PRIORITIES = [
  { id: "Low", label: "Low" },
  { id: "Medium", label: "Medium" },
  { id: "High", label: "High" },
];
const CATEGORIES = [
  { id: "Work", label: "Work" },
  { id: "Personal", label: "Personal" },
  { id: "Study", label: "Study" },
  { id: "Health", label: "Health" },
];
const VIEWS = ["home", "today", "upcoming", "overdue", "important", "completed"];

const $ = (sel, root = document) => root.querySelector(sel);
const $$ = (sel, root = document) => [...root.querySelectorAll(sel)];

const state = {
  user: null,
  tasks: [],
  view: "home",
  search: "",
  filter: { priority: new Set(), category: new Set() },
  // Tasks ticked/unticked in the current view stay visible (struck through or
  // restored) until the user switches tab, so they can see what happened.
  sticky: new Set(),
  editingId: null,
};

// ---------------------------------------------------------------- helpers
function el(tag, props = {}, ...children) {
  const node = document.createElement(tag);
  for (const [key, value] of Object.entries(props)) {
    if (value == null || value === false) continue;
    if (key === "class") node.className = value;
    else if (key === "text") node.textContent = value;
    else if (key.startsWith("on")) node.addEventListener(key.slice(2), value);
    else node.setAttribute(key, value === true ? "" : value);
  }
  for (const child of children.flat()) if (child != null && child !== false && child !== "") node.append(child);
  return node;
}

function icon(name, cls = "") {
  const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
  svg.setAttribute("aria-hidden", "true");
  if (cls) svg.setAttribute("class", cls);
  const use = document.createElementNS("http://www.w3.org/2000/svg", "use");
  use.setAttribute("href", `#i-${name}`);
  svg.append(use);
  return svg;
}

const pad = (n) => String(n).padStart(2, "0");
function isoDate(d) {
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`;
}
function todayISO() { return isoDate(new Date()); }
function addDays(iso, days) {
  const [y, m, d] = iso.split("-").map(Number);
  return isoDate(new Date(y, m - 1, d + days));
}
function parseISO(iso) {
  const [y, m, d] = iso.split("-").map(Number);
  return new Date(y, m - 1, d);
}
function formatDay(iso, opts = { weekday: "short", month: "short", day: "numeric" }) {
  return parseISO(iso).toLocaleDateString("en-US", opts);
}
function formatCreated(iso) {
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return "";
  const time = d.toLocaleTimeString("en-US", { hour: "numeric", minute: "2-digit" });
  return `Added ${d.toLocaleDateString("en-US", { month: "short", day: "numeric", year: "numeric" })} · ${time}`;
}
function friendlyDay(iso) {
  const today = todayISO();
  if (iso === today) return "Today";
  if (iso === addDays(today, 1)) return "Tomorrow";
  if (iso === addDays(today, -1)) return "Yesterday";
  return formatDay(iso);
}

async function api(method, path, body) {
  const options = { method, headers: {}, credentials: "same-origin" };
  if (body !== undefined) {
    options.headers["Content-Type"] = "application/json";
    options.body = JSON.stringify(body);
  }
  let res;
  try {
    res = await fetch(path, options);
  } catch {
    // Phase 2, BUG-04: server unreachable. Return an error like any other so
    // callers re-enable their buttons, undo optimistic changes and tell the user.
    return { ok: false, status: 0, data: { error: "Can't reach the server. Is it running?" } };
  }
  let data = null;
  if (res.status !== 204) {
    try { data = await res.json(); } catch { data = null; }
  }
  if (res.status === 401 && path !== "/api/auth/login" && state.user) {
    showAuth("login");
  }
  return { ok: res.ok, status: res.status, data: data || {} };
}

let toastTimer;
function toast(message) {
  const node = $("#toast");
  node.textContent = message;
  node.hidden = false;
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => { node.hidden = true; }, 2600);
}

// ---------------------------------------------------------------- task logic
const isDone = (t) => t.status === "done";
function bucket(task) {
  if (!task.due_date) return "nodate";
  const today = todayISO();
  if (task.due_date < today) return "overdue";
  if (task.due_date === today) return "today";
  return "upcoming";
}

// The tab where a task can be found.
function tabOf(task) {
  if (isDone(task)) return "Completed";
  return { today: "Today", upcoming: "Upcoming", overdue: "Overdue", nodate: "Home" }[bucket(task)];
}

function byDue(a, b) {
  const ad = a.due_date || "9999-99-99", bd = b.due_date || "9999-99-99";
  if (ad !== bd) return ad < bd ? -1 : 1;
  const at = a.due_time || "99:99", bt = b.due_time || "99:99";
  if (at !== bt) return at < bt ? -1 : 1;
  return a.id - b.id;
}

function counts() {
  const c = { today: 0, upcoming: 0, overdue: 0, important: 0, completed: 0 };
  for (const t of state.tasks) {
    if (isDone(t)) { c.completed++; continue; }
    const b = bucket(t);
    if (b in c) c[b]++;
    if (t.important) c.important++;
  }
  return c;
}

function inView(task, view) {
  switch (view) {
    case "home": return true;
    case "today": return !isDone(task) && bucket(task) === "today";
    case "upcoming": return !isDone(task) && bucket(task) === "upcoming";
    case "overdue": return !isDone(task) && bucket(task) === "overdue";
    case "important": return !isDone(task) && task.important;
    case "completed": return isDone(task);
  }
  return false;
}

function passesFilters(task) {
  // Home has the search box, every other tab has the filter button.
  if (state.view === "home") {
    const hay = `${task.title} ${task.description || ""}`.toLowerCase();
    return hay.includes(state.search.toLowerCase());
  }
  const { priority, category } = state.filter;
  if (priority.size && !priority.has(task.priority)) return false;
  if (category.size && !category.has(task.category)) return false;
  return true;
}

function visibleTasks() {
  const list = state.tasks.filter(
    (t) => (inView(t, state.view) || state.sticky.has(t.id)) && passesFilters(t)
  );
  if (state.view === "completed") {
    list.sort((a, b) => (b.completed_at || "").localeCompare(a.completed_at || "") || b.id - a.id);
  } else {
    list.sort(byDue);
  }
  return list;
}

// ---------------------------------------------------------------- rendering
const VIEW_TEXT = {
  home: { title: () => `Hello, ${firstName()}`, sub: "Here's everything on your list." },
  today: { title: () => "Today", sub: () => formatDay(todayISO(), { weekday: "long", month: "long", day: "numeric" }) },
  upcoming: { title: () => "Upcoming", sub: null },
  overdue: { title: () => "Overdue", sub: null },
  important: { title: () => "Important", sub: null },
  completed: { title: () => "Completed", sub: null },
};
const EMPTY_TEXT = {
  home: "No tasks yet. Tap + to add your first one.",
  today: "Nothing due today. Enjoy the calm.",
  upcoming: "No upcoming tasks.",
  overdue: "Nothing overdue. Nice!",
  important: "Star a task to see it here.",
  completed: "No completed tasks yet.",
};

function firstName() {
  return (state.user?.name || "").split(" ")[0] || "there";
}

function renderTask(task) {
  const done = isDone(task);
  const late = !done && bucket(task) === "overdue";
  const showDate = ["important", "completed"].includes(state.view);

  const meta = el("span", { class: "task-meta" },
    el("span", { class: `pill ${task.priority.toLowerCase()}`, text: label(PRIORITIES, task.priority) }),
    task.category && el("span", { class: "cat-label", text: label(CATEGORIES, task.category) }),
    showDate && state.view !== "completed" && task.due_date && el("span", { text: friendlyDay(task.due_date) }),
    state.view === "completed" && task.completed_at &&
      el("span", { text: `Done ${formatDay(isoDate(new Date(task.completed_at)))}` }),
  );

  const check = el("button", {
    type: "button", class: "check", role: "checkbox",
    "aria-checked": String(done), "aria-label": done ? `Mark "${task.title}" as not done` : `Mark "${task.title}" as done`,
    onclick: () => toggleDone(task.id),
  }, icon("check"));

  const star = el("button", {
    type: "button", class: "star", "aria-pressed": String(task.important),
    "aria-label": task.important ? "Remove from important" : "Mark as important",
    onclick: () => toggleImportant(task.id),
  }, icon("star"));

  const body = el("button", { type: "button", class: "task-body", onclick: () => openDrawer(task) },
    el("span", { class: "task-title", text: task.title }),
    task.description && el("span", { class: "task-desc", text: task.description }),
    meta,
  );

  const edit = el("button", {
    type: "button", class: "icon-btn task-edit",
    "aria-label": `Edit "${task.title}"`, title: "Edit",
    onclick: () => { closeTaskMenus(); more.focus(); openDrawer(task); },
  }, icon("pencil"));

  const del = el("button", {
    type: "button", class: "btn-danger task-del",
    "aria-label": `Delete "${task.title}"`, title: "Delete",
    onclick: (e) => deleteFromMenu(task.id, e.currentTarget),
    onblur: (e) => resetMenuDelete(e.currentTarget),
  }, icon("trash"), el("span"));

  const more = el("button", {
    type: "button", class: "icon-btn task-more",
    "aria-label": `More actions for "${task.title}"`, "aria-haspopup": "true", "aria-expanded": "false",
    title: "More",
    onclick: (e) => toggleTaskMenu(e.currentTarget.closest(".task")),
  }, icon("dots"));

  return el("li", { class: `task${done ? " done" : ""}`, "data-id": task.id },
    check,
    el("span", { class: `dot ${(task.category || "").toLowerCase()}` }),
    body,
    el("span", { class: `task-time${late ? " late" : ""}`, text: task.due_time || "" }),
    star,
    el("div", { class: "task-actions" },
      el("div", { class: "task-menu", hidden: true }, edit, del),
      more,
    ),
  );
}

// ---------------------------------------------------------------- task menu (⋯)
function closeTaskMenus() {
  for (const li of $$(".task.menu-open")) {
    li.classList.remove("menu-open");
    $(".task-menu", li).hidden = true;
    $(".task-more", li).setAttribute("aria-expanded", "false");
    resetMenuDelete($(".task-del", li));
  }
}

function toggleTaskMenu(li) {
  if (li.classList.contains("menu-open")) return closeTaskMenus();
  closeTaskMenus();
  li.classList.add("menu-open");
  $(".task-menu", li).hidden = false;
  $(".task-more", li).setAttribute("aria-expanded", "true");
  $(".task-edit", li).focus();
}

const deleteTimers = new WeakMap();

function resetMenuDelete(btn) {
  btn.classList.remove("confirm");
  $("span", btn).textContent = "";
  clearTimeout(deleteTimers.get(btn));
}

async function deleteFromMenu(id, btn) {
  // First click asks for confirmation, second click deletes.
  if (!btn.classList.contains("confirm")) {
    btn.classList.add("confirm");
    $("span", btn).textContent = "Delete?";
    deleteTimers.set(btn, setTimeout(() => resetMenuDelete(btn), 4000));
    return;
  }
  clearTimeout(deleteTimers.get(btn));
  btn.disabled = true;
  const res = await api("DELETE", `/api/tasks/${id}`);
  if (res.ok || res.status === 404) {
    removeTaskLocally(id);
    toast("Task deleted");
  } else {
    btn.disabled = false;
    resetMenuDelete(btn);
    if (res.status !== 401) toast("Couldn't delete the task.");
  }
}

function label(list, id) {
  return list.find((x) => x.id === id)?.label || id;
}

function groupsFor(tasks) {
  if (["home", "upcoming", "overdue"].includes(state.view)) {
    const groups = new Map();
    for (const t of tasks) {
      const key = t.due_date || "none";
      if (!groups.has(key)) groups.set(key, []);
      groups.get(key).push(t);
    }
    return [...groups].map(([key, items]) => {
      if (key === "none") return { title: "No date", items };
      const overdue = key < todayISO() && items.some((t) => !isDone(t));
      const friendly = friendlyDay(key);
      const parts = [];
      if (["Today", "Tomorrow", "Yesterday"].includes(friendly)) parts.push(formatDay(key));
      if (overdue) parts.push("Overdue");
      return { title: friendly, sub: parts.join(" · ") || null, items, overdue, key };
    });
  }
  return [{ title: null, items: tasks }];
}

function render() {
  const view = state.view;
  const c = counts();

  // nav
  for (const a of $$(".nav-item")) {
    const active = a.dataset.view === view;
    a.classList.toggle("active", active);
    if (active) a.setAttribute("aria-current", "page"); else a.removeAttribute("aria-current");
  }
  for (const b of $$(".nav-count")) {
    const n = c[b.dataset.count];
    b.textContent = n ? String(n) : "";
  }

  // header
  const text = VIEW_TEXT[view];
  $("#view-title").textContent = text.title();
  const tasks = visibleTasks();
  let sub = typeof text.sub === "function" ? text.sub() : text.sub;
  if (!sub) {
    const n = state.tasks.filter((t) => inView(t, view)).length;
    sub = `${n} ${n === 1 ? "task" : "tasks"}`;
  }
  $("#view-sub").textContent = sub;
  document.title = `${text.title()} · Lotodo`;

  $("#search-box").hidden = view !== "home";
  $("#filter-wrap").hidden = view === "home";
  $("#filter-dot").hidden = !(state.filter.priority.size || state.filter.category.size);

  // home only
  $("#stats").hidden = view !== "home";
  $("#list-head").hidden = view !== "home";
  $("#stat-today").textContent = c.today;
  $("#stat-upcoming").textContent = c.upcoming;
  $("#stat-overdue").textContent = c.overdue;
  if (view === "home") {
    $("#list-count").textContent = `${tasks.length} ${tasks.length === 1 ? "task" : "tasks"}`;
  }

  // list
  const container = $("#task-groups");
  container.replaceChildren(
    ...groupsFor(tasks).map((g) => el("section", { class: "group", "data-key": g.key || null },
      g.title && el("h3", { class: `group-title${g.overdue ? " overdue" : ""}`, text: g.title },
        g.sub && el("small", { text: `· ${g.sub}` })),
      el("ul", { class: "task-list" }, g.items.map(renderTask)),
    ))
  );

  const empty = $("#empty-state");
  empty.hidden = tasks.length > 0;
  const filtered = view === "home" ? state.search : state.filter.priority.size || state.filter.category.size;
  empty.textContent = filtered && state.tasks.some((t) => inView(t, view)) ? "No tasks match." : EMPTY_TEXT[view];
}

// ---------------------------------------------------------------- task actions
function findTask(id) {
  return state.tasks.find((t) => t.id === id);
}

function removeTaskLocally(id) {
  state.tasks = state.tasks.filter((t) => t.id !== id);
  state.sticky.delete(id);
  render();
}

const pending = new Set();   // tasks with a change on its way to the server

// Show a change straight away; undo it if the server says no.
async function quickChange(id, changes, focusSelector) {
  const task = findTask(id);
  if (!task || pending.has(id)) return;
  const previous = { ...task };
  Object.assign(task, changes);
  state.sticky.add(id);
  const refresh = () => {
    // The row is redrawn; keep the keyboard focus only if it was in this row.
    const focused = document.activeElement?.closest?.(`.task[data-id="${id}"]`);
    render();
    if (focused) $(`.task[data-id="${id}"] ${focusSelector}`)?.focus({ preventScroll: true });
  };
  refresh();
  pending.add(id);
  const res = await api("PATCH", `/api/tasks/${id}`, changes);
  pending.delete(id);

  if (res.status === 404) {
    removeTaskLocally(id);
    toast("This task no longer exists.");
    return;
  }
  Object.assign(task, res.ok ? res.data : previous);
  if (!res.ok && res.status !== 401) toast("Couldn't update the task.");
  if (state.user && $("#drawer").hidden) refresh();
}

async function toggleDone(id) {
  const task = findTask(id);
  if (!task) return;
  const change = quickChange(id, { status: isDone(task) ? "todo" : "done" }, ".check");
  $(`.task[data-id="${id}"] .check`)?.classList.add("pop");
  await change;
}

function toggleImportant(id) {
  const task = findTask(id);
  return task && quickChange(id, { important: !task.important }, ".star");
}

async function loadTasks() {
  const res = await api("GET", "/api/tasks");
  if (res.ok) state.tasks = res.data.tasks;
  else if (res.status !== 401) toast("Couldn't load your tasks.");
  render();
}

// ---------------------------------------------------------------- chips
function buildChips(container, options, { name, multi = false, onChange }) {
  container.replaceChildren(...options.map((opt) => el("button", {
    type: "button",
    class: `chip ${opt.id.toLowerCase()}`,
    "data-value": opt.id,
    role: multi ? null : "radio",
    "aria-checked": multi ? null : "false",
    "aria-pressed": multi ? "false" : null,
    onclick: () => onChange(opt.id),
  }, icon("check"), opt.label)));
  container.dataset.name = name;
}

function setChips(container, selected) {
  const attr = container.getAttribute("role") === "radiogroup" ? "aria-checked" : "aria-pressed";
  for (const chip of $$(".chip", container)) {
    const on = selected instanceof Set ? selected.has(chip.dataset.value) : chip.dataset.value === selected;
    chip.setAttribute(attr, String(on));
    if (attr === "aria-checked") chip.tabIndex = on || (!selected && chip === container.firstElementChild) ? 0 : -1;
  }
}

// ---------------------------------------------------------------- drawer
const form = {
  priority: "Medium",
  category: null,
  important: false,
};
let lastFocus = null;

function openDrawer(task = null) {
  lastFocus = document.activeElement;
  state.editingId = task ? task.id : null;
  $("#drawer-title").textContent = task ? "Edit Task" : "Add Task";
  $("#save-btn").textContent = task ? "Save" : "Add task";
  $("#delete-btn").hidden = !task;
  resetDelete();

  $("#f-title").value = task?.title || "";
  $("#f-description").value = task?.description || "";
  const defaultDate = state.view === "upcoming" ? addDays(todayISO(), 1) : todayISO();
  $("#f-date").value = task ? task.due_date || "" : defaultDate;
  $("#f-time").value = task?.due_time || "";
  form.priority = task?.priority || "Medium";
  form.category = task ? task.category : null;
  form.important = task ? task.important : state.view === "important";
  $("#f-created").hidden = !task;
  $("#f-created").textContent = task ? formatCreated(task.created_at) : "";
  syncForm();
  showFormErrors({});

  $("#drawer-backdrop").hidden = false;
  $("#drawer").hidden = false;
  $("#f-title").focus();
}

function closeDrawer(restoreFocus = true) {
  $("#drawer").hidden = true;
  $("#drawer-backdrop").hidden = true;
  state.editingId = null;
  if (restoreFocus && lastFocus && document.contains(lastFocus)) lastFocus.focus();
}

function syncForm() {
  setChips($("#f-priority"), form.priority);
  setChips($("#f-category"), form.category);
  const star = $("#f-important");
  star.setAttribute("aria-pressed", String(form.important));
  star.setAttribute("aria-label", form.important ? "Marked as important" : "Mark as important");
}

function validateTask(values) {
  const errors = {};
  const title = values.title.trim();
  // Phase 2, BUG-01: a title of only zero-width/format characters counts as empty.
  if (!title || /^[\s\p{Cf}]*$/u.test(title)) errors.title = "Task title can't be empty.";
  else if (title.length > TITLE_MAX) errors.title = `Task title must be ${TITLE_MAX} characters or fewer.`;
  if (values.description.trim().length > DESCRIPTION_MAX) {
    errors.description = `Description must be ${DESCRIPTION_MAX} characters or fewer.`;
  }
  if (values.due_time && !values.due_date) errors.due_time = "Pick a date before setting a time.";
  return errors;
}

function showFormErrors(errors) {
  $("#err-title").textContent = errors.title || "";
  $("#err-description").textContent = errors.description || "";
  $("#err-due").textContent = errors.due_date || errors.due_time || errors.priority || errors.category || "";
  $("#f-title").classList.toggle("invalid", Boolean(errors.title));
  $("#f-title").setAttribute("aria-invalid", String(Boolean(errors.title)));
  $("#f-description").classList.toggle("invalid", Boolean(errors.description));
  $("#f-description").setAttribute("aria-invalid", String(Boolean(errors.description)));
  $("#f-date").classList.toggle("invalid", Boolean(errors.due_date || errors.due_time));
  $("#f-date").setAttribute("aria-invalid", String(Boolean(errors.due_date || errors.due_time)));
}

async function saveTask(event) {
  event.preventDefault();
  // A half-filled date or time reads as "", which would silently drop it.
  for (const input of [$("#f-date"), $("#f-time")]) {
    if (input.validity.badInput) {
      showFormErrors({ due_date: "Finish the date and time, or clear them." });
      input.focus();
      return;
    }
  }
  const values = {
    title: $("#f-title").value,
    description: $("#f-description").value,
    due_date: $("#f-date").value || null,
    due_time: $("#f-time").value || null,
    priority: form.priority,
    category: form.category,
    important: form.important,
  };
  const errors = validateTask(values);
  showFormErrors(errors);
  if (Object.keys(errors).length) {
    (errors.title ? $("#f-title") : errors.description ? $("#f-description") : $("#f-date")).focus();
    return;
  }

  const button = $("#save-btn");
  button.disabled = true;
  const editing = state.editingId;
  const res = editing
    ? await api("PATCH", `/api/tasks/${editing}`, values)
    : await api("POST", "/api/tasks", values);
  button.disabled = false;

  if (res.ok) {
    if (editing) {
      const i = state.tasks.findIndex((t) => t.id === editing);
      if (i !== -1) state.tasks[i] = res.data;
    } else {
      state.tasks.push(res.data);
    }
    closeDrawer();
    render();
    const row = $(`.task[data-id="${res.data.id}"]`);
    row?.scrollIntoView({ behavior: "smooth", block: "nearest" });
    (row ? $(".task-body", row) : $("#fab")).focus({ preventScroll: true });
    const done = editing ? "Task updated" : "Task added";
    toast(row ? done : `${done} · see ${tabOf(res.data)}`);
  } else if (editing && res.status === 404) {
    closeDrawer();
    removeTaskLocally(editing);
    toast("This task no longer exists.");
  } else if (res.data.fields) {
    showFormErrors(res.data.fields);   // keep what the user typed so they can fix it
  } else if (res.status !== 401) {
    toast(res.data.error || "Something went wrong.");
  }
}

function resetDelete() {
  const btn = $("#delete-btn");
  btn.classList.remove("confirm");
  $("span", btn).textContent = "Delete";
}

async function deleteTask() {
  const btn = $("#delete-btn");
  if (!btn.classList.contains("confirm")) {
    btn.classList.add("confirm");
    $("span", btn).textContent = "Click again to delete";
    return;
  }
  const id = state.editingId;
  btn.disabled = true;
  const res = await api("DELETE", `/api/tasks/${id}`);
  btn.disabled = false;
  if (res.ok || res.status === 404) {
    closeDrawer();
    removeTaskLocally(id);
    toast("Task deleted");
  } else {
    resetDelete();
    if (res.status !== 401) toast("Couldn't delete the task.");
  }
}

// ---------------------------------------------------------------- auth
function showAuth(mode = "login") {
  state.user = null;
  state.tasks = [];
  state.sticky.clear();
  state.search = "";
  $("#search-input").value = "";
  clearFilters();
  $("#app-screen").hidden = true;
  closeDrawer(false);
  $("#auth-screen").hidden = false;
  $("#login-form").hidden = mode !== "login";
  $("#signup-form").hidden = mode !== "signup";
  document.title = mode === "login" ? "Log in · Lotodo" : "Sign up · Lotodo";
  const formEl = mode === "login" ? $("#login-form") : $("#signup-form");
  clearAuthErrors(formEl);
  $("input", formEl).focus();
}

function showApp(user) {
  state.user = user;
  $("#auth-screen").hidden = true;
  $("#app-screen").hidden = false;
  $("#user-name").textContent = user.name;
  $("#user-email").textContent = user.email;
  $("#user-avatar").textContent = user.name.split(" ").filter(Boolean).slice(0, 2).map((p) => p[0]).join("").toUpperCase();
  for (const f of ["#login-form", "#signup-form"]) $(f).reset();
  closeDrawer(false);
  applyRoute();
  loadTasks();
}

function clearAuthErrors(formEl) {
  $(".auth-error", formEl).textContent = "";
  for (const p of $$(".field-error", formEl)) p.textContent = "";
  for (const w of $$(".input-wrap", formEl)) w.classList.remove("invalid");
}

function showAuthErrors(formEl, fields = {}, message = "") {
  clearAuthErrors(formEl);
  $(".auth-error", formEl).textContent = message;
  for (const [name, text] of Object.entries(fields)) {
    const p = $(`.field-error[data-for="${name}"]`, formEl);
    if (p) p.textContent = text;
    $(`input[name="${name}"]`, formEl)?.closest(".input-wrap").classList.add("invalid");
  }
  const firstBad = Object.keys(fields)[0];
  if (firstBad) $(`input[name="${firstBad}"]`, formEl)?.focus();
}

async function submitAuth(event, kind) {
  event.preventDefault();
  const formEl = event.currentTarget;
  const data = Object.fromEntries(new FormData(formEl));
  const errors = {};
  if (kind === "login") {
    if (!data.identifier.trim()) errors.identifier = "Please enter your email or username.";
    if (!data.password) errors.password = "Please enter your password.";
  } else {
    if (!data.name.trim()) errors.name = "Please enter your full name.";
    if (!/^[^@\s]+@[^@\s]+\.[^@\s]+$/.test(data.email.trim())) errors.email = "Please enter a valid email address.";
    if (data.password.length < 8) errors.password = "Password must be at least 8 characters.";
  }
  if (Object.keys(errors).length) return showAuthErrors(formEl, errors);

  const button = $("button[type=submit]", formEl);
  button.disabled = true;
  try {
    const res = await api("POST", `/api/auth/${kind}`, data);
    if (res.ok) showApp(res.data.user);
    else showAuthErrors(formEl, res.data.fields, res.data.fields ? "" : res.data.error || "Something went wrong.");
  } catch {
    showAuthErrors(formEl, {}, "Can't reach the server. Is it running?");
  } finally {
    button.disabled = false;
  }
}

async function logout() {
  await api("POST", "/api/auth/logout");
  $("#user-menu").hidden = true;
  $("#user-btn").setAttribute("aria-expanded", "false");
  history.replaceState(null, "", "#login");
  showAuth("login");
}

// ---------------------------------------------------------------- routing
function applyRoute() {
  const hash = location.hash.replace(/^#\/?/, "");
  if (!state.user) {
    if (hash === "signup" || hash === "login") showAuth(hash);
    return;
  }
  const view = VIEWS.includes(hash) ? hash : "home";
  if (view !== state.view) state.sticky.clear();
  state.view = view;
  closePopovers();
  render();
  $("#main").scrollTop = 0;
}

function clearFilters() {
  state.filter.priority.clear();
  state.filter.category.clear();
  for (const row of $$("[data-filter]")) setChips(row, new Set());
}

function closePopovers() {
  $("#filter-pop").hidden = true;
  $("#filter-btn").setAttribute("aria-expanded", "false");
  $("#user-menu").hidden = true;
  $("#user-btn").setAttribute("aria-expanded", "false");
}

function togglePopover(button, pop) {
  const open = pop.hidden;
  closePopovers();
  pop.hidden = !open;
  button.setAttribute("aria-expanded", String(open));
}

// ---------------------------------------------------------------- wiring
function wire() {
  $("#login-form").addEventListener("submit", (e) => submitAuth(e, "login"));
  $("#signup-form").addEventListener("submit", (e) => submitAuth(e, "signup"));
  for (const a of $$("[data-auth]")) {
    a.addEventListener("click", (e) => {
      e.preventDefault();
      history.replaceState(null, "", `#${a.dataset.auth}`);
      showAuth(a.dataset.auth);
    });
  }
  for (const btn of $$(".reveal")) {
    btn.addEventListener("click", () => {
      const input = btn.parentElement.querySelector("input");
      const show = input.type === "password";
      input.type = show ? "text" : "password";
      btn.setAttribute("aria-label", show ? "Hide password" : "Show password");
      $("use", btn).setAttribute("href", show ? "#i-eye-off" : "#i-eye");
    });
  }

  window.addEventListener("hashchange", applyRoute);
  // "Today" may have changed while the page was in the background overnight.
  document.addEventListener("visibilitychange", () => { if (!document.hidden && state.user) render(); });
  $("#fab").addEventListener("click", () => openDrawer());

  $("#search-input").addEventListener("input", (e) => { state.search = e.target.value.trim(); render(); });

  // drawer
  $("#task-form").addEventListener("submit", saveTask);
  $("#drawer-close").addEventListener("click", () => closeDrawer());
  $("#cancel-btn").addEventListener("click", () => closeDrawer());
  $("#drawer-backdrop").addEventListener("click", () => closeDrawer());
  $("#delete-btn").addEventListener("click", deleteTask);
  $("#f-important").addEventListener("click", () => { form.important = !form.important; syncForm(); });
  $("#f-title").addEventListener("input", () => {
    if ($("#err-title").textContent) showFormErrors(validateTask({
      title: $("#f-title").value, description: $("#f-description").value,
      due_date: $("#f-date").value, due_time: $("#f-time").value,
    }));
  });

  buildChips($("#f-priority"), PRIORITIES, {
    name: "priority", onChange: (v) => { form.priority = v; syncForm(); },
  });
  buildChips($("#f-category"), CATEGORIES, {
    name: "category", onChange: (v) => { form.category = form.category === v ? null : v; syncForm(); },
  });
  for (const group of [$("#f-priority"), $("#f-category")]) {
    group.addEventListener("keydown", (e) => {
      if (!["ArrowRight", "ArrowLeft", "ArrowDown", "ArrowUp"].includes(e.key)) return;
      const chips = $$(".chip", group);
      const i = chips.indexOf(document.activeElement);
      if (i < 0) return;
      e.preventDefault();
      const next = chips[(i + (e.key === "ArrowRight" || e.key === "ArrowDown" ? 1 : chips.length - 1)) % chips.length];
      next.focus();
      next.click();
    });
  }

  // filters
  for (const [key, options] of [["priority", PRIORITIES], ["category", CATEGORIES]]) {
    const row = $(`[data-filter="${key}"]`);
    buildChips(row, options, {
      name: key, multi: true,
      onChange: (v) => {
        const set = state.filter[key];
        set.has(v) ? set.delete(v) : set.add(v);
        setChips(row, set);
        render();
      },
    });
    setChips(row, state.filter[key]);
  }
  $("#filter-clear").addEventListener("click", () => { clearFilters(); render(); });

  $("#filter-btn").addEventListener("click", (e) => { e.stopPropagation(); togglePopover($("#filter-btn"), $("#filter-pop")); });
  $("#user-btn").addEventListener("click", (e) => { e.stopPropagation(); togglePopover($("#user-btn"), $("#user-menu")); });
  $("#logout-btn").addEventListener("click", logout);
  document.addEventListener("click", (e) => {
    if (!e.target.closest(".filter-pop, .user-menu")) closePopovers();
    if (!e.target.closest(".task-actions")) closeTaskMenus();
  });

  document.addEventListener("keydown", (e) => {
    if (e.key !== "Escape") return;
    const openMenu = $(".task.menu-open");
    if (!$("#drawer").hidden) closeDrawer();
    else if (openMenu) { closeTaskMenus(); $(".task-more", openMenu).focus(); }
    else closePopovers();
  });
  // keep keyboard focus inside the open drawer
  $("#drawer").addEventListener("keydown", (e) => {
    if (e.key !== "Tab") return;
    const focusables = $$("button:not([hidden]), input, textarea, [tabindex='0']", $("#drawer"))
      .filter((n) => !n.disabled && n.offsetParent !== null);
    const first = focusables[0], last = focusables[focusables.length - 1];
    if (e.shiftKey && document.activeElement === first) { e.preventDefault(); last.focus(); }
    else if (!e.shiftKey && document.activeElement === last) { e.preventDefault(); first.focus(); }
  });
}

async function start() {
  wire();
  try {
    const res = await api("GET", "/api/auth/me");
    if (res.ok) return showApp(res.data.user);
  } catch { /* server unreachable: show login */ }
  showAuth(location.hash === "#signup" ? "signup" : "login");
}

start();
