// The resume page. Plain JavaScript, no build step. All text goes in as text, never as HTML.
const view = document.getElementById("view");
const toast = document.getElementById("toast");
const LAYOUTS = { brand: "Two columns", executive: "One column, strengths first", compact: "Plain, for application forms" };
const KINDS = ["talk", "writing", "project", "award"];
let state = null;
let dirty = false; // unsaved changes on the open resume
let here = "";

// ---- small helpers

function h(tag, props = {}, ...children) {
  const node = document.createElement(tag);
  for (const [name, value] of Object.entries(props)) {
    if (name.startsWith("on")) node.addEventListener(name.slice(2), value);
    else if (name in node && name !== "list" && name !== "form") node[name] = value;
    else if (value !== undefined && value !== null && value !== false) node.setAttribute(name, value);
  }
  node.append(...children.flat(Infinity).filter((c) => c !== null && c !== undefined && c !== false && c !== ""));
  return node;
}

let toastTimer;
function say(text, bad = false) {
  toast.textContent = text;
  toast.className = bad ? "bad" : "";
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => (toast.textContent = ""), bad ? 9000 : 3500);
}

async function api(path, body) {
  let reply;
  try {
    reply = await fetch(path, body && { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
  } catch {
    throw new Error("Can't reach the server. Is the computer it runs on awake?");
  }
  const data = await reply.json().catch(() => ({ error: "The server gave an unreadable answer." }));
  if (data.login) location.href = "/login";
  if (!reply.ok) throw new Error(data.error);
  return data;
}

/** Run an action from a button: disabled while it works, and any problem is shown. */
const does = (action) => async (event) => {
  event.preventDefault();
  const button = event.submitter || event.currentTarget;
  button.disabled = true;
  try {
    await action(event);
  } catch (e) {
    say(e.message, true);
  } finally {
    button.disabled = false;
  }
};

async function waitFor(taskId) {
  for (;;) {
    await new Promise((r) => setTimeout(r, 1500));
    const task = await api(`/api/task?id=${taskId}`);
    if (task.state === "done") return task.result;
    if (task.state === "failed") throw new Error(task.error);
  }
}

const refresh = async () => (state = await api("/api/state"));
const month = (text) => {
  if (!text) return "now";
  const [year, m] = text.split("-");
  return m ? `${new Date(2000, m - 1).toLocaleString("en", { month: "short" })} ${year}` : year;
};
const span = (job) => `${month(job.start_date)} to ${month(job.end_date)}`;
const field = (label, input) => h("label", { className: "field" }, label, input);
const remember = (key, value) => localStorage.setItem(key, value);
const recall = (key, fallback) => localStorage.getItem(key) || fallback;

function lookPicker(chosen, onpick) {
  return h("fieldset", {}, h("legend", {}, "Look"),
    h("div", { className: "looks" }, state.looks.map((look) =>
      h("label", { className: "look", title: look.description },
        h("input", { type: "radio", name: "brand", value: look.id, checked: look.id === chosen, onchange: () => onpick(look.id) }),
        h("img", { src: `/static/looks/${look.id}.jpg`, alt: look.description, loading: "lazy" }), look.id))));
}
const choice = (options, chosen, onpick) =>
  h("select", { onchange: (e) => onpick(e.target.value) },
    Object.entries(options).map(([value, label]) => h("option", { value, selected: String(chosen) === value }, label)));

// ---- new resume

function makePage() {
  const pick = { brand: recall("brand", "emerald"), layout: recall("layout", "brand"), pages: Number(recall("pages", 1)) };
  const posting = h("textarea", { id: "posting", placeholder: "Paste the whole job posting here", value: sessionStorage.getItem("posting") || "",
    oninput: () => sessionStorage.setItem("posting", posting.value) });
  const questions = h("textarea", { placeholder: "One per line" });
  const reword = h("input", { type: "checkbox", checked: true });
  const run = (withPosting) => does(async () => {
    if (withPosting && !posting.value.trim()) throw new Error("Paste a job posting first.");
    Object.entries(pick).forEach(([k, v]) => remember(k, v));
    const body = { ...pick, posting: withPosting ? posting.value : "", questions: questions.value, rewrite: reword.checked };
    const { task } = await api("/api/make", body);
    working(withPosting ? "Choosing and checking what goes on your resume" : "Drawing your resume",
      withPosting ? "Every reworded line is checked against your own record. This takes a minute or two." : "");
    try {
      const { resume } = await waitFor(task);
      sessionStorage.removeItem("posting");
      if (location.hash.slice(1).startsWith("make") || !location.hash) location.hash = `resume/${encodeURIComponent(resume)}`;
      else say("Your resume is ready, under Finished.");
    } catch (e) {
      if (here === "make") makePage();
      throw e;
    }
  });
  view.replaceChildren(
    h("h1", {}, "New resume"),
    h("div", { className: "make" },
      h("div", { className: "stack" },
        field("Job posting", posting),
        h("details", {}, h("summary", {}, "Questions you'd like to be asked"),
          h("p", { className: "muted small" }, "It picks lines that lead an interviewer to these."), questions)),
      h("div", { className: "stack" },
        lookPicker(pick.brand, (v) => (pick.brand = v)),
        h("div", { className: "grid" },
          field("Layout", choice(LAYOUTS, pick.layout, (v) => (pick.layout = v))),
          field("Length", choice({ 1: "One page", 2: "Up to two pages" }, pick.pages, (v) => (pick.pages = Number(v))))),
        h("label", { className: "check" }, reword, "Let it lightly reword my lines"),
        h("div", { className: "row" },
          h("button", { className: "primary", onclick: run(true) }, "Make resume"),
          h("button", { onclick: run(false) }, "General resume, no posting")))));
}

function working(title, detail) {
  view.replaceChildren(h("div", { className: "working", role: "status" }, h("h1", {}, title), h("div", { className: "bar" }), detail && h("p", { className: "muted" }, detail)));
}

// ---- finished resumes

function finishedPage() {
  view.replaceChildren(h("h1", {}, "Finished resumes"),
    state.resumes.length
      ? h("ul", { className: "resumes" }, state.resumes.map((r) => h("li", {},
          h("a", { href: `#resume/${encodeURIComponent(r.id)}` },
            h("img", { src: `/api/sheet?id=${encodeURIComponent(r.id)}&v=${r.changed}`, alt: "", loading: "lazy" }),
            h("strong", {}, r.role || "General"),
            h("span", { className: "muted small" }, [r.company, new Date(r.changed * 1000).toLocaleDateString()].filter(Boolean).join(", "))))))
      : h("p", { className: "muted" }, "None yet. ", h("a", { href: "#make" }, "Make your first one.")));
}

async function resumePage(id) {
  working("Opening", "");
  let resume = await api(`/api/resume?id=${encodeURIComponent(id)}`);
  const plan = resume.plan;
  const pick = { brand: resume.brand, layout: resume.layout, pages: resume.pages };
  const jobs = new Map(state.pool.jobs.map((j) => [j.id, j]));
  const place = encodeURIComponent(id);
  const sheets = h("div", { className: "sheets" });
  const status = h("span", { className: "muted small" });
  const notes = h("div");
  const body = h("div", { className: "stack" });
  const changed = () => {
    dirty = true;
    sheets.classList.add("old");
    status.textContent = "Changes not in the PDF yet";
  };
  const show = () => {
    dirty = false;
    sheets.classList.remove("old");
    status.textContent = "";
    const now = Date.now();
    sheets.replaceChildren(...Array.from({ length: resume.sheets }, (_, i) =>
      h("img", { src: `/api/sheet?id=${place}&page=${i + 1}&v=${now}`, alt: `Page ${i + 1} of the resume` })));
    notes.replaceChildren(...(resume.notes.length ? [h("details", { className: "note", open: resume.notes.length < 4 },
      h("summary", {}, `Left out or worth a look (${resume.notes.length})`),
      h("ul", { className: "plain small" }, resume.notes.map((n) => h("li", {}, n.replace("Left out to fit, from ", "").replace("Left out to fit: ", "")))))] : []));
  };
  const update = does(async () => {
    status.textContent = "Drawing the PDF";
    try {
      resume = await api("/api/resume", { id, plan, ...pick });
    } catch (e) {
      status.textContent = "Changes not in the PDF yet";
      throw e;
    }
    show();
    say("PDF updated.");
  });

  const move = (list, i, by) => () => {
    list.splice(i + by, 0, list.splice(i, 1)[0]);
    changed();
    draw();
  };
  const line = (picked, i, list, bullets) => {
    const record = bullets.get(picked.id);
    if (!record || record.hidden) {
      return h("li", { className: "line" }, h("p", { className: "muted" }, "(switched off in your career) ", record?.content),
        h("button", { onclick: () => { list.splice(i, 1); changed(); draw(); } }, "Take off"));
    }
    const mine = record.content;
    const box = h("textarea", { value: picked.text || mine, "aria-label": "Line on the resume", oninput: () => {
      picked.text = box.value.trim() === mine ? "" : box.value.trim();
      changed();
    } });
    return h("li", { className: "line" }, box,
      h("div", { className: "moves" },
        h("button", { className: "quiet", "aria-label": "Move up", disabled: i === 0, onclick: move(list, i, -1) }, "↑"),
        h("button", { className: "quiet", "aria-label": "Move down", disabled: i === list.length - 1, onclick: move(list, i, 1) }, "↓"),
        h("button", { className: "quiet", "aria-label": "Take this line off", onclick: () => { list.splice(i, 1); changed(); draw(); } }, "✕")),
      picked.text && h("p", { className: "yours small muted" }, `Your words: ${mine} `,
        h("button", { className: "quiet small", onclick: () => { picked.text = ""; changed(); draw(); } }, "Use mine")));
  };
  const job = (record) => {
    const entry = plan.jobs.find((j) => j.job_id === record.id);
    if (!entry) {
      return h("section", { className: "job title" }, h("p", { className: "muted" }, `${record.role}, ${record.company}: left off`),
        h("button", { onclick: () => {
          plan.jobs.push({ job_id: record.id, title: record.role, bullets: [] });
          const order = [...jobs.keys()];
          plan.jobs.sort((a, b) => order.indexOf(a.job_id) - order.indexOf(b.job_id));
          changed();
          draw();
        } }, "Put back"));
    }
    const bullets = new Map(record.bullets.map((b) => [b.id, b]));
    const spare = record.bullets.filter((b) => !b.hidden && !entry.bullets.some((e) => e.id === b.id));
    const titles = [...new Set([record.role, ...record.alt_roles])];
    return h("section", { className: "job" },
      h("div", { className: "title" },
        h("div", {}, h("h3", {}, entry.title || record.role), h("p", { className: "muted small" }, `${record.company}, ${span(record)}`)),
        h("button", { className: "quiet", onclick: () => { plan.jobs = plan.jobs.filter((j) => j !== entry); changed(); draw(); } }, "Leave off")),
      titles.length > 1 && field("Title to show", choice(Object.fromEntries(titles.map((t) => [t, t])), entry.title || record.role, (v) => { entry.title = v; changed(); draw(); })),
      h("ul", { className: "lines" }, entry.bullets.map((b, i) => line(b, i, entry.bullets, bullets))),
      spare.length > 0 && h("details", {}, h("summary", {}, `Add a line (${spare.length} more)`),
        h("ul", {}, spare.map((b) => h("li", { className: "entry" }, h("p", {}, b.content),
          h("button", { "aria-label": `Add: ${b.content}`, onclick: () => { entry.bullets.push({ id: b.id, text: "", reason: "" }); changed(); draw(); } }, "Add"))))));
  };
  const chips = (title, records, key, name) => {
    const shown = records.filter((r) => !r.hidden);
    if (!shown.length) return null;
    plan[key] ||= [];
    return h("section", { className: "job" }, h("h3", {}, title), h("div", { className: "chips", style: "margin-top:.6rem" }, shown.map((r) => {
      const chip = h("button", { "aria-pressed": String(plan[key].includes(r.id)), onclick: () => {
        plan[key] = plan[key].includes(r.id) ? plan[key].filter((x) => x !== r.id) : [...plan[key], r.id];
        chip.setAttribute("aria-pressed", plan[key].includes(r.id));
        changed();
      } }, name(r));
      return chip;
    })));
  };
  const text = (label, key) => {
    const box = h("textarea", { value: plan[key] || "", oninput: () => { plan[key] = box.value; changed(); } });
    return field(label, box);
  };
  const isTool = (s) => s.category === "technical";
  const draw = () => {
    const at = scrollY;
    body.replaceChildren(
      text("Line under your name", "headline"), text("Summary", "summary"),
      ...[...jobs.values()].map(job),
      ...[chips("Strengths", state.pool.skills.filter((s) => !isTool(s)), "skill_ids", (s) => s.name),
        chips("Tools", state.pool.skills.filter(isTool), "tool_ids", (s) => s.name),
        chips("Talks and projects", state.pool.extras, "extra_ids", (x) => x.title),
        chips("Community", state.pool.volunteer, "volunteer_ids", (v) => `${v.role}, ${v.organization}`)].filter(Boolean));
    scrollTo(0, at);
  };
  const list = (title, items, className) => items?.length > 0 && h("div", { className }, h("h3", {}, title), h("ul", {}, items.map((x) => h("li", {}, x))));

  draw();
  show();
  view.replaceChildren(
    h("div", { className: "title" },
      h("div", {}, h("h1", {}, plan.role || "General"), plan.company && h("p", { className: "muted" }, plan.company)),
      h("div", { className: "row" },
        h("a", { className: "button", href: `/api/pdf?id=${place}&view=1`, target: "_blank", rel: "noopener" }, "Open PDF"),
        h("a", { className: "button primary", href: `/api/pdf?id=${place}`, onclick: (e) => {
          if (dirty && !confirm("Your latest changes aren't in the PDF yet. Download it anyway?")) e.preventDefault();
        } }, "Download PDF"))),
    h("div", { className: "editor" }, sheets,
      h("div", { className: "stack" },
        !resume.checked && h("p", { className: "note" }, "The check on rewording didn't run, so only your own words were used. Make it again for a tailored version."),
        plan.strategy && h("p", {}, plan.strategy),
        (plan.matched?.length > 0 || plan.missing?.length > 0) && h("div", { className: "card fit" },
          list("They want, you have", plan.matched), list("They want, not in your record", plan.missing, "miss")),
        notes,
        h("details", {}, h("summary", {}, "Change the look"), h("div", { className: "stack" },
          lookPicker(pick.brand, (v) => { pick.brand = v; changed(); }),
          h("div", { className: "grid" },
            field("Layout", choice(LAYOUTS, pick.layout, (v) => { pick.layout = v; changed(); })),
            field("Length", choice({ 1: "One page", 2: "Up to two pages", 3: "Up to three pages" }, pick.pages, (v) => { pick.pages = Number(v); changed(); }))))),
        body,
        plan.questions?.length > 0 && h("details", {}, h("summary", {}, "Questions to prepare for"),
          h("ul", { className: "plain" }, plan.questions.map((q) => h("li", {}, h("strong", {}, q.question), h("p", { className: "muted small" }, q.answer_with))))),
        resume.rejected.length > 0 && h("details", {}, h("summary", {}, "Rewording it threw out"),
          h("ul", { className: "plain small" }, resume.rejected.map((r) => h("li", {}, r.new, h("p", { className: "muted" }, r.why))))),
        resume.posting && h("details", {}, h("summary", {}, "The job posting"), h("p", { className: "small", style: "white-space:pre-wrap" }, resume.posting)),
        h("div", { className: "savebar" }, h("button", { className: "primary", onclick: update }, "Update PDF"), status))));
}

// ---- career

const FIELDS = {
  jobs: { role: "Title", company: "Company", start_date: "Started (month and year)", end_date: "Ended (empty if current)", location: "Place" },
  bullets: { content: "What you did" },
  extras: { title: "Title", venue: "Where", year: "Year", detail: "One line about it", url: "Link" },
  skills: { name: "Name", description: "One line about it" },
  education: { degree: "Degree or certificate", field: "Subject", institution: "From", year: "Year" },
  volunteer: { role: "Role", organization: "Organization" },
  profile: { name: "Name", headline: "Line under your name", email: "Email", phone: "Phone", location: "Place", linkedin: "LinkedIn", github: "GitHub", website: "Website", summary: "Summary" },
};
const LONG = ["content", "summary", "description", "detail"];

async function save(table, id, fields, message = "Saved.") {
  await api("/api/save", { table, id, fields });
  await refresh();
  careerPage();
  say(message);
}

function form(table, record, done, extra = {}) {
  const inputs = {};
  const kind = table === "extras" && choice(Object.fromEntries(KINDS.map((k) => [k, k])), record?.kind || "talk", () => {});
  return h("form", { className: "stack", onsubmit: does(async () => {
    const fields = Object.fromEntries(Object.entries(inputs).map(([k, i]) => [k, i.value]));
    if (kind) fields.kind = kind.value;
    await save(table, record?.id, { ...extra, ...fields });
  }) },
    h("div", { className: "grid" }, kind && field("Kind", kind), Object.entries(FIELDS[table]).map(([name, label]) => {
      inputs[name] = h(LONG.includes(name) ? "textarea" : "input", { value: record?.[name] ?? "" });
      const labelled = field(label, inputs[name]);
      if (LONG.includes(name)) labelled.style.gridColumn = "1 / -1";
      return labelled;
    })),
    h("div", { className: "row" }, h("button", { className: "primary" }, "Save"), h("button", { type: "button", onclick: done }, "Cancel")));
}

function entry(table, record, text, about) {
  const item = h("li", { className: record.hidden ? "entry off" : "entry" });
  const rest = () => item.replaceChildren(
    h("p", {}, text),
    h("div", { className: "actions" },
      "hidden" in record && h("button", { className: "quiet", "aria-label": `${record.hidden ? "Use" : "Don't use"}: ${text}`,
        onclick: does(() => save(table, record.id, { hidden: record.hidden ? 0 : 1 }, record.hidden ? "Resumes can use it now." : "Kept, but left off resumes.")) },
        record.hidden ? "Use" : "Don't use"),
      h("button", { className: "quiet", "aria-label": `Edit: ${text}`, onclick: () => {
        item.replaceChildren(form(table, record, rest));
        item.querySelector("textarea, input").focus();
      } }, "Edit")),
    ...(about ? [h("p", { className: "wide small muted" }, about)] : []));
  rest();
  return item;
}

function adder(label, table, extra) {
  const spot = h("div");
  const closed = () => spot.replaceChildren(h("button", { onclick: () => {
    spot.replaceChildren(form(table, null, closed, extra));
    spot.querySelector("textarea, input").focus();
  } }, label));
  closed();
  return spot;
}

function notesCard() {
  const notes = h("textarea", { placeholder: "Since 2023 I…", style: "min-height:7rem", value: sessionStorage.getItem("notes") || "",
    oninput: () => sessionStorage.setItem("notes", notes.value) });
  const out = h("div", { className: "stack" });
  return h("section", { className: "card" }, h("h2", {}, "Tell it what you've done"),
    h("p", { className: "muted" }, "Type, paste or dictate, as rough as you like. You approve each line before it's kept. The notes go to Claude as written, so leave out anything private."),
    notes,
    h("div", { className: "row" }, h("button", { className: "primary", onclick: does(async () => {
      const { task } = await api("/api/notes", { notes: notes.value });
      out.replaceChildren(h("div", { className: "bar", role: "status", "aria-label": "Reading your notes" }));
      try {
        found(await waitFor(task), out);
      } catch (e) {
        out.replaceChildren();
        throw e;
      }
    }) }, "Find the accomplishments")), out);
}

function found({ data, left_out: leftOut, questions }, out) {
  const jobs = new Map(state.pool.jobs.map((j) => [j.id, j]));
  const wanted = [];
  const row = (record, key, about) => {
    const on = h("input", { type: "checkbox", checked: true, "aria-label": "Keep this" });
    const box = h("textarea", { value: record[key], "aria-label": "Wording" });
    wanted.push({ record, key, on, box });
    return h("li", { className: "stack" }, h("div", { className: "row", style: "flex-wrap:nowrap" }, on, box), h("p", { className: "small muted" }, about, " ", record.source));
  };
  const groups = (data.jobs || []).map((job) => {
    const known = jobs.get(job.id);
    const start = known ? null : h("input", { value: job.start_date || "", placeholder: "Mar 2024" });
    return { job, start, node: h("section", { className: "stack" }, h("h3", {}, known ? `${known.role}, ${known.company}` : `New job: ${job.role}, ${job.company}`),
      start && field("Started", start), h("ul", { className: "stack" }, job.bullets.map((b) => row(b, "content", "From your")))) };
  });
  const extras = data.extras || [];
  const none = !groups.length && !extras.length;
  out.replaceChildren(h("div", { className: "stack" },
    none && h("p", {}, "Nothing new found in that."),
    ...groups.map((g) => g.node),
    extras.length > 0 && h("section", {}, h("h3", {}, "Talks and projects"), h("ul", { className: "stack" }, extras.map((x) => row(x, "title", x.kind)))),
    leftOut.length > 0 && h("details", {}, h("summary", {}, `Left out (${leftOut.length})`), h("ul", { className: "plain small" }, leftOut.map((x) => h("li", {}, x)))),
    questions.length > 0 && h("div", { className: "note" }, h("h3", {}, "Answering these would make them stronger"), h("ul", { className: "plain" }, questions.map((q) => h("li", {}, q)))),
    !none && h("button", { className: "primary", onclick: does(async () => {
      const keep = new Set(wanted.filter((w) => w.on.checked && w.box.value.trim()).map((w) => (w.record[w.key] = w.box.value.trim(), w.record)));
      const chosen = {
        jobs: groups.map(({ job, start }) => ({ ...job, ...(start ? { start_date: start.value } : {}), bullets: job.bullets.filter((b) => keep.has(b)) })).filter((j) => j.bullets.length),
        extras: extras.filter((x) => keep.has(x)),
      };
      if (chosen.jobs.some((j) => !j.id && !j.start_date.trim())) throw new Error("Fill in when the new job started.");
      const done = await api("/api/found", chosen);
      sessionStorage.removeItem("notes");
      await refresh();
      careerPage();
      say(`Added ${done.added}.`);
    }) }, "Keep the ticked ones")));
}

function careerPage() {
  const at = scrollY;
  const { pool, gaps } = state;
  const isTool = (s) => s.category === "technical";
  const waiting = pool.jobs.flatMap((j) => j.bullets.filter((b) => b.hidden && b.source?.startsWith("needs your yes")).map((b) => [j, b]));
  const group = (title, items, add) => h("section", {}, h("h2", {}, title), items.length > 0 && h("ul", {}, items), add);
  const tuck = (records, make) => {
    const off = records.filter((r) => r.hidden);
    return [records.filter((r) => !r.hidden).map(make), off.length > 0 && h("li", {}, h("details", {}, h("summary", {}, `Kept but not used (${off.length})`), h("ul", {}, off.map(make))))];
  };
  const bullet = (b) => entry("bullets", b, b.content, b.hidden ? b.source : "");
  const job = (j) => {
    const head = h("div", { className: "title" });
    const rest = () => head.replaceChildren(
      h("div", {}, h("h3", {}, j.role), h("p", { className: "muted small" }, [j.company, span(j)].join(", "))),
      h("button", { className: "quiet", "aria-label": `Edit ${j.role}, ${j.company}`, onclick: () => head.replaceChildren(form("jobs", j, rest)) }, "Edit job"));
    rest();
    return h("section", { className: "card" }, head, h("ul", {}, tuck(j.bullets, bullet)), h("div", { style: "margin-top:.8rem" }, adder("Add an accomplishment", "bullets", { job_id: j.id })));
  };
  const profile = h("section", { className: "card" });
  const profileRest = () => profile.replaceChildren(h("div", { className: "title" },
    h("div", {}, h("h2", {}, pool.profile.name || "Your details"), h("p", { className: "muted" }, pool.profile.headline || "")),
    h("button", { onclick: () => profile.replaceChildren(form("profile", pool.profile.id ? pool.profile : null, profileRest)) }, "Edit details")));
  profileRest();
  const names = (...parts) => parts.filter(Boolean).join(", ");
  view.replaceChildren(h("h1", {}, "My career"), h("div", { className: "career" },
    waiting.length > 0 && h("section", { className: "card" }, h("h2", {}, "Are these true?"),
      h("p", { className: "muted" }, "Found in your notes. They stay off resumes until you say yes."),
      h("ul", {}, waiting.map(([j, b]) => entry("bullets", b, b.content, `${j.role}, ${j.company}`)))),
    notesCard(),
    gaps.length > 0 && h("section", { className: "note" }, h("h2", {}, "Worth fixing"), h("ul", { className: "plain" }, gaps.map((g) => h("li", {}, g)))),
    profile,
    h("section", {}, h("h2", {}, "Jobs"), pool.jobs.map(job), adder("Add a job", "jobs")),
    group("Talks, writing, projects and awards", tuck(pool.extras, (x) => entry("extras", x, names(x.title, x.venue, x.year), x.kind)), adder("Add one", "extras")),
    group("Strengths", tuck(pool.skills.filter((s) => !isTool(s)), (s) => entry("skills", s, s.name, s.description)), adder("Add a strength", "skills")),
    h("section", {}, h("h2", {}, "Tools"), h("p", { className: "muted" }, "Tap the ones resumes may list."),
      h("div", { className: "chips" }, pool.skills.filter(isTool).map((s) => h("button", { "aria-pressed": String(!s.hidden),
        onclick: does(() => save("skills", s.id, { hidden: s.hidden ? 0 : 1 })) }, s.name))),
      adder("Add a tool", "skills", { category: "technical" })),
    group("Education and certificates", tuck(pool.education, (e) => entry("education", e, names(e.degree, e.field, e.institution, e.year))), adder("Add one", "education")),
    group("Community", tuck(pool.volunteer, (v) => entry("volunteer", v, names(v.role, v.organization))), adder("Add one", "volunteer"))));
  scrollTo(0, at);
}

// ---- moving around

async function go() {
  const where = location.hash.slice(1) || "make";
  if (where === here) return;
  if (dirty && !confirm("Leave without updating the PDF? Your changes will be lost.")) {
    history.replaceState(null, "", `#${here}`);
    return;
  }
  dirty = false;
  here = where;
  const [page, id] = where.split("/");
  for (const link of document.querySelectorAll("nav a")) {
    if (link.hash === `#${page === "resume" ? "finished" : page}`) link.setAttribute("aria-current", "page");
    else link.removeAttribute("aria-current");
  }
  try {
    await refresh();
    scrollTo(0, 0);
    if (page === "resume") await resumePage(decodeURIComponent(id));
    else ({ finished: finishedPage, career: careerPage })[page]?.() ?? (page === "make" && makePage());
    view.focus({ preventScroll: true });
  } catch (e) {
    view.replaceChildren(h("div", { className: "working" }, h("h1", {}, "That didn't open"), h("p", {}, e.message),
      h("button", { onclick: () => location.reload() }, "Try again")));
  }
}
addEventListener("hashchange", go);
addEventListener("beforeunload", (e) => dirty && e.preventDefault());
go();
