// Lotodo front end.
// All user text is inserted with textContent (never innerHTML), so input
// such as <script> is shown as plain text.
//
// After logging in the user sees one page: every task, in the order it was
// added. They can add a task (title, optional description, priority), tick the circle
// to mark it done (or tick again to undo), and open the ⋯ menu on a task to
// edit it (pencil) or delete it (trash, then "Delete?" to confirm).

"use strict";

const TITLE_MAX = 100;
const DESCRIPTION_MAX = 500;
const PRIORITIES = ["Low", "Medium", "High"];

const $ = (sel, root = document) => root.querySelector(sel);
const $$ = (sel, root = document) => [...root.querySelectorAll(sel)];

const state = {
  user: null,
  tasks: [],   // kept in the order they were added (oldest first)
  edit: null,  // {id, title, description, priority} while a task is being edited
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

function formatCreated(iso) {
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return "";
  const sameYear = d.getFullYear() === new Date().getFullYear();
  const day = d.toLocaleDateString("en-US", { month: "short", day: "numeric", year: sameYear ? undefined : "numeric" });
  const time = d.toLocaleTimeString("en-US", { hour: "numeric", minute: "2-digit" });
  return `Added ${day} · ${time}`;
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

// ---------------------------------------------------------------- rendering
function firstName() {
  return (state.user?.name || "").split(" ")[0] || "there";
}

function findTask(id) {
  return state.tasks.find((t) => t.id === id);
}

function renderTask(task) {
  if (state.edit && state.edit.id === task.id) return renderEditor(task);
  const done = task.status === "done";

  const check = el("button", {
    type: "button", class: "check", role: "checkbox",
    "aria-checked": String(done),
    "aria-label": done ? `Mark "${task.title}" as not done` : `Mark "${task.title}" as done`,
    title: done ? "Mark as not done" : "Mark as done",
    onclick: () => toggleStatus(task.id),
  }, icon("check"));

  const edit = el("button", {
    type: "button", class: "icon-btn task-edit",
    "aria-label": `Edit "${task.title}"`, title: "Edit",
    onclick: () => startEdit(task.id),
  }, icon("pencil"));

  const del = el("button", {
    type: "button", class: "btn-danger task-del",
    "aria-label": `Delete "${task.title}"`, title: "Delete",
    onclick: (e) => deleteTask(task.id, e.currentTarget),
    onblur: (e) => resetDelete(e.currentTarget),
  }, icon("trash"), el("span"));

  const more = el("button", {
    type: "button", class: "icon-btn task-more",
    "aria-label": `More actions for "${task.title}"`, "aria-haspopup": "true", "aria-expanded": "false",
    title: "More",
    onclick: (e) => { e.stopPropagation(); toggleTaskMenu(e.currentTarget.closest(".task")); },
  }, icon("dots"));

  return el("li", { class: done ? "task done" : "task", "data-id": task.id },
    check,
    el("div", { class: "task-body" },
      el("span", { class: "task-title", text: task.title }),
      task.description && el("span", { class: "task-desc", text: task.description }),
      el("span", { class: "task-meta" },
        el("span", {
          class: "priority", "data-priority": task.priority,
          title: `Priority: ${task.priority}`, text: task.priority,
        }),
        formatCreated(task.created_at),
      ),
    ),
    el("div", { class: "task-actions" },
      el("div", { class: "task-menu", hidden: true }, edit, del),
      more,
    ),
  );
}

function renderEditor(task) {
  const draft = state.edit;
  const title = el("input", {
    class: "edit-title", name: "title", type: "text", maxlength: TITLE_MAX, autocomplete: "off",
    placeholder: "What needs to be done?", "aria-label": "Task title", value: draft.title,
    oninput: (e) => {
      draft.title = e.currentTarget.value;
      if ($('[data-err="title"]', form).textContent) showEditErrors(form, validateTask(draft));
    },
  });
  const desc = el("textarea", {
    class: "edit-desc", name: "description", rows: 3, maxlength: DESCRIPTION_MAX,
    placeholder: "Add details...", "aria-label": "Description",
    oninput: (e) => { draft.description = e.currentTarget.value; },
  });
  desc.value = draft.description;

  const priority = el("fieldset", { class: "field priority-field" },
    el("legend", { text: "Priority" }),
    el("div", { class: "priority-picker" }, PRIORITIES.map((value) =>
      el("label", { class: "priority-opt", "data-priority": value },
        el("input", {
          type: "radio", name: "priority", value, checked: draft.priority === value,
          onchange: () => { draft.priority = value; },
        }),
        el("span", { text: value }),
      ))),
  );

  const form = el("form", {
    class: "task-edit-form", novalidate: true,
    onsubmit: (e) => { e.preventDefault(); saveEdit(task.id, form); },
    onkeydown: (e) => {
      if (e.key === "Escape") { e.stopPropagation(); cancelEdit(); }
    },
  },
    el("div", { class: "field" }, title, el("p", { class: "field-error", "data-err": "title" })),
    el("div", { class: "field" }, desc, el("p", { class: "field-error", "data-err": "description" })),
    priority,
    el("div", { class: "edit-actions" },
      el("button", { type: "button", class: "btn btn-outline btn-sm", text: "Cancel", onclick: () => cancelEdit() }),
      el("button", { type: "submit", class: "btn btn-moss btn-sm edit-save", text: "Save" }),
    ),
  );

  const done = task.status === "done";
  return el("li", { class: done ? "task done editing" : "task editing", "data-id": task.id },
    el("span", { class: "check check-static", "aria-hidden": "true" }, icon("check")),
    form,
  );
}

function updateCounts() {
  const n = state.tasks.length;
  const done = state.tasks.filter((t) => t.status === "done").length;
  $("#list-count").textContent = `${n} ${n === 1 ? "task" : "tasks"}` + (done ? ` · ${done} done` : "");
  $("#empty-state").hidden = n > 0;
}

function render() {
  // Keep the cursor in the edit form if the list is redrawn while editing.
  const active = document.activeElement;
  const refocus = active && active.closest?.(".task.editing") ? active.name : null;

  $("#view-title").textContent = `Hello, ${firstName()}`;
  $("#task-list").replaceChildren(...state.tasks.map(renderTask));
  updateCounts();
  document.title = "Lotodo";

  if (refocus) $(`.task.editing [name="${refocus}"]${refocus === "priority" ? ":checked" : ""}`)?.focus();
}

// Redraw a single task row (keeps the rest of the list, and any open editor, as is).
function rerenderTask(id, focusSelector) {
  const task = findTask(id);
  const old = $(`.task[data-id="${id}"]`);
  if (!task || !old) return render();
  const fresh = renderTask(task);
  old.replaceWith(fresh);
  updateCounts();
  if (focusSelector) $(focusSelector, fresh)?.focus();
}

function removeTaskLocally(id) {
  state.tasks = state.tasks.filter((t) => t.id !== id);
  if (state.edit?.id === id) state.edit = null;
  render();
}

async function loadTasks() {
  const res = await api("GET", "/api/tasks");
  if (res.ok) state.tasks = res.data.tasks;
  else if (res.status !== 401) toast("Couldn't load your tasks.");
  render();
}

// ---------------------------------------------------------------- task menu (⋯)
function closeTaskMenus(except = null) {
  for (const li of $$(".task.menu-open")) {
    if (li === except) continue;
    li.classList.remove("menu-open");
    $(".task-menu", li).hidden = true;
    $(".task-more", li).setAttribute("aria-expanded", "false");
    resetDelete($(".task-del", li));
  }
}

function toggleTaskMenu(li) {
  const open = !li.classList.contains("menu-open");
  closeTaskMenus(li);
  li.classList.toggle("menu-open", open);
  $(".task-menu", li).hidden = !open;
  $(".task-more", li).setAttribute("aria-expanded", String(open));
  if (open) $(".task-edit", li).focus();
  else resetDelete($(".task-del", li));
}

// ---------------------------------------------------------------- done / not done
const pendingStatus = new Set();

async function toggleStatus(id) {
  const task = findTask(id);
  if (!task || pendingStatus.has(id)) return;
  const previous = task.status;
  const next = previous === "done" ? "todo" : "done";

  // Show the change straight away; undo it if the server says no.
  task.status = next;
  rerenderTask(id, ".check");
  pendingStatus.add(id);
  const res = await api("PATCH", `/api/tasks/${id}`, { status: next });
  pendingStatus.delete(id);

  if (res.ok) {
    const current = findTask(id);
    if (current) current.status = res.data.status;
  } else if (res.status === 404) {
    removeTaskLocally(id);
    toast("This task no longer exists.");
  } else {
    const current = findTask(id);
    if (current) { current.status = previous; rerenderTask(id, ".check"); }
    if (res.status !== 401) toast("Couldn't update the task.");
  }
}

// ---------------------------------------------------------------- edit
function startEdit(id) {
  const task = findTask(id);
  if (!task) return;
  const previous = state.edit?.id;
  state.edit = { id, title: task.title, description: task.description || "", priority: task.priority };
  if (previous != null && previous !== id) rerenderTask(previous);
  rerenderTask(id);
  const input = $(`.task[data-id="${id}"] .edit-title`);
  if (input) { input.focus(); input.select(); }
}

function cancelEdit() {
  const id = state.edit?.id;
  if (id == null) return;
  state.edit = null;
  rerenderTask(id, ".task-more");
}

function showEditErrors(form, errors) {
  for (const field of ["title", "description"]) {
    $(`[data-err="${field}"]`, form).textContent = errors[field] || "";
    const input = $(`[name="${field}"]`, form);
    input.classList.toggle("invalid", Boolean(errors[field]));
    input.setAttribute("aria-invalid", String(Boolean(errors[field])));
  }
}

async function saveEdit(id, form) {
  const task = findTask(id);
  if (!task || !state.edit) return;
  const values = { title: state.edit.title, description: state.edit.description, priority: state.edit.priority };
  const errors = validateTask(values);
  showEditErrors(form, errors);
  if (Object.keys(errors).length) {
    $(errors.title ? '[name="title"]' : '[name="description"]', form).focus();
    return;
  }

  // Nothing changed: just close the editor.
  if (values.title.trim() === task.title && (values.description.trim() || null) === task.description
      && values.priority === task.priority) {
    return cancelEdit();
  }

  const button = $(".edit-save", form);
  button.disabled = true;
  const res = await api("PATCH", `/api/tasks/${id}`, values);
  button.disabled = false;

  if (res.ok) {
    const index = state.tasks.findIndex((t) => t.id === id);
    if (index !== -1) state.tasks[index] = res.data;
    state.edit = null;
    rerenderTask(id, ".task-more");
    toast("Task updated");
  } else if (res.status === 404) {
    removeTaskLocally(id);
    toast("This task no longer exists.");
  } else if (res.data.fields) {
    showEditErrors(form, res.data.fields);   // keep what the user typed so they can fix it
  } else if (res.status !== 401) {
    toast(res.data.error || "Couldn't save the changes.");
  }
}

// ---------------------------------------------------------------- delete
const deleteTimers = new WeakMap();

function resetDelete(btn) {
  if (!btn) return;
  btn.classList.remove("confirm");
  $("span", btn).textContent = "";
  clearTimeout(deleteTimers.get(btn));
}

async function deleteTask(id, btn) {
  // First click asks for confirmation, second click deletes.
  if (!btn.classList.contains("confirm")) {
    btn.classList.add("confirm");
    $("span", btn).textContent = "Delete?";
    deleteTimers.set(btn, setTimeout(() => resetDelete(btn), 4000));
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
    resetDelete(btn);
    if (res.status !== 401) toast("Couldn't delete the task.");
  }
}

// ---------------------------------------------------------------- add-task drawer
let lastFocus = null;

function openDrawer() {
  lastFocus = document.activeElement;
  $("#task-form").reset();
  showFormErrors({});
  $("#drawer-backdrop").hidden = false;
  $("#drawer").hidden = false;
  $("#f-title").focus();
}

function closeDrawer(restoreFocus = true) {
  $("#drawer").hidden = true;
  $("#drawer-backdrop").hidden = true;
  if (restoreFocus && lastFocus && document.contains(lastFocus)) lastFocus.focus();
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
  return errors;
}

function showFormErrors(errors) {
  for (const field of ["title", "description"]) {
    $(`#err-${field}`).textContent = errors[field] || "";
    const input = $(`#f-${field}`);
    input.classList.toggle("invalid", Boolean(errors[field]));
    input.setAttribute("aria-invalid", String(Boolean(errors[field])));
  }
}

async function saveTask(event) {
  event.preventDefault();
  const values = {
    title: $("#f-title").value,
    description: $("#f-description").value,
    priority: $('#f-priority input:checked').value,
  };
  const errors = validateTask(values);
  showFormErrors(errors);
  if (Object.keys(errors).length) {
    (errors.title ? $("#f-title") : $("#f-description")).focus();
    return;
  }

  const button = $("#save-btn");
  button.disabled = true;
  const res = await api("POST", "/api/tasks", values);
  button.disabled = false;

  if (res.ok) {
    state.tasks.push(res.data);   // newest goes to the bottom of the list
    closeDrawer();
    render();
    $(`.task[data-id="${res.data.id}"]`)?.scrollIntoView({ behavior: "smooth", block: "nearest" });
    toast("Task added");
  } else if (res.data.fields) {
    showFormErrors(res.data.fields);   // keep what the user typed so they can fix it
  } else if (res.status !== 401) {
    toast(res.data.error || "Something went wrong.");
  }
}

// ---------------------------------------------------------------- auth
function showAuth(mode = "login") {
  state.user = null;
  state.tasks = [];
  state.edit = null;
  $("#app-screen").hidden = true;
  closeDrawer(false);
  closeUserMenu();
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
  render();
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
  closeUserMenu();
  history.replaceState(null, "", "#login");
  showAuth("login");
}

// ---------------------------------------------------------------- user menu
function closeUserMenu() {
  $("#user-menu").hidden = true;
  $("#user-btn").setAttribute("aria-expanded", "false");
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

  $("#fab").addEventListener("click", () => openDrawer());

  // drawer
  $("#task-form").addEventListener("submit", saveTask);
  $("#drawer-close").addEventListener("click", () => closeDrawer());
  $("#cancel-btn").addEventListener("click", () => closeDrawer());
  $("#drawer-backdrop").addEventListener("click", () => closeDrawer());
  $("#f-title").addEventListener("input", () => {
    if ($("#err-title").textContent) {
      showFormErrors(validateTask({ title: $("#f-title").value, description: $("#f-description").value }));
    }
  });

  // user menu
  $("#user-btn").addEventListener("click", (e) => {
    e.stopPropagation();
    const open = $("#user-menu").hidden;
    $("#user-menu").hidden = !open;
    $("#user-btn").setAttribute("aria-expanded", String(open));
  });
  $("#logout-btn").addEventListener("click", logout);
  document.addEventListener("click", (e) => {
    if (!e.target.closest(".user-menu")) closeUserMenu();
    if (!e.target.closest(".task-actions")) closeTaskMenus();
  });

  document.addEventListener("keydown", (e) => {
    if (e.key !== "Escape") return;
    const openMenu = $(".task.menu-open");
    if (!$("#drawer").hidden) closeDrawer();
    else if (openMenu) { closeTaskMenus(); $(".task-more", openMenu).focus(); }
    else if (state.edit) cancelEdit();
    else closeUserMenu();
  });
  // keep keyboard focus inside the open drawer
  $("#drawer").addEventListener("keydown", (e) => {
    if (e.key !== "Tab") return;
    const focusables = $$("button:not([hidden]), input, textarea", $("#drawer"))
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
