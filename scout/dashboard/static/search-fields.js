/** The fields of « Ma recherche », and how to name or compare what they hold.
 *
 * `control(criterion)` is the one for its setting, among the eleven of `CriterionForm`:
 * - `element`, what the form shows. An « input » event leaves it whenever the user changes it;
 * - `read()`, the setting in the shape that the API expects, or null when nothing is given;
 * - `write(setting)`, which fills the fields;
 * - `problem(end)`, `{ text, inputs }` when what is written can't be sent as it is, else null.
 *   At the `end`, what was only begun is a problem too;
 * - `words()`, the setting in a few words, and `names()`, what is chosen in a list;
 * - `settle()`, a promise: a town typed in full counts as chosen, even without a click;
 * - `hint`, for those whose name does not say enough.
 *
 * `wishes()` and `trips(offered)` are the two things that are not criteria.
 */

import {
  api, attempt, button, count, errorLine, fill, h, icon, path, say, suggest, teller,
} from "/static/base.js";

export const tell = teller();

export function control(criterion) {
  const { key, setting } = criterion;
  const spare = { problem: () => null, settle: async () => {}, hint: HINTS[key] ?? HINTS[setting] };
  return { ...spare, ...CONTROLS[setting](criterion) };
}

const HINTS = {
  none_of: "Cochez ce que vous ne voulez pas.",
  sale_forms:
    "Cochez ce que vous ne voulez pas. En viager, le vendeur reçoit une rente et reste souvent " +
    "dans les lieux. En nue-propriété, vous n'aurez l'usage du bien que plus tard. En résidence " +
    "gérée, une société le loue à votre place.",
  worst_class: "La moins bonne classe que vous acceptez.",
  words: "Dans le titre ou la description. Séparez-les par une virgule.",
  price_margin: "Pour voir aussi les biens un peu au-dessus de votre prix maximum.",
  price_drop: "Depuis que Scout suit l'annonce.",
  garden: "La surface est facultative.",
  parking: "Le nombre est facultatif.",
  age: "Depuis combien de temps l'annonce est en ligne.",
};

const CONTROLS = {
  between,
  present: between, // its level says it all, except for a garden, which may have to be large
  one_of: among,
  none_of: among,
  worst_class: worstClass,
  wanted_or_refused: wantedOrRefused,
  floor_range: floorRange,
  from_floor: fromFloor,
  communes,
  within: around,
  words,
};

// --- French wording --------------------------------------------------------------------

export const capital = (text) => text.charAt(0).toUpperCase() + text.slice(1);
const CONTRACTED = { "à Le": "au", "à Les": "aux", "de Le": "du", "de Les": "des" };

/** « à Nantes », « au Mans », « de Nantes », « d'Angers », « des Sables-d'Olonne ». */
function joined(word, place) {
  const [article, ...rest] = place.split(" ");
  const both = CONTRACTED[`${word} ${article}`];
  if (both) return `${both} ${rest.join(" ")}`;
  return word === "de" && /^[aeiouy]/.test(bare(place)) ? `d'${place}` : `${word} ${place}`;
}

/** Without case, accents nor signs: « Saint-Étienne » is « saintetienne ». */
export const bare = (text) =>
  text.normalize("NFD").replace(/[^a-z0-9]/gi, "").toLowerCase();

/** The name of a search: « Maison près de Nantes ». `kinds` and `towns` are names, `center`
 *  the place in the middle of the circle. */
export function searchName(kinds, towns, center) {
  const [town, ...others] = towns;
  const more = others.length > 1 ? `${others.length} autres communes` : others[0];
  const near = center && `près ${joined("de", center.replace(/^.*\b\d{5} /, ""))}`; // no street
  const where = near || [town && joined("à", town), more].filter(Boolean).join(" et ");
  if (!kinds.length && !where) return "Ma recherche";
  const either = [kinds.slice(0, -1).join(", "), ...kinds.slice(-1)].filter(Boolean).join(" ou ");
  return capital([either || "recherche", where].filter(Boolean).join(" ")).slice(0, 80);
}

/** What a value says, whatever the order it says it in. Nothing, « no » and « » are the same. */
function essence(value) {
  if (typeof value === "string") return value.trim();
  if (value === null || typeof value !== "object") return value ?? null;
  const text = (one) => JSON.stringify(one);
  if (Array.isArray(value)) return value.map(essence).sort((a, b) => (text(a) < text(b) ? -1 : 1));
  const said = Object.entries(value).map(([key, one]) => [key, essence(one)]);
  const kept = said.filter(([, one]) => isGiven(one));
  return Object.fromEntries(kept.sort(([a], [b]) => (a < b ? -1 : 1)));
}

/** Whether two searches, or two criteria, ask for the same. */
export const same = (one, other) =>
  JSON.stringify(essence(one)) === JSON.stringify(essence(other));

// --- Numbers ------------------------------------------------------------------------------

/** « 350 000 », « 92,5 », and « 1950 » in one piece, for it may be a year. */
function shown(value) {
  const [whole, decimals] = String(value).split(".");
  const grouped = whole.length > 4 ? whole.replace(/\B(?=(\d{3})+$)/g, "\u202f") : whole;
  return decimals ? `${grouped},${decimals}` : grouped;
}

/** The number in « 350 000 », « 350.000 € » or « 92,5 ». Null for nothing, NaN for the rest. */
function understood(text) {
  const plain = text.replace(/[\s€]/g, "").replace(/\.(?=\d{3}(\D|$))/g, "").replace(",", ".");
  if (!plain) return null;
  return /^\d+(\.\d+)?$/.test(plain) ? Number(plain) : NaN;
}

/** A number and its unit. `whole` is for floors. `named` false: only a screen
 *  reader says its name. */
function amount(name, unit = "", { whole = false, named = true } = {}) {
  const input = h("input", {
    inputmode: whole ? "numeric" : "decimal",
    maxlength: 12,
    autocomplete: "off",
    onchange: () => read() && write(read()), // « 350000 » becomes « 350 000 »
  });
  const read = () => {
    const value = understood(input.value.replace(unit, ""));
    return whole && value !== null && !Number.isInteger(value) ? NaN : value;
  };
  const write = (value) => {
    input.value = typeof value === "number" ? shown(value) : (value ?? "");
  };
  const label = h("span", { class: !named && "hidden-text" }, name);
  const element = h("label", { class: "unit" }, label, input, unit);
  return { element, input, whole, read, write };
}

/** « 90 m² », « 4 », « 1 place ». */
const measured = (value, unit) =>
  unit ? `${shown(value)}\u00a0${value < 2 ? unit.replace(/s$/, "") : unit}` : shown(value);

function unreadable(...amounts) {
  const wrong = amounts.filter((one) => Number.isNaN(one.read()));
  if (!wrong.length) return null;
  const text = wrong[0].whole ? "indiquez un nombre entier." : "indiquez un nombre.";
  return { text, inputs: wrong.map((one) => one.input) };
}

const isGiven = (value) => value !== null && value !== false && value.length !== 0;

/** The setting, or null when it asks for nothing. */
const given = (setting) => (Object.values(setting).some(isGiven) ? setting : null);

/** A minimum, a maximum, both or none: the `bounds` of the criterion. */
function between({ bounds, unit }, options) {
  const names = { minimum: "Minimum", maximum: "Maximum" };
  const ends = bounds.map((bound) => amount(names[bound], unit, options));
  const all = () => Object.fromEntries(bounds.map((bound, index) => [bound, ends[index].read()]));
  return {
    element: ends.length > 0 && h("div", { class: "row" }, ends.map((one) => one.element)),
    read: () => given(all()),
    write: (setting) => bounds.forEach((bound, index) => ends[index].write(setting[bound])),
    problem() {
      const { minimum = null, maximum = null } = all();
      const crossed = minimum !== null && maximum !== null && minimum > maximum;
      const inputs = ends.map((one) => one.input);
      const mixed = crossed ? { text: "le minimum dépasse le maximum.", inputs } : null;
      return unreadable(...ends) ?? mixed;
    },
    words() {
      const { minimum = null, maximum = null } = all();
      if (minimum === null) return maximum === null ? "" : `${measured(maximum, unit)} maximum`;
      if (maximum === null) return `${measured(minimum, unit)} minimum`;
      return `${shown(minimum)} à ${measured(maximum, unit)}`;
    },
  };
}

function floorRange() {
  const floors = between({ bounds: ["minimum", "maximum"], unit: "" }, { whole: true });
  const labels = { not_ground_floor: "pas de rez-de-chaussée", top_floor: "dernier étage" };
  const names = Object.keys(labels);
  const others = ticks(names.map((value) => ({ value, label: labels[value] })));
  const ticked = () => names.map((name) => [name, others.read().includes(name)]);
  return {
    element: h("div", { class: "stack" }, floors.element, others.element),
    read: () => given({ ...floors.read(), ...Object.fromEntries(ticked()) }),
    write(setting) {
      floors.write(setting);
      others.write(names.filter((name) => setting[name] === true));
    },
    problem: floors.problem,
    words: () => [floors.words(), ...others.names()].filter(Boolean).join(", "),
  };
}

function fromFloor() {
  const floor = amount("À partir de l'étage", "", { whole: true });
  return {
    element: floor.element,
    read: () => given({ floor: floor.read() }),
    write: (setting) => floor.write(setting.floor),
    problem: () => unreadable(floor),
    words: () => `à partir de l'étage ${shown(floor.read())}`,
  };
}

// --- Choices ----------------------------------------------------------------------------------

const LEVELS = { ignored: "Indifférent", wished: "Souhaité", required: "Obligatoire" };

/** How much a criterion counts. All of them start with the first level. `usual` is the one that
 *  makes sense as soon as a value is given: a place or a limit is meant, a taste is not. */
export function levels({ key, setting }) {
  const taste = /^(one_of|wanted_or_refused)$/.test(setting) && key !== "kind";
  const boxes = Object.keys(LEVELS).map((value) =>
    h("input", { type: "radio", name: `level-${key}`, value, checked: value === "ignored" }),
  );
  const read = () => boxes.find((box) => box.checked)?.value;
  return {
    boxes,
    usual: taste || key === "price_margin" ? "wished" : "required",
    element: h("div", { class: "levels", role: "radiogroup", "aria-label": "Niveau" },
      boxes.map((box) => h("label", { data: { level: box.value } }, box, LEVELS[box.value])),
    ),
    read,
    write: (level) => boxes.forEach((box) => { box.checked = box.value === level; }),
    words: () => LEVELS[read()],
  };
}

/** Boxes to tick. With a `name`, only one of them. `face` draws what is beside the box. */
function ticks(options, name = null, face = (option) => capital(option.label)) {
  const type = name ? "radio" : "checkbox";
  const boxes = options.map(({ value }) => h("input", { type, name, value }));
  const chosen = () => options.filter((_, index) => boxes[index].checked);
  return {
    element: h("div", { class: "choices" },
      options.map((option, index) => h("label", {}, boxes[index], face(option))),
    ),
    read: () => chosen().map((option) => option.value),
    names: () => chosen().map((option) => option.label),
    write: (values) => boxes.forEach((box) => { box.checked = values.includes(box.value); }),
  };
}

function among({ options }) {
  const boxes = ticks(options);
  return {
    element: boxes.element,
    read: () => given({ values: boxes.read() }),
    write: ({ values }) => boxes.write(values),
    names: boxes.names,
    words: () => boxes.names().join(", "),
  };
}

/** A click on D lights A, B, C and D: all those that will do. */
function worstClass({ key, options }) {
  const official = (letter) => h("span", { class: "dpe", data: { class: letter } }, letter);
  const face = ({ label }) => (key === "energy_class" ? official(label) : label);
  const letters = ticks(options, `${key}-worst`, face);
  letters.element.classList.add("grades");
  return {
    element: letters.element,
    read: () => given({ worst: letters.read()[0] ?? null }),
    write: ({ worst }) => letters.write([worst]),
    words: () => `${letters.read()[0]} ou mieux`,
  };
}

function wantedOrRefused({ key }) {
  const names = [{ value: "true", label: "oui" }, { value: "false", label: "non" }];
  const answers = ticks(names, `${key}-wanted`);
  return {
    element: answers.element,
    read: () => (answers.read().length ? { wanted: answers.read()[0] === "true" } : null),
    write: ({ wanted }) => answers.write([JSON.stringify(wanted)]),
    words: () => answers.names()[0],
  };
}

/** Free words, one after the other. No button to add them: nothing can be left behind. */
function words() {
  const field = (name, example) => {
    const input = h("input", { autocomplete: "off", placeholder: example, maxlength: 500 });
    const list = () => input.value.split(/[,;]/).map((one) => one.trim()).filter(Boolean);
    const element = h("label", { class: "field" }, h("span", {}, name), input);
    return { element, list, write: (all) => { input.value = all.join(", "); } };
  };
  const wanted = field("À trouver dans l'annonce", "véranda, plain-pied");
  const unwanted = field("À ne pas y trouver", "lotissement");
  return {
    element: h("div", { class: "stack" }, wanted.element, unwanted.element),
    read: () => given({ required: wanted.list(), forbidden: unwanted.list() }),
    write({ required = [], forbidden = [] }) {
      wanted.write(required);
      unwanted.write(forbidden);
    },
    words: () => [...wanted.list(), ...unwanted.list().map((one) => `pas « ${one} »`)].join(", "),
  };
}

// --- What is added to a list ----------------------------------------------------------------

/** What was added, each with its way out: `remove(index)`. The focus, if it was on one of them,
 *  stays at the same place, and goes to `next` once there is nothing left. */
function chips(name, remove, next) {
  const list = h("ul", { class: "chips", hidden: true });
  function show(all) {
    const at = [...list.children].findIndex((item) => item.contains(document.activeElement));
    fill(list, all.map((one, index) => {
      const about = { type: "button", "aria-label": `Retirer ${name(one)}` };
      const button = h("button", { ...about, onclick: () => remove(index) }, icon("remove"));
      return h("li", { tabindex: -1 }, h("span", {}, name(one)), button);
    }));
    list.hidden = !all.length;
    const buttons = list.querySelectorAll("button");
    if (at >= 0) (buttons[at] ?? buttons[at - 1] ?? next).focus();
  }
  return { list, show };
}

const MOST_WISHES = 20; // as `SearchReceived`, which also takes 300 characters for each
const NO_ROOM = `${MOST_WISHES} souhaits au plus. Retirez-en un, ou effacez ce texte.`;

/** What no criterion says, in the words of the user, each thing once.
 *
 * « lumineux, au calme » makes two wishes: a comma parts them, except in a number. Whoever types
 * one and goes on believes that it is done: `settle()` adds it before the search is saved. What
 * has no room left stays in the field, and is a problem.
 */
export function wishes() {
  let kept = [];
  const alike = (wish) => bare(wish) || wish; // « Au calme » is « au calme »
  const input = h("input", {
    id: "wish", maxlength: 300, autocomplete: "off", placeholder: "lumineux, pas de lotissement",
  });
  const { element: wrong, blame } = errorLine(input);
  const says = (text) => /[\p{L}\d]/u.test(text); // a comma alone does not
  const typed = () => input.value.split(/[,;](?!\d)/).map((one) => one.trim()).filter(says);
  const adder = button(null, "Ajouter", () => {
    add();
    input.focus();
  });
  const { list, show } = chips((wish) => wish, remove, input);
  const element = h("div", { id: "wishes", class: "stack" },
    h("div", { class: "fields field" },
      h("label", { for: input.id }, "Ajouter un souhait"),
      h("div", { class: "row" }, input, adder),
      wrong,
    ),
    list,
  );
  const changed = () => element.dispatchEvent(new Event("input", { bubbles: true }));

  function add() {
    const before = kept.length;
    const left = [];
    for (const wish of typed()) {
      const known = kept.some((one) => alike(one) === alike(wish));
      if (known) say(`« ${wish} » est déjà dans la liste.`);
      else if (kept.length < MOST_WISHES) kept = [...kept, wish];
      else left.push(wish);
    }
    input.value = left.join(", ");
    const added = kept.length - before;
    if (added) show(kept);
    const told = added > 0 && `${count(added, "souhait ajouté", "souhaits ajoutés")}. `;
    tell([told, problem() && NO_ROOM]);
    changed();
  }
  function remove(index) {
    kept = kept.filter((_, one) => one !== index);
    show(kept);
    blame(null);
    changed();
  }
  /** Once settled, what is left in the field has no room. */
  function problem() {
    if (!typed().length) return null;
    blame(NO_ROOM);
    return { key: element.id, text: `« Souhaits » : ${NO_ROOM}` };
  }
  input.addEventListener("keydown", (event) => {
    if (event.key !== "Enter" || event.isComposing) return;
    event.preventDefault(); // it never sends the form
    add();
  });
  return {
    element,
    settle: () => typed().length && add(),
    problem,
    begun: () => typed().length > 0,
    read: () => kept,
    write(all) {
      kept = all.slice(0, MOST_WISHES);
      input.value = all.slice(MOST_WISHES).join(", ");
      show(kept);
    },
  };
}

// --- Places -------------------------------------------------------------------------------------

let finders = 0;
const placeName = ({ label, name, postcode }) =>
  label ?? (postcode ? `${name} (${postcode})` : name);

/** Places, each with its way out, and a field that finds towns by their name or postcode.
 *
 * Whoever types « Nantes » and goes on believes that it is done. So it is, when only one
 * town has that name. Otherwise the text stays there and is a problem: what is seen on the
 * screen must not be forgotten in silence.
 *
 * `keep` is what to remember of a place. `only`: a single one, which may be an address.
 */
function places(label, keep, { only = false } = {}) {
  let chosen = [];
  const find = (text) => api(path("/towns", { text }));
  const placeholder = only ? "Ville ou adresse" : "Nom ou code postal";
  const input = h("input", { "aria-label": label, placeholder, maxlength: 100 });
  const orAddress = " Pour une adresse, cliquez sur « Chercher l'adresse ».";
  const none = `Aucune ville à ce nom.${only ? orAddress : ""}`;
  const field = suggest(input, { find, label: (one) => one.label, choose, none });
  const warning = h("p", { class: "hint", id: `address-${(finders += 1)}` },
    "Les villes se proposent pendant la frappe. Une adresse n'est cherchée que si vous " +
    "cliquez : elle est alors envoyée à l'IGN, le service public des cartes.");
  let lost = null; // the text whose address could not be asked for
  const look = h("button", {
    class: "button",
    type: "button",
    "aria-describedby": warning.id,
    onmousedown: (event) => event.preventDefault(), // the field keeps the focus
    onclick: () => attempt(look, findAddress),
  }, "Chercher l'adresse");
  const finder = h("div", { class: "finder row" }, field.element, only && [look, warning]);
  const { list, show } = chips(placeName, remove, input);
  const element = h("div", { class: "places stack" }, finder, list);
  const left = () => input.value.trim();
  const changed = () => element.dispatchEvent(new Event("input", { bubbles: true }));

  function write(all) {
    chosen = all.map(keep);
    finder.hidden = only && chosen.length > 0; // first: the focus may go back there
    show(chosen);
  }
  function choose(found) {
    const here = element.contains(document.activeElement);
    const known = chosen.some((one) => one.insee === found.insee);
    if (!known) write([...chosen, found]);
    if (only && here) list.firstElementChild.focus(); // the field has just gone
    else tell(`${placeName(keep(found))}, ${known ? "déjà choisie" : "ajoutée"}`);
    changed();
  }
  function remove(index) {
    write(chosen.filter((_, one) => one !== index));
    changed();
  }
  async function findAddress() {
    const text = left();
    let found = [];
    try {
      if (text.length >= 3) found = await api(path("/addresses", { text }));
    } catch (error) {
      lost = text;
      throw error;
    }
    lost = null;
    input.focus();
    if (found.length) field.propose(found);
    else say("Aucune adresse trouvée. Écrivez le numéro, la rue et la ville.", { alert: true });
  }
  async function settle() {
    const text = left();
    if (!text) return;
    const found = await find(text);
    const exact = found.filter((one) => bare(one.name) === bare(text));
    const sure = /^\d{5}$/.test(text) ? found : exact;
    if (sure.length !== 1 || left() !== text) return;
    input.value = "";
    choose(sure[0]);
  }
  input.addEventListener("change", async (event) => {
    event.stopPropagation(); // to be judged once settled
    await settle().catch(() => null); // no answer: the text stays, and saving asks again
    if (!left() || finder.contains(document.activeElement)) return;
    element.dispatchEvent(new Event("change", { bubbles: true }));
  });
  return {
    element,
    input,
    settle,
    /** The address of this very text was asked for in vain: not the fault of the user. */
    stranded: () => left() !== "" && left() === lost,
    read: () => chosen,
    write,
    problem() {
      const text = `choisissez une proposition pour « ${left()} », ou effacez ce texte.`;
      return left() ? { text, inputs: [input] } : null;
    },
  };
}

function communes() {
  const towns = places("Ajouter une ville", ({ insee, name, postcode }) =>
    ({ insee: String(insee), name: String(name), postcode: String(postcode) }));
  const names = () => towns.read().map((town) => town.name);
  return {
    ...towns,
    read: () => given({ communes: towns.read() }),
    write: (setting) => towns.write(setting.communes),
    names,
    words: () => names().join(", "),
  };
}

const keepPlace = ({ name, label, latitude, longitude, insee }) => ({
  label: String(name ?? label), latitude: Number(latitude), longitude: Number(longitude),
  insee: insee && String(insee), // of the town that holds it, when it is known
});

/** So many kilometres around a place. */
function around({ unit }) {
  const far = amount("Distance", unit, { named: false });
  const place = places("Ville ou adresse au centre du rayon", keepPlace, { only: true });
  const there = () => place.read()[0];
  // Written once the place is known, to be changed: before, it would look like an answer. It goes
  // with the place, unless the user has changed it.
  const usual = 15;
  let known = false;
  place.element.addEventListener("input", () => {
    const before = known;
    known = Boolean(there());
    if (known && far.read() === null) far.write(usual);
    if (before && !known && far.read() === usual) far.write(null);
  });
  return {
    element: h("div", { class: "around row" }, far.element, "autour de", place.element),
    settle: place.settle,
    read: () => (there() ? { kilometers: far.read(), center: there() } : null),
    write({ kilometers, center }) {
      far.write(kilometers);
      place.write([center]);
      known = true;
    },
    problem(end) {
      const wrong = place.problem() ?? unreadable(far);
      if (wrong || Boolean(there()) === (far.read() !== null)) return wrong;
      if (there()) return { text: "indiquez une valeur.", inputs: [far.input] };
      const text = "choisissez la ville ou l'adresse au centre, ou effacez cette distance.";
      return end ? { text, inputs: [place.input] } : null;
    },
    names: () => place.read().map((one) => one.label),
    words: () => `${measured(far.read(), unit)} autour ${joined("de", there().label)}`,
  };
}

// --- Trips ----------------------------------------------------------------------------------

const PROPOSED = ["Travail", "Famille"];

/** The places that count, each with the time that it may take to come to it. `offered` is a
 *  `TripsForm`.
 *
 * A trip that is taken away leaves its place to a line that brings it back, until the search is
 * saved. One whose address the service could not give does not hold up the rest: the search is
 * saved without it, `left()` names it, and it stays here.
 */
export function trips({ most, minutes, by }) {
  let items = []; // in the order of the screen, those taken away included
  let made = 0;
  let sent = []; // those of the last `read()`: the server numbers its complaints by it
  const list = h("div", { class: "trips", hidden: true });
  const adder = button(null, [icon("add"), "Ajouter une adresse"], add);
  const more = h("div", { class: "row more" }, adder);
  const full = h("p", { class: "hint" },
    `${most} adresses au plus. Retirez-en une pour en ajouter une autre.`);
  const all = h("p", { class: "hint" },
    "Avec plusieurs limites obligatoires, Scout cherche là où elles sont toutes tenues.");
  const element = h("div", { id: "trips", class: "stack" }, list, all, more, full);
  const changed = () => element.dispatchEvent(new Event("input", { bubbles: true }));

  const live = () => items.filter((item) => !item.gone);
  const named = (item) => item.name.value.trim();
  const called = (item) => named(item) || `Adresse ${live().indexOf(item) + 1}`;
  const there = (item) => item.place.read()[0];

  function trip(saved) {
    const id = `trip-${(made += 1)}`;
    const name = h("input", { maxlength: 40, autocomplete: "off", placeholder: "École" });
    const place = places("Adresse", keepPlace, { only: true });
    const how = h("div", { class: "levels", role: "radiogroup", "aria-label": "Moyen de transport" },
      by.map(({ value, label }) => h("label", {},
        h("input", { type: "radio", name: `${id}-by`, value, checked: value === "car" }), label)),
    );
    const limit = h("select", {},
      h("option", { value: "" }, "Seulement l'afficher"),
      minutes.map(({ value, label }) => h("option", { value }, `${label} au plus`)),
    );
    const level = levels({ key: id, setting: "within" });
    const strict = h("input", { type: "checkbox" });
    const silence =
      h("label", { class: "check small" }, strict, "Écarter si l'annonce n'en dit rien");
    const side = h("div", { class: "side stack" }, level.element, silence);
    const legend = h("legend", { tabindex: -1 });
    const trouble = h("p", { class: "error", id: `${id}-error`, hidden: true });
    const remover = h("button", { class: "button small", type: "button" }, "Retirer");
    const box = h("fieldset", { id, class: "criterion trip", "aria-describedby": trouble.id },
      legend,
      h("div", { class: "fields stack" },
        h("label", { class: "field" }, h("span", {}, "Nom"), name),
        h("div", { class: "field" }, h("span", { "aria-hidden": "true" }, "Adresse"),
          place.element),
        how,
        h("label", { class: "field" }, h("span", {}, "Temps à ne pas dépasser"), limit),
        trouble,
      ),
      side,
      h("div", { class: "away row" }, remover), // after the level, when all is on one column
    );
    const said = h("p");
    const undo = button("small", "", () => putBack(item));
    const card = h("div", { class: "gone", tabindex: -1, hidden: true }, said, undo);
    const item = {
      id, name, place, how, limit, level, strict, silence, side, legend, trouble, remover, box,
      card, said, undo, isNew: !saved, gone: false, wanted: level.usual,
      element: h("div", {}, box, card),
    };
    remover.addEventListener("click", () => takeAway(item));
    if (saved) {
      name.value = saved.name;
      place.write([saved.to]);
      for (const box of how.querySelectorAll("input")) box.checked = box.value === (saved.by ?? "car");
      limit.value = saved.minutes ?? "";
      level.write(saved.level ?? "ignored");
      strict.checked = saved.strict ?? false;
      if (level.read() !== "ignored") item.wanted = level.read();
    }
    return item;
  }

  function show() {
    const shown = live();
    for (const item of shown) {
      fill(item.legend, called(item));
      item.remover.setAttribute("aria-label", `Retirer « ${called(item)} »`);
      item.side.hidden = !item.limit.value && item.level.read() === "ignored";
      item.silence.hidden = item.level.read() !== "required";
    }
    list.hidden = !items.length;
    more.hidden = shown.length >= most;
    full.hidden = shown.length < most;
    all.hidden = shown.filter((item) => item.level.read() === "required").length < 2;
  }

  function add() {
    const item = trip();
    const taken = new Set(live().map((one) => named(one).toLowerCase()));
    item.name.value = PROPOSED.find((one) => !taken.has(one.toLowerCase())) ?? "";
    items.push(item);
    list.append(item.element);
    changed();
    tell(`Adresse ajoutée, ${live().length} sur ${most}`);
    item.name.focus();
    item.name.select();
  }

  function takeAway(item) {
    const name = called(item);
    item.gone = true;
    item.box.hidden = true;
    item.card.hidden = false;
    fill(item.said, `« ${name} » est retiré.`);
    fill(item.undo, "Annuler",
      h("span", { class: "hidden-text" }, ` le retrait de « ${name} »`));
    changed();
    tell(`« ${name} » est retiré.`);
    item.card.focus(); // not the button: a second press would undo
  }

  function putBack(item) {
    if (live().length >= most) {
      return say(`${most} adresses au plus. Retirez-en une autre d'abord.`, { alert: true });
    }
    item.gone = false;
    item.box.hidden = false;
    item.card.hidden = true;
    changed();
    tell(`« ${called(item)} » est remis.`);
    item.legend.focus();
  }

  const given = (item) => ({
    name: named(item),
    to: there(item),
    by: item.how.querySelector(":checked").value,
    minutes: item.limit.value ? Number(item.limit.value) : null,
    level: item.level.read(),
    strict: item.strict.checked,
  });

  function blame(item, text, inputs = []) {
    item.trouble.hidden = !text;
    fill(item.trouble, text && capital(text));
    for (const input of item.box.querySelectorAll("input, select")) {
      const wrong = inputs.includes(input);
      input.ariaInvalid = wrong ? "true" : null;
      if (wrong) input.setAttribute("aria-describedby", item.trouble.id);
      else input.removeAttribute("aria-describedby");
    }
  }

  const isTwice = (item) => live()
    .filter((one) => named(one).toLowerCase() === named(item).toLowerCase()).length > 1;
  const TWICE = "deux trajets portent ce nom. Donnez-leur des noms différents.";

  /** What stops this trip from being sent, or null. */
  function wrong(item) {
    const typed = item.place.problem();
    if (typed) return item.isNew && item.place.stranded() ? null : typed;
    if (!named(item)) {
      const text = "donnez un nom à ce trajet, par exemple « Travail ».";
      return { text, inputs: [item.name] };
    }
    if (isTwice(item)) return { text: TWICE, inputs: [item.name] };
    if (!there(item)) {
      return { text: "indiquez l'adresse, ou retirez ce trajet.", inputs: [item.place.input] };
    }
    if (!item.limit.value && item.level.read() !== "ignored") {
      const text = "indiquez le temps à ne pas dépasser, ou choisissez « Indifférent ».";
      return { text, inputs: [item.limit] };
    }
    return null;
  }

  element.addEventListener("input", ({ target }) => {
    const item = items.find((one) => one.box.contains(target));
    if (item) {
      // As for a criterion: a limit makes it count, and « Seulement l'afficher » frees it.
      if (item.level.boxes.includes(target)) {
        if (target.value !== "ignored") item.wanted = target.value;
      } else if (target === item.limit) {
        const level = item.limit.value ? item.wanted : "ignored";
        const isNews = item.limit.value && item.level.read() === "ignored";
        if (isNews || !item.limit.value) item.level.write(level);
        if (isNews) tell(`${called(item)} : ${item.level.words()}`);
      }
      blame(item, null);
    }
    show();
  });
  element.addEventListener("change", ({ target }) => {
    const item = items.find((one) => one.name === target);
    if (item && named(item) && isTwice(item)) {
      blame(item, TWICE, [item.name]);
      tell(`« ${called(item)} » : ${TWICE}`);
    }
  });
  show();

  return {
    element,
    read() {
      sent = live().filter(there);
      return sent.map(given);
    },
    write(all) {
      items = all.map(trip);
      fill(list, items.map((item) => item.element));
      show();
    },
    /** One that has no address yet is not saved either. */
    begun: () => live().some((item) => !there(item)),
    requiresOne: () => live().some((item) => there(item) && item.level.read() === "required"),
    settle: () => Promise.all(live().map((item) => item.place.settle())),
    problems: () => live().flatMap((item) => {
      const found = wrong(item);
      blame(item, found?.text, found?.inputs);
      return found ? [{ key: item.id, text: `« ${called(item)} » : ${found.text}` }] : [];
    }),
    /** What the server says of the trip number `place`: the id of its fieldset, or nothing. */
    blame(place, text) {
      const item = sent[place];
      if (!item) return undefined;
      const inputs = !there(item) ? [item.place.input]
        : /nom/.test(text) ? [item.name] : [item.limit];
      blame(item, text.replace(`« ${named(item)} » : `, ""), inputs);
      return item.id;
    },
    left: () => live().filter((item) => !there(item)).map(called),
    /** Once the search is saved, there is nothing to bring back. */
    saved() {
      for (const item of items.filter((one) => one.gone)) item.element.remove();
      items = live();
      show();
    },
  };
}
