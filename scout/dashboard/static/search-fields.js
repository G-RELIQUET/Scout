/** The fields of « Ma recherche », and how to name or compare what they hold.
 *
 * `control(criterion)` is the one for its setting, among the twelve of `CriterionForm`:
 * - `element`, what the form shows. An « input » event leaves it whenever the user changes it;
 * - `read()`, the setting in the shape that the API expects, or null when nothing is given;
 * - `write(setting)`, which fills the fields;
 * - `problem(end)`, `{ text, inputs }` when what is written can't be sent as it is, else null.
 *   At the `end`, what was only begun is a problem too;
 * - `words()`, the setting in a few words, and `names()`, what is chosen in a list;
 * - `settle()`, a promise: a town typed in full counts as chosen, even without a click;
 * - `hint`, for those whose name does not say enough.
 */

import {
  api, attempt, button, count, fill, h, icon, path, say, suggest,
} from "/static/base.js";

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
  travel_time: around,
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

const quiet = h("p", { class: "hidden-text", role: "status" });
document.body.append(quiet); // from the start: a screen reader only says what enters it later

/** Says to a screen reader what the others see at a glance. */
export const tell = (text) => fill(quiet, text);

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

/** A number and its unit. `whole` is for floors and minutes. `named` false: only a screen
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

/** What is wrong with a field, said under it: `blame(text)`. It goes as soon as the user types,
 *  or with `blame(null)`. */
export function errorLine(input) {
  const element = h("p", { class: "error", id: `${input.id}-error`, hidden: true });
  const known = input.getAttribute("aria-describedby");
  input.setAttribute("aria-describedby", known ? `${known} ${element.id}` : element.id);
  const blame = (text) => {
    element.hidden = !text;
    fill(element, text);
    input.ariaInvalid = text ? "true" : null;
  };
  input.addEventListener("input", () => blame(null));
  return { element, blame };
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
    const found = left().length < 3 ? [] : await api(path("/addresses", { text: left() }));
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

/** So many kilometres around a place, or so many minutes to get there. */
function around({ setting, unit }) {
  const trip = setting === "travel_time";
  const [length, end] = trip ? ["minutes", "to"] : ["kilometers", "center"];
  const far = amount(trip ? "Durée" : "Distance", unit, { whole: trip, named: false });
  const place = places(
    trip ? "Ville ou adresse à rejoindre" : "Ville ou adresse au centre du rayon",
    ({ name, label, latitude, longitude, insee }) => ({
      label: String(name ?? label), latitude: Number(latitude), longitude: Number(longitude),
      insee: insee && String(insee), // of the town that holds it, when it is known
    }),
    { only: true },
  );
  const by = trip && h("select", { "aria-label": "Moyen de transport" },
    h("option", { value: "car" }, "en voiture"),
    h("option", { value: "walk" }, "à pied"),
  );
  const there = () => place.read()[0];
  // Written once the place is known, to be changed: before, it would look like an answer. It goes
  // with the place, unless the user has changed it.
  const usual = trip ? 30 : 15;
  let known = false;
  place.element.addEventListener("input", () => {
    const before = known;
    known = Boolean(there());
    if (known && far.read() === null) far.write(usual);
    if (before && !known && far.read() === usual) far.write(null);
  });
  return {
    element: h("div", { class: "around row" },
      far.element, by, trip ? "jusqu'à" : "autour de", place.element),
    settle: place.settle,
    read: () =>
      there() ? { [length]: far.read(), [end]: there(), ...(trip && { by: by.value }) } : null,
    write(given) {
      far.write(given[length]);
      place.write([given[end]]);
      known = true;
      if (trip) by.value = given.by ?? "car";
    },
    problem(end) {
      const wrong = place.problem() ?? unreadable(far);
      if (wrong || Boolean(there()) === (far.read() !== null)) return wrong;
      if (there()) return { text: "indiquez une valeur.", inputs: [far.input] };
      const text = trip
        ? "choisissez la ville ou l'adresse à rejoindre, ou effacez cette durée."
        : "choisissez la ville ou l'adresse au centre, ou effacez cette distance.";
      return end ? { text, inputs: [place.input] } : null;
    },
    names: () => place.read().map((one) => one.label),
    words() {
      const how = trip ? by.selectedOptions[0].text : `autour ${joined("de", there().label)}`;
      return `${measured(far.read(), unit)} ${how}`;
    },
  };
}
