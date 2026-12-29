/** « Ma recherche »: what Scout looks for, criterion by criterion.
 *
 * Everything that can be asked comes from `GET /criteria`. This page only knows which four
 * come first, and what to add for those whose name is not enough. A new search may also start
 * from a sentence: Claude fills the form, and the user has the last word.
 */

import {
  answerTo, api, asked, attempt, button, confirmed, count, errorLine, fill, h, icon, link, notice,
  number, path, problem as failure, Refusal, reload, say, start,
} from "/static/base.js";
import {
  bare, capital, control, levels, same, searchName, tell, trips, wishes,
} from "/static/search-fields.js";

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
/** The only level that Scout accepts for them is « Obligatoire ». What to do for whoever hoped
 *  for less. */
const ALWAYS = {
  kind: "toujours obligatoire. Cochez aussi les autres types de bien qui vous iraient.",
  price: "toujours obligatoire. Augmentez le maximum si vous pouvez aller au-delà.",
};

/** Without them, the server refuses a search: how to name each one, and whether it is there, from
 *  what is asked for as « Obligatoire ». */
const NEEDED = [
  ["un type de bien", ({ kind }) => kind],
  ["un endroit", ({ cities, radius, trip }) => cities || radius || trip],
  ["un prix maximum", ({ price }) => price?.maximum > 0],
];
const LIST = new Intl.ListFormat("fr");

const WAYS = [
  "Les adresses qui comptent : Scout affiche le temps pour y aller depuis chaque bien. Une " +
    "limite obligatoire suffit à dire où chercher, sans ville ni rayon.",
  "Ces adresses restent sur cet ordinateur. Seul l'IGN, le service public des cartes, les " +
    "voit, sans leur nom. Quand une carte s'affiche, il en voit aussi la zone.",
  "Les temps sont sans bouchons, de cinq en cinq minutes, et sans les transports en commun.",
];

// --- One criterion ------------------------------------------------------------------------

/** Its fields, its level, and what to do when a listing says nothing of it. */
function criterion(spec) {
  const fields = control(spec);
  const level = levels(spec);
  const strict = h("input", { type: "checkbox" });
  const silence =
    h("label", { class: "check small" }, strict, "Écarter si l'annonce n'en dit rien");
  const fixed = spec.key in ALWAYS && h("p", { class: "tag new" }, "Obligatoire");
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
    silence.hidden = level.read() !== "required";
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
  const element = h("details", {}, summary, criteria.map((one) => one.element));
  const unfold = () => { element.open = criteria.some((one) => one.isSet()); };
  return { element, refresh, unfold };
}

/** The question on the left, the answers on the right. */
const part = (title, hint, ...answers) =>
  h("section", { class: "part" },
    h("div", { class: "stack" }, h("h2", {}, title),
      [hint ?? []].flat().map((one) => h("p", { class: "hint" }, one))),
    h("div", { class: "answers" }, answers),
  );

/** The whole search, on the screen and in the shape of `SearchReceived`. `end` is the place
 *  of the buttons that need a saved search. Until it is `named`, its name follows it. */
function searchForm({ specs, offered }, search) {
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
  const hopes = wishes();
  const ways = trips(offered);
  questions.splice(2, 0, part("Vos trajets", WAYS, ways.element)); // next to « Où ? »
  const end = h("div", { class: "row" });
  const element = h("form", { novalidate: true, autocomplete: "off" },
    questions,
    part("Pour affiner",
      "Rien n'est à remplir ici. Un critère obligatoire écarte les annonces qui n'y répondent " +
      "pas, un critère souhaité compte en plus, un critère indifférent ne change rien. Si une " +
      "annonce n'en dit rien, Scout vous la montre, « à vérifier ».",
      [...folded.keys()].map((title) => fold(title, title)),
    ),
    part("Vos souhaits",
      "Ce qu'aucun critère ne dit. Claude les cherche dans chaque annonce : ils comptent en plus " +
      "et n'écartent jamais un bien.",
      hopes.element,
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
    read: () => ({
      name: name.value.trim(),
      active: active.checked,
      wishes: hopes.read(),
      trips: ways.read(),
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
    unfold: () => groups.forEach((one) => one.unfold()), // those where something is set
    settle: () =>
      Promise.all([hopes.settle(), ways.settle(), ...criteria.map((one) => one.fields.settle())]),
    problems: () => [
      ...criteria.map((one) => one.problem()), ...ways.problems(), hopes.problem(),
    ].filter(Boolean),
    /** Writes it there. What is returned is where to go, when the key does not name it. */
    blame(key, text) {
      const trip = /^trip:(\d+)$/.exec(key ?? "");
      if (trip) return ways.blame(Number(trip[1]), text);
      byKey.get(key)?.blame(text);
    },
    trips: ways,
    begun: (key) => byKey.get(key).begun(),
    hoping: () => hopes.begun(),
    lacks() {
      const required = criteria.map((one) => one.read()).filter((one) => one?.level === "required");
      const asked = Object.fromEntries(required.map(({ key, setting }) => [key, setting]));
      asked.trip = ways.requiresOne();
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
  hopes.write(search?.wishes ?? []);
  for (const one of given.get(true) ?? []) byKey.get(one.key).write(one);
  ways.write(search?.trips ?? []);
  form.refresh();
  return form;
}

/** The form of a search that was not made here. The page has no level to show for the kind and
 *  the price: one that is only wished could not be mended. What it `raised` is to be said. */
function formOf(asked, search) {
  const raised = [];
  for (const one of search.criteria.filter(({ key }) => key in ALWAYS)) {
    const { label } = asked.specs.find(({ key }) => key === one.key);
    if (one.level === "wished") raised.push(`« ${label} » : ${ALWAYS[one.key]}`);
    one.level = "required";
  }
  return Object.assign(searchForm(asked, search), { raised });
}

const lines = (texts) =>
  texts.length > 0 && h("ul", { class: "reasons" }, texts.map((one) => h("li", {}, one)));

// --- A sentence --------------------------------------------------------------------------------

const LONGEST = 1000; // characters, as `SentenceReceived`

/** For a new search, the shortest way: the user says it, and Claude fills the form. It comes
 *  first, and nothing is lost by going past it.
 *
 * - `said` is what the form on the screen comes from, if any: the `text`, and what was left aside,
 *   `unclear`;
 * - `mayGo()`, a promise: whether that form may be replaced;
 * - `use(search, said)` replaces it.
 */
function sentence(said, mayGo, use) {
  const field = h("textarea", {
    id: "sentence", value: said?.text, "aria-describedby": "sentence-hint",
  });
  const { element: wrong, blame } = errorLine(field);
  const note = h("p", { class: "hint", id: "sentence-note" },
    "Cette phrase est envoyée à Claude, sur votre abonnement. Rien n'est enregistré avant votre " +
    "accord.");
  const kind = said ? null : "main"; // once the form is filled, the next thing to do is to save
  const sender = button(kind, "Remplir le formulaire", () => attempt(sender, send),
    { "aria-describedby": note.id });
  const waiting = h("p", { class: "text", role: "status" });
  const outcome = h("div", {}, said && result(true, said.unclear));
  let sent = said?.text ?? ""; // what Claude was asked, whether it answers or not
  let known = sent; // what it has read

  async function send() {
    const text = field.value.trim();
    const long = `Votre texte fait ${number(text.length)} caractères. Claude en lit ` +
      `${number(LONGEST)} au plus : raccourcissez-le.`;
    blame(text ? text.length > LONGEST && long : "Écrivez d'abord ce que vous cherchez.");
    if (!text || text.length > LONGEST) return field.focus();
    if (!(await mayGo())) return;
    sent = text;
    fill(outcome);
    fill(waiting, "Claude lit votre phrase. Comptez quelques secondes, une minute au plus. " +
      "Vous pouvez remplir le formulaire vous-même sans attendre.");
    field.readOnly = true;
    try {
      const { search, unclear } =
        await api("/searches/understand", { method: "POST", body: { text } });
      if (!field.isConnected) return; // meanwhile, the user has saved, or opened a file
      const found = [search.criteria, search.trips, search.wishes].some((one) => one.length > 0);
      const agreed = !found || (await mayGo());
      if (!field.isConnected) return;
      if (!agreed) {
        return say("Le formulaire n'a pas changé : la réponse de Claude n'est pas utilisée.");
      }
      known = text;
      if (found) return use(search, { text, unclear });
      fill(outcome, result(false, unclear));
      // Who has gone on to the form stays there.
      if (!document.activeElement.closest("form")) return land(outcome);
      say("Claude n'a rien trouvé à remplir dans votre phrase.");
    } catch (error) {
      if (!field.isConnected) return;
      // Who has gone on to the form is told at the bottom of the window, by `attempt`.
      if (document.activeElement.closest("form")) throw error;
      fill(outcome, failure(error, () => { sender.focus(); attempt(sender, send); }));
      outcome.scrollIntoView({ block: "nearest" });
    } finally {
      fill(waiting);
      field.readOnly = false;
    }
  }
  /** Whether something is written here that Claude has not read: it would be lost in silence. */
  const unread = () => field.isConnected && !["", known].includes(field.value.trim());
  /** Whoever forgets to send it is told. When it was sent in vain, the form is filled by hand. */
  function problem() {
    if (!unread() || field.value.trim() === sent) return null;
    const text = "Claude n'a pas lu cette phrase. Cliquez sur « Remplir le formulaire », ou " +
      "effacez-la.";
    blame(text);
    return { key: field.id, text };
  }

  const element = part("Avec vos mots",
    "Claude remplit le formulaire à votre place, et vous le corrigez. Vous préférez le remplir " +
    "vous-même ? Il est juste en dessous.",
    h("div", { class: "field" },
      h("label", { for: field.id }, "Que cherchez-vous ?"),
      field,
      wrong,
      h("p", { class: "hint", id: "sentence-hint" },
        "Par exemple : « Maison avec 3 chambres à moins de 20 km d'Angers, 300 000 € maximum. Si " +
        "possible un jardin d'au moins 300 m², au calme. »"),
    ),
    h("div", { class: "row" }, sender, waiting, note),
    outcome,
  );
  element.classList.add("sentence");
  return { element, unread, problem };
}

/** What came of a sentence. Then `land` there. */
function result(filled, unclear) {
  const left = unclear.length ? `, ${count(unclear.length, "point")} à revoir` : "";
  const next = filled
    ? "Vérifiez-le ci-dessous, puis enregistrez-le."
    : "Dites par exemple quel bien vous cherchez, où et à quel prix.";
  return notice("info", [
    h("h3", { id: "said", tabindex: -1 },
      filled ? `Le formulaire est rempli${left}` : "Claude n'a rien trouvé à remplir"),
    h("p", {}, next),
    lines(unclear),
  ]);
}

/** The focus goes to the title of what came of it, and all of it is on the screen. */
function land(place) {
  const title = place.querySelector("#said");
  title.focus({ preventScroll: true });
  title.closest(".notice").scrollIntoView({ block: "nearest" });
}

// --- Files -------------------------------------------------------------------------------------

/** The form of the search in this file. What it can't show exactly, it refuses. */
async function readFile(file, asked) {
  try {
    const text = file.size < 500_000 ? await file.text() : "";
    const { id, summary, ...search } = JSON.parse(text); // two that the API adds, and never reads
    const form = formOf(asked, search);
    const known = form.apart.every((one) => one.key === "transaction");
    const readable = form.read().wishes.every((one) => typeof one === "string");
    const shown = same(form.read(), { active: true, ...search });
    if (search.criteria.length && known && readable && shown) return form;
  } catch {} // not even a search
  throw new Refusal(0,
    "Scout ne sait pas lire ce fichier. Choisissez une recherche exportée depuis cette page, " +
    "avec la même version de Scout.");
}

/** Its addresses say where the user works and whom they see: asked before they leave in a file.
 *  A promise of « with », « without », or nothing when the user gives up. */
function mayShare(names) {
  return new Promise((resolve) => {
    const closed = () => {
      dialog.remove();
      resolve(dialog.returnValue);
    };
    const words = { "aria-labelledby": "share-title", "aria-describedby": "share-text" };
    const dialog = h("dialog", { class: "dialog", ...words, onclose: closed },
      h("form", { method: "dialog", class: "stack" },
        h("h2", { id: "share-title" }, "Ce fichier peut contenir vos adresses"),
        h("p", { id: "share-text" }, names.length > 1
          ? `Les adresses de ${LIST.format(names)} seraient écrites dans le fichier. La ` +
            "personne à qui vous le donnez les lirait."
          : `L'adresse de ${names[0]} serait écrite dans le fichier. La personne à qui vous le ` +
            "donnez la lirait."),
        h("div", { class: "row" },
          h("button", { class: "button main", value: "without" }, "Exporter sans les adresses"),
          h("button", { class: "button", value: "with" }, "Exporter avec les adresses"),
          h("button", { class: "button", value: "", autofocus: true }, "Annuler"),
        ),
      ),
    );
    document.body.append(dialog);
    dialog.showModal();
  });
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
  if (!target?.closest(".part")) return;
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
  const [specs, offered, searches] =
    await Promise.all([api("/criteria"), api("/trips"), api("/searches")]);
  const id = asked("id");
  const found = searches.find((one) => String(one.id) === id);
  const current = id === "new" ? null : (found ?? searches[0] ?? null);
  const form = searchForm({ specs, offered }, current);
  draw(main, { specs, offered, searches, current, form, saved: form.read() });
  reveal(location.hash.slice(1));
  if (id && id !== "new" && !found) say("Cette recherche n'existe plus.", { alert: true });
}

/** `page` is what is on the screen: every criterion, what is `offered` for a trip, the searches, the current one or null
 *  when it is new, its form, what Scout holds of it (`saved`), and the `file` or the sentence
 *  (`said`) that it came from. */
function draw(main, page) {
  const { specs, form } = page;
  const given = form.read(); // before the user touches it
  const phrase = page.current || page.file ? null : sentence(page.said, mayGo, use);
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
  let agreed = 0; // the turn when the user let go of what they had typed

  /** The names of what is not saved yet. What is only begun is not saved either. */
  function changes(before = page.saved) {
    const after = form.read();
    const differs = ({ key }) =>
      form.begun(key) ||
      !same(...[before, after].map(({ criteria }) => criteria.find((one) => one.key === key)));
    return [
      before.name !== after.name && "Nom",
      before.active !== after.active && (after.active ? "Recherche active" : "Recherche arrêtée"),
      ...specs.filter(differs).map((spec) => spec.label),
      (form.trips.begun() || !same(before.trips ?? [], after.trips)) && "Trajets",
      (form.hoping() || !same(before.wishes ?? [], after.wishes)) && "Souhaits",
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
      file && notice("info", [
        h("p", {}, `Voici « ${file} ». Vérifiez cette recherche, puis enregistrez-la.`),
        lines(form.raised),
      ]),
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
    const placed = problems.map(({ key, text }) => ({ key: form.blame(key, text) ?? key, text }));
    const found = placed.map(({ key, text }) => {
      const go = (event) => { event.preventDefault(); reveal(key, { mend: true }); };
      return h("li", {}, key ? h("a", { href: `#${key}`, onclick: go }, text) : text);
    });
    const title = h("h2", { tabindex: -1 }, `${count(problems.length, "chose")} à corriger`);
    const box = notice("alert", [title, h("ul", { class: "reasons" }, found)]);
    box.removeAttribute("role"); // the focus goes there, and it would be said twice
    fill(complaints, box);
    title.focus();
  }

  /** False when what is typed can't be sent, once it is said. */
  async function ready() {
    await form.settle().catch(() => null); // no answer: the text stays, and is a problem
    const problems = [phrase?.problem(), ...form.problems()].filter(Boolean);
    if (problems.length) complain(problems);
    return !problems.length;
  }

  /** Whether what the user has put in the form may go. Said once, until they add to it. */
  async function mayGo() {
    const why = "Claude va remplir tout le formulaire. Ce que vous y avez mis sera perdu.";
    const theirs = turn !== agreed && changes(given).length > 0;
    if (theirs && !(await confirmed("Remplacer votre saisie ?", why, "Remplacer"))) return false;
    agreed = turn;
    return true;
  }

  /** What Claude understood of a sentence takes the place of this form. Nothing is saved. */
  function use(search, said) {
    const next = formOf(page, search);
    next.named = false; // Scout proposes a name, as for any new search
    next.refresh();
    next.unfold();
    const unclear = [...said.unclear, ...next.raised];
    draw(main, { ...page, form: next, said: { ...said, unclear } });
    land(main);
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
    if (page.current) phrase?.element.remove(); // from now on, it is changed where it is
    fill(complaints);
    form.trips.saved();
    form.refresh();
    introduce();
    refresh();
  }

  async function save() {
    if (!(await ready())) return;
    const { current, searches: list } = page;
    const [method, address] = current ? ["PUT", `/searches/${current.id}`] : ["POST", "/searches"];
    const wanted = form.read();
    const left = form.trips.left(); // their address could not be asked for
    if (current && !changes().length) return say("Tout est déjà enregistré.");
    if (current && !(await mayReplace(current))) return;
    try {
      const { search, control } = await api(address, { method, body: wanted });
      const all = current ? list.with(list.indexOf(current), search) : [...list, search];
      form.named = true;
      hold({ current: search, searches: all, saved: wanted, file: null });
      history.replaceState(null, "", path("/recherche", { id: all.length > 1 ? search.id : null }));
      if (left.length) {
        const names = LIST.format(left.map((one) => `« ${one} »`));
        say(`C'est enregistré, sans ${names} : l'adresse reste à choisir.`, { alert: true });
      }
      if (changes().length) return; // typed since: the pill says so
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
      const run = [" Pour qu'il cherche, tapez ", h("code", {}, "scout start"), " dans un terminal."];
      if (!alive) return show("Scout est arrêté.", run);
      const answer = (await answerTo(control)) ?? "Scout est occupé, il en tiendra compte bientôt.";
      const { status, lacks, looked } = await api("/status");
      const isFirst = status === "running" && !lacks && !looked;
      if (!show(answer, isFirst && " La première fois, comptez quelques minutes.")) return;
      const news = path("/", { search: page.searches.length > 1 ? page.current.id : null });
      const goOn = isFirst && link("/bienvenue", "Continuer les premiers pas");
      fill(after, link(news, "Voir les nouveautés"), goOn);
    } catch {
      show(); // it is saved, and the top bar says that the dashboard no longer answers
    }
  }

  async function write() {
    if (!(await ready())) return;
    const search = form.read();
    const names = search.trips.map((one) => `« ${one.name} »`);
    const how = names.length ? await mayShare(names) : "with";
    if (how) download(how === "with" ? search : { ...search, trips: [] });
  }

  async function load() {
    const [file] = picker.files;
    picker.value = ""; // the same file, chosen again, is a change too
    const read = await readFile(file, page);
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
  unsaved = () => changes().length > 0 || Boolean(phrase?.unread());
  const { style } = document.documentElement;
  new ResizeObserver(() => { // the pill grows with what it says
    const comes = bar.offsetHeight > 0 && !parseFloat(style.getPropertyValue("--save"));
    style.setProperty("--save", `${bar.offsetHeight}px`);
    // It must not hide the field that has just called it.
    const field = document.activeElement;
    if (comes && field.matches("form :focus-visible, #said")) {
      (field.closest(".notice") ?? field).scrollIntoView({ block: "nearest" });
    }
  }).observe(bar);
  fill(main, head, phrase?.element, complaints, form.element);
  hold({});
}

start(render);
