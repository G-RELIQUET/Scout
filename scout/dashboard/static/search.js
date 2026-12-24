/** « Ma recherche »: what Scout looks for, criterion by criterion.
 *
 * Everything that can be asked comes from `GET /criteria`. This page only knows which four
 * come first, and what to add for those whose name is not enough.
 */

import {
  answerTo, api, asked, attempt, button, confirmed, count, fill, h, icon, link, notice, path,
  Refusal, reload, say, start,
} from "/static/base.js";
import { bare, capital, control, levels, same, searchName, tell } from "/static/search-fields.js";

/** What Scout can't do without. The rest is folded. */
const QUESTIONS = [
  { title: "Quel bien\u00a0?", keys: ["kind"], more: "Préciser le bien" },
  {
    title: "Où\u00a0?", keys: ["cities", "radius"], more: "Préciser l'endroit",
    hint: "Des villes, un rayon, ou les deux. Avec les deux, une annonce convient dès qu'elle " +
      "est dans l'une des villes ou dans le rayon.",
  },
  {
    title: "Quel budget\u00a0?", keys: ["price"], more: "Préciser le budget",
    hint: "Prix affiché, frais d'agence compris.",
  },
];
const FIRST = QUESTIONS.flatMap(({ keys }) => keys);
const ALWAYS = ["kind", "price"]; // the only level that Scout accepts for them is the strongest

/** Without them, the server refuses a search: how to name each one, and whether it is there, from
 *  what is asked for as « Obligatoire ». */
const NEEDED = [
  ["un type de bien", ({ kind }) => kind],
  ["un endroit", ({ cities, radius }) => cities || radius],
  ["un prix maximum", ({ price }) => price?.maximum > 0],
];
const LIST = new Intl.ListFormat("fr");

// --- One criterion ------------------------------------------------------------------------

/** Its fields, its level, and what to do when a listing says nothing of it. */
function criterion(spec) {
  const fields = control(spec);
  const level = levels(spec);
  const strict = h("input", { type: "checkbox" });
  const silence =
    h("label", { class: "check small" }, strict, "Écarter si l'annonce n'en dit rien");
  const fixed = ALWAYS.includes(spec.key) && h("p", { class: "tag new" }, "Obligatoire");
  const side = h("div", { class: "side stack" }, fixed || level.element, silence);
  const later = !spec.ready && "Scout ne sait pas encore vérifier ce critère.";
  const hints = [fields.hint, later].filter(Boolean).map((hint) => h("p", { class: "hint" }, hint));
  const trouble = h("p", { class: "error", id: `${spec.key}-error`, hidden: true });
  const help = h("div", { id: `${spec.key}-help` }, hints, trouble);
  const element = h("fieldset", { id: spec.key, class: "criterion", "aria-describedby": help.id },
    h("legend", { tabindex: -1 }, spec.label),
    h("div", { class: "fields stack" }, fields.element, help),
    side,
  );
  const isSet = () => level.read() !== "ignored";
  let wanted = level.usual; // then the last one that was not « Indifférent »
  let filled = false;

  /** Null when there is nothing to keep. A value whose level is « Indifférent » is kept. */
  function read() {
    const setting = fields.read() ?? (spec.setting === "present" ? { minimum: null } : null);
    if (!isSet() && !filled) return null;
    return { key: spec.key, level: level.read(), strict: strict.checked, setting };
  }
  function write(asked) {
    fields.write(asked.setting);
    level.write(asked.level);
    strict.checked = asked.strict ?? false;
    filled = Boolean(fields.read());
    if (isSet()) wanted = asked.level;
  }
  /** A value given makes the criterion count, and a value taken back frees it. */
  function touched(target) {
    const before = filled;
    filled = Boolean(fields.read());
    if (level.boxes.includes(target)) {
      if (isSet()) wanted = level.read();
    } else if (filled && !isSet()) {
      level.write(wanted);
      tell(`${spec.label} : ${level.words()}`);
    } else if (before && !filled && spec.setting !== "present") {
      level.write("ignored");
    }
    if (!trouble.hidden) problem(false);
  }
  /** What the server says of it, beside the fields. */
  function blame(text) {
    trouble.hidden = false;
    fill(trouble, capital(text.replace(`« ${spec.label} » : `, "")));
  }
  /** What can't be sent as it is, said beside the fields too. A level without a value is
   *  only a problem at the `end`. */
  function problem(end = true) {
    const empty = end && isSet() && !read().setting;
    const missing = { text: "indiquez une valeur, ou choisissez « Indifférent ».", inputs: [] };
    const found = fields.problem(end) ?? (empty ? missing : null);
    for (const input of element.querySelectorAll(".fields input")) {
      const wrong = found?.inputs.includes(input);
      input.ariaInvalid = wrong ? "true" : null;
      if (wrong) input.setAttribute("aria-describedby", trouble.id);
      else input.removeAttribute("aria-describedby");
    }
    const text = found && `« ${spec.label} » : ${found.text}`;
    if (found && trouble.hidden && !end) tell(text); // at the end, all of them are told at once
    trouble.hidden = !found;
    fill(trouble, found && capital(found.text));
    return found && { key: spec.key, text };
  }
  function refresh() {
    const kept = !isSet() && filled;
    element.toggleAttribute("data-kept", kept);
    element.disabled = !spec.ready && !isSet() && !kept;
    side.hidden = FIRST.includes(spec.key) && !isSet() && !kept;
    // Until Claude reads the descriptions, it would change nothing for those they may settle.
    silence.hidden = !spec.strict || level.read() !== "required";
  }
  const value = () => filled && isSet() && !fields.problem() && fields.words();
  const words = () => [spec.label, value()].filter(Boolean).join(" : ");
  const begun = () => fields.problem(true) !== null; // a distance, and nothing at its centre
  return {
    spec, fields, element, isSet, read, write, touched, begun, problem, blame, refresh, words,
  };
}

// --- The form --------------------------------------------------------------------------------

/** Criteria under one title. Folded, it says what is set there, or what could be. */
function group(title, criteria) {
  const total = h("span", { class: "count" });
  const told = h("span", { class: "told soft small" });
  const refresh = () => {
    const set = criteria.filter((one) => one.isSet());
    const unit = set.length > 1 ? " critères réglés : " : " critère réglé : ";
    total.hidden = !set.length;
    fill(total, set.length, h("span", { class: "hidden-text" }, unit));
    fill(told, (set.length ? set : criteria).map((one) => one.words()).join(" · "));
  };
  const summary = h("summary", {}, h("h3", {}, title), total, told);
  return { element: h("details", {}, summary, criteria.map((one) => one.element)), refresh };
}

/** The question on the left, the answers on the right. */
const part = (title, hint, ...answers) =>
  h("section", { class: "part" },
    h("div", { class: "stack" }, h("h2", {}, title), hint && h("p", { class: "hint" }, hint)),
    h("div", { class: "answers" }, answers),
  );

/** The whole search, on the screen and in the shape of `SearchReceived`. `end` is the place
 *  of the buttons that need a saved search. Until it is `named`, its name follows it. */
function searchForm(specs, search) {
  const criteria = specs.map(criterion);
  const byKey = new Map(criteria.map((one) => [one.spec.key, one]));
  const rest = criteria.filter((one) => !FIRST.includes(one.spec.key));
  const folded = Map.groupBy(rest, (one) => one.spec.group);
  const groups = [];
  const fold = (title, name) => {
    groups.push(group(title, folded.get(name) ?? []));
    folded.delete(name);
    return groups.at(-1).element;
  };
  const questions = QUESTIONS.map(({ title, hint, keys, more }) => {
    const main = keys.map((key) => byKey.get(key));
    return part(title, hint, main.map((one) => one.element), fold(more, main[0].spec.group));
  });
  const name = h("input", { id: "name", maxlength: 80, autocomplete: "off" });
  const proposed = h("p", { class: "hint", id: "name-hint" },
    "Proposé d'après vos réglages. Changez-le si besoin.");
  const about = { id: "active", "aria-describedby": "active-hint" };
  const active = h("input", { ...about, type: "checkbox", role: "switch", class: "switch" });
  const end = h("div", { class: "row" });
  const element = h("form", { novalidate: true, autocomplete: "off" },
    questions,
    part("Pour affiner",
      "Rien n'est à remplir ici. Un critère obligatoire écarte les annonces qui n'y répondent " +
      "pas, un critère souhaité compte en plus, un critère indifférent ne change rien. Si une " +
      "annonce n'en dit rien, Scout vous la montre, « à vérifier ».",
      [...folded.keys()].map((title) => fold(title, title)),
    ),
    part("Cette recherche", null,
      h("div", { class: "field" }, h("label", { for: "name" }, "Nom"), name, proposed),
      h("div", { class: "field" },
        h("label", { class: "check" }, active, "Recherche active"),
        h("p", { class: "hint", id: "active-hint" },
          "Arrêtée, elle garde ses réglages, et Scout n'y travaille plus."),
      ),
      end,
    ),
  );
  const given = Map.groupBy(search?.criteria ?? [], (one) => byKey.has(one.key));
  const names = (key) => byKey.get(key).fields.names();
  const form = {
    element,
    end,
    named: Boolean(search),
    apart: given.get(false) ?? [], // what the form does not show goes back as it came
    wishes: search?.wishes ?? [], // the same, until milestone 4
    read: () => ({
      name: name.value.trim(),
      active: active.checked,
      wishes: form.wishes,
      criteria: [...form.apart, ...criteria.map((one) => one.read()).filter(Boolean)],
    }),
    refresh(typed = null) {
      for (const one of [...criteria, ...groups]) one.refresh();
      proposed.hidden = form.named;
      if (form.named) name.removeAttribute("aria-describedby");
      else name.setAttribute("aria-describedby", proposed.id);
      if (form.named || typed === name) return; // it may be empty for a while
      name.value = searchName(names("kind"), names("cities"), names("radius")[0]);
    },
    settle: () => Promise.all(criteria.map((one) => one.fields.settle())),
    problems: () => criteria.map((one) => one.problem()).filter(Boolean),
    blame: (key, text) => byKey.get(key)?.blame(text),
    begun: (key) => byKey.get(key).begun(),
    lacks() {
      const required = criteria.map((one) => one.read()).filter((one) => one?.level === "required");
      const asked = Object.fromEntries(required.map(({ key, setting }) => [key, setting]));
      return NEEDED.filter(([, has]) => !has(asked)).map(([words]) => words);
    },
  };
  element.addEventListener("input", ({ target }) => {
    if (target === name) form.named = Boolean(name.value.trim());
    const key = target.closest("fieldset")?.id;
    byKey.get(key)?.touched(target);
    if (key === "radius") byKey.get("cities").touched(); // one place is enough: see NEEDED
    form.refresh(target);
  });
  element.addEventListener("change", ({ target }) => {
    byKey.get(target.closest("fieldset")?.id)?.problem(false);
    form.refresh();
  });
  name.value = String(search?.name ?? "");
  active.checked = search?.active ?? true;
  for (const one of given.get(true) ?? []) byKey.get(one.key).write(one);
  form.refresh();
  return form;
}

// --- Files -------------------------------------------------------------------------------------

/** The form of the search in this file. What it can't show exactly, it refuses. */
async function readFile(file, specs) {
  try {
    const text = file.size < 500_000 ? await file.text() : "";
    const { id, summary, ...search } = JSON.parse(text); // two that the API adds, and never reads
    for (const one of search.criteria) if (ALWAYS.includes(one.key)) one.level = "required";
    const form = searchForm(specs, search);
    const known = form.apart.every((one) => one.key === "transaction");
    const readable = form.wishes.every((one) => typeof one === "string");
    const shown = same(form.read(), { active: true, ...search });
    if (search.criteria.length && known && readable && shown) return form;
  } catch {} // not even a search
  throw new Refusal(0,
    "Scout ne sait pas lire ce fichier. Choisissez une recherche exportée depuis cette page, " +
    "avec la même version de Scout.");
}

function download(search) {
  const text = JSON.stringify(search, null, 2);
  const link = h("a", { download: `recherche-scout-${bare(search.name) || "sans-nom"}.json` });
  link.href = URL.createObjectURL(new Blob([text], { type: "application/json" }));
  link.click();
  setTimeout(() => URL.revokeObjectURL(link.href), 60_000);
}

// --- The page ------------------------------------------------------------------------------

let unsaved = () => false;
addEventListener("beforeunload", (event) => unsaved() && event.preventDefault());
addEventListener("hashchange", () => reveal(location.hash.slice(1)));

/** Opens the group of a criterion and puts the focus there: `/recherche#price`. To `mend`, it
 *  goes to what is wrong there, or still empty. */
function reveal(id, { mend = false } = {}) {
  const target = document.getElementById(id);
  if (!target?.closest("form")) return;
  const folded = target.closest("details");
  if (folded) folded.open = true;
  target.scrollIntoView({ block: "center" });
  const inputs = [...target.querySelectorAll(".fields :is(input, select):enabled")];
  const wrong =
    inputs.find((one) => one.ariaInvalid === "true") ?? inputs.find((one) => !one.value);
  const field =
    (mend && wrong) ||
    inputs[0] ||
    target.querySelector(".levels :checked:enabled") ||
    target.querySelector("legend") ||
    target;
  field.focus({ preventScroll: true });
}

async function render(main) {
  const [specs, searches] = await Promise.all([api("/criteria"), api("/searches")]);
  const id = asked("id");
  const found = searches.find((one) => String(one.id) === id);
  const current = id === "new" ? null : (found ?? searches[0] ?? null);
  const form = searchForm(specs, current);
  draw(main, { specs, searches, current, form, saved: form.read() });
  reveal(location.hash.slice(1));
  if (id && id !== "new" && !found) say("Cette recherche n'existe plus.", { alert: true });
}

/** `page` is what is on the screen: every criterion, the searches, the current one or null
 *  when it is new, its form, what Scout holds of it (`saved`), and the `file` it came from. */
function draw(main, page) {
  const { specs, form } = page;
  const head = h("div", { class: "head stack" });
  const complaints = h("div");
  const told = h("span");
  const outcome = h("span", { role: "status" });
  const saver = button(null, "Enregistrer", null, { type: "submit" });
  const after = h("div", { class: "row" }); // where to go once it is saved
  const about = { class: "save pill", role: "group", "aria-label": "Enregistrement", tabindex: -1 };
  const bar = h("div", about,
    h("p", {}, told, " ", outcome), h("div", { class: "row" }, saver, after));
  const picker = h("input", { type: "file", accept: ".json,application/json", hidden: true });
  const importer = button(null, [icon("import"), "Importer un fichier"], () => picker.click());
  let turn = 0; // what the loop answers no longer counts once something else has changed

  /** The names of what is not saved yet. What is only begun is not saved either. */
  function changes() {
    const [before, after] = [page.saved, form.read()];
    const differs = ({ key }) =>
      form.begun(key) ||
      !same(...[before, after].map(({ criteria }) => criteria.find((one) => one.key === key)));
    return [
      before.name !== after.name && "Nom",
      before.active !== after.active && (after.active ? "Recherche active" : "Recherche arrêtée"),
      ...specs.filter(differs).map((spec) => spec.label),
    ].filter(Boolean);
  }

  /** The pill only shows when it has something to ask: what changed, or what a new search lacks. */
  function refresh() {
    const names = changes();
    const few = names.length > 3 ? [...names.slice(0, 2), `${names.length - 2} autres`] : names;
    const list = `${count(names.length, "changement")} à enregistrer : ${few.join(", ")}.`;
    const lacks = page.current ? [] : form.lacks();
    const next = lacks.length ? `Il manque ${LIST.format(lacks)}.` : "Votre recherche est prête.";
    turn += 1;
    fill(outcome);
    fill(after);
    fill(told, page.current ? list : next);
    saver.hidden = false;
    saver.classList.toggle("main", !lacks.length);
    bar.hidden = !names.length;
  }

  /** The title, the other searches, and what to know before the form. */
  function introduce() {
    const { searches, current, file } = page;
    const tab = (one, id, name) =>
      h("a", { href: path("/recherche", { id }), "aria-current": one === current ? "page" : null },
        name, one && !one.active && h("span", { class: "tag" }, "arrêtée"));
    const tabs = searches.map((one) => tab(one, one.id, one.name));
    if (!current) tabs.push(tab(null, "new", "Nouvelle recherche"));
    const another = [icon("add"), "Nouvelle recherche"];
    fill(head,
      h("div", { class: "title" },
        h("h1", {}, "Ma recherche"),
        current && link("/recherche?id=new", another),
        picker,
      ),
      tabs.length > 1 && h("nav", { class: "tabs", "aria-label": "Vos recherches" }, tabs),
      file && notice("info", `Voici « ${file} ». Vérifiez cette recherche, puis enregistrez-la.`),
      !file && !searches.length && h("p", { class: "prose" },
        "Dites à Scout ce que vous cherchez. Un type de bien, un endroit et un prix maximum " +
        "suffisent pour commencer. Vous pourrez tout changer ensuite."),
    );
    const exporter = button(null, [icon("export"), "Exporter dans un fichier"], () =>
      attempt(exporter, write));
    const remover = button("danger", [icon("trash"), "Supprimer cette recherche"], () =>
      attempt(remover, remove));
    fill(form.end, current && exporter, importer, current && remover);
  }

  /** Everything to fix, in one place, each with the way there. See `ToFix`. */
  function complain(problems) {
    for (const { key, text } of problems) form.blame(key, text);
    const lines = problems.map(({ key, text }) => {
      const go = (event) => { event.preventDefault(); reveal(key, { mend: true }); };
      return h("li", {}, key ? h("a", { href: `#${key}`, onclick: go }, text) : text);
    });
    const title = h("h2", { tabindex: -1 }, `${count(problems.length, "chose")} à corriger`);
    const box = notice("alert", [title, h("ul", { class: "reasons" }, lines)]);
    box.removeAttribute("role"); // the focus goes there, and it would be said twice
    fill(complaints, box);
    title.focus();
  }

  /** False when what is typed can't be sent, once it is said. */
  async function ready() {
    await form.settle().catch(() => null); // no answer: the text stays, and is a problem
    const problems = form.problems();
    if (problems.length) complain(problems);
    return !problems.length;
  }

  /** False when another tab has saved this search since, and the user would rather look first. */
  async function mayReplace(current) {
    const latest = (await api("/searches")).find((one) => one.id === current.id);
    if (!latest || same(latest, current)) return true; // gone: the server will say so
    return confirmed("Remplacer l'autre version ?",
      "Cette recherche a changé dans un autre onglet. Si vous enregistrez, les réglages d'ici " +
      "remplaceront les siens. Pour voir les siens, annulez, puis rechargez la page.",
      "Remplacer");
  }

  function hold(news) {
    Object.assign(page, news);
    fill(complaints);
    form.refresh();
    introduce();
    refresh();
  }

  async function save() {
    if (!(await ready())) return;
    const { current, searches: list } = page;
    const [method, address] = current ? ["PUT", `/searches/${current.id}`] : ["POST", "/searches"];
    const wanted = form.read();
    if (current && !unsaved()) return say("Tout est déjà enregistré.");
    if (current && !(await mayReplace(current))) return;
    try {
      const { search, control } = await api(address, { method, body: wanted });
      const all = current ? list.with(list.indexOf(current), search) : [...list, search];
      form.named = true;
      hold({ current: search, searches: all, saved: wanted, file: null });
      history.replaceState(null, "", path("/recherche", { id: all.length > 1 ? search.id : null }));
      if (unsaved()) return; // typed since: the pill says so
      // The pill stays for the answer. The way to go on is one key further.
      fill(told, "C'est enregistré.");
      bar.hidden = false;
      saver.hidden = true;
      bar.focus({ preventScroll: true });
      follow(control);
    } catch (error) {
      const { status, problems, message } = error;
      if (status === 422) return complain(problems.length ? problems : [{ text: message }]);
      const others = list.filter((one) => one !== current);
      if (status === 404) hold({ current: null, searches: others, saved: { criteria: [] } });
      throw error;
    }
  }

  /** Waits for the loop, which says what it will do with the search. */
  async function follow(control) {
    const mine = turn;
    const show = (...content) => mine === turn && fill(outcome, content);
    // On the left, « C'est enregistré » is only seen.
    show(h("span", { class: "hidden-text" }, "C'est enregistré. "), "Scout en prend connaissance…");
    try {
      const { alive } = await api("/status");
      const run = [" Pour qu'il cherche, tapez ", h("code", {}, "scout run"), " dans un terminal."];
      if (!alive) return show("Scout est arrêté.", run);
      const answer = (await answerTo(control)) ?? "Scout est occupé, il en tiendra compte bientôt.";
      const { status, lacks, looked } = await api("/status");
      const isFirst = status === "running" && !lacks && !looked;
      if (!show(answer, isFirst && " La première fois, comptez quelques minutes.")) return;
      const news = path("/", { search: page.searches.length > 1 ? page.current.id : null });
      fill(after, link(news, "Voir les nouveautés"));
    } catch {
      show(); // it is saved, and the top bar says that the dashboard no longer answers
    }
  }

  async function write() {
    if (await ready()) download(form.read());
  }

  async function load() {
    const [file] = picker.files;
    picker.value = ""; // the same file, chosen again, is a change too
    const read = await readFile(file, specs);
    const why = "Ce que vous avez changé n'est pas encore enregistré.";
    if (unsaved() && !(await confirmed("Remplacer votre saisie\u00a0?", why, "Remplacer"))) return;
    history.replaceState(null, "", "/recherche?id=new");
    draw(main, { ...page, current: null, form: read, saved: { criteria: [] }, file: file.name });
    Object.assign(main.querySelector(".head .notice"), { tabIndex: -1 }).focus();
  }

  async function remove() {
    const { id, name } = page.current;
    const why = "Scout effacera ses réglages et ce qu'il a conclu pour chaque annonce. " +
      "Les biens que vous avez gardés resteront dans le suivi.";
    if (!(await confirmed(`Supprimer « ${name} »\u00a0?`, why, "Supprimer"))) return;
    await api(`/searches/${id}`, { method: "DELETE" });
    history.replaceState(null, "", "/recherche");
    await reload(main, render); // it puts the focus on the title
    scrollTo(0, 0);
    say("Recherche supprimée.");
  }

  picker.addEventListener("change", () => attempt(importer, load));
  form.element.append(bar);
  form.element.addEventListener("input", refresh);
  form.element.addEventListener("change", refresh); // a name left empty is given again
  form.element.addEventListener("submit", (event) => {
    event.preventDefault();
    attempt(saver, save);
  });
  unsaved = () => changes().length > 0;
  const { style } = document.documentElement;
  new ResizeObserver(() => { // the pill grows with what it says
    const comes = bar.offsetHeight > 0 && !parseFloat(style.getPropertyValue("--save"));
    style.setProperty("--save", `${bar.offsetHeight}px`);
    // It must not hide the field that has just called it.
    const field = document.activeElement;
    if (comes && field.matches("form :focus-visible")) field.scrollIntoView({ block: "nearest" });
  }).observe(bar);
  fill(main, head, complaints, form.element);
  hold({});
}

start(render);
