/** The correction sheet. One listing at a time: its text, and what its readers found in it.
 *
 * Each change is saved at once. A listing only counts once a person has said that all is right.
 */

import { button, count, fill, h, notice } from "/static/base.js";

const main = document.querySelector("main");
const same = (one, other) => JSON.stringify(one) === JSON.stringify(other);
/** Of several answers about a fact, one for each value. An empty one: the text doesn't say. */
const each = (answers) => answers.filter((one, place) =>
  answers.findIndex((other) => same(other?.value, one?.value)) === place);

async function ask(address, options) {
  const answer = await fetch(address, options);
  if (!answer.ok) throw new Error(`${answer.status} ${await answer.text()}`);
  return answer.status === 204 ? null : answer.json();
}

// --- One value ---------------------------------------------------------------------------

function words({ shape, unit, options }, value) {
  const name = (one) => options.find((option) => option.value === one)?.label ?? String(one);
  if (value === undefined) return "pas dit";
  if (shape === "flag") return value ? "oui" : "non";
  if (shape === "many") return value.map(name).join(", ") || "aucun";
  if (shape === "one") return name(value);
  return `${String(value).replace(".", ",")} ${unit}`.trim();
}

/** The field of a fact. `change` gets the new value, or undefined for one that is empty. */
function editor(fact, value, change) {
  const named = { "aria-label": fact.label };
  if (fact.shape === "number") {
    const input = h("input", { ...named, inputmode: "decimal", autocomplete: "off" });
    input.value = value === undefined ? "" : String(value).replace(".", ",");
    input.addEventListener("change", () => {
      const typed = input.value.replace(/\s/g, "").replace(",", ".");
      const wrong = typed !== "" && !/^-?\d+(\.\d+)?$/.test(typed);
      input.ariaInvalid = wrong ? "true" : null;
      if (!wrong) change(typed === "" ? undefined : Number(typed));
    });
    return h("div", { class: "unit" }, input, fact.unit);
  }
  const many = fact.shape === "many";
  const options = fact.shape === "flag"
    ? [{ value: true, label: "oui" }, { value: false, label: "non" }]
    : fact.options;
  const chosen = many ? (value ?? []) : [value];
  const boxes = options.map((option) => {
    const box = h("input", { type: many ? "checkbox" : "radio", name: fact.name });
    box.checked = chosen.includes(option.value);
    return box;
  });
  const read = () => options.filter((_, place) => boxes[place].checked).map((one) => one.value);
  const group = h("div", { class: "choices", role: "group", ...named },
    options.map((option, place) => h("label", {}, boxes[place], option.label)));
  group.addEventListener("change", () => change(many ? read().sort() : read()[0]));
  return group;
}

// --- The text ------------------------------------------------------------------------------

/** Where the words of a quote are. A proof in several places has « … » in between. */
function* places(quote, text) {
  for (const piece of quote.split("…").map((one) => one.trim()).filter(Boolean)) {
    const escaped = piece.split(/\s+/).map((one) => one.replace(/[.*+?^${}()|[\]\\]/g, "\\$&"));
    const found = new RegExp(escaped.join("\\s+")).exec(text);
    if (found) yield [found.index, found.index + found[0].length];
  }
}

/** The text, with the proofs marked. Two of them may overlap: it is cut at each end. */
function marked(text, quotes) {
  const ranges = quotes.flatMap(([name, quote]) =>
    [...places(quote, text)].map(([start, end]) => ({ name, start, end })));
  const cuts = [...new Set([0, text.length, ...ranges.flatMap(({ start, end }) => [start, end])])];
  cuts.sort((one, other) => one - other);
  return cuts.slice(1).map((end, place) => {
    const start = cuts[place];
    const held = ranges.filter((one) => one.start <= start && one.end >= end);
    const part = document.createTextNode(text.slice(start, end));
    return held.length ? h("mark", { data: { facts: held.map((one) => one.name).join(" ") } }, part)
      : part;
  });
}

// --- One listing ----------------------------------------------------------------------------

function draw(facts, cases, place) {
  const one = cases[place];
  const says = { ...one.says };
  const open = new Set(one.open);
  const undecided = new Set();
  const saved = h("span", { class: "soft small", role: "status" });
  const trouble = h("div");

  async function keep(checked = false) {
    const { readings, told, ...rest } = one;
    Object.assign(one, { says: { ...says }, open: [...open], checked });
    const body = JSON.stringify({ ...rest, says, open: [...open], checked });
    const headers = { "Content-Type": "application/json" };
    try {
      await ask(`/cases/${one.id}`, { method: "PUT", headers, body });
      fill(saved, "Enregistré");
      fill(trouble);
      return true;
    } catch {
      fill(trouble, notice("alert", "Rien n'est enregistré : la feuille ne répond plus. " +
        "Relancez-la, puis rechargez cette page."));
      return false;
    }
  }

  const title = h("div", {}, marked(one.title, quotes()));
  const text = h("div", {}, marked(one.description, quotes()));
  function quotes() {
    return one.readings.flatMap((reading) =>
      Object.entries(reading).map(([name, { quote }]) => [name, quote]));
  }
  function light(name) {
    let found = null;
    for (const part of [...title.children, ...text.children]) {
      const on = part.dataset.facts?.split(" ").includes(name) ?? false;
      part.classList.toggle("on", on);
      if (on) found ??= part;
    }
    found?.scrollIntoView({ block: "nearest" });
  }

  function row(fact) {
    const { name } = fact;
    const answers = each(one.readings.map((reading) => reading[name]));
    const element = h("li", {});
    let unfolded = answers.length > 1 && !one.checked;
    if (unfolded) undecided.add(name);

    const told = h("strong", {});
    const tell = () =>
      fill(told, undecided.has(name) ? "à trancher"
        : open.has(name) ? "discutable" : words(fact, says[name]));
    function hold(value) {
      if (value === undefined) delete says[name];
      else says[name] = value;
    }
    function decide(value) {
      hold(value);
      settle();
    }
    /** From the field itself, which stays where it is under the fingers. */
    function typed(value) {
      hold(value);
      tell();
      keep();
    }
    const toggle = () => {
      open.has(name) ? open.delete(name) : open.add(name);
      settle();
    };
    function settle() {
      undecided.delete(name);
      render();
      progress();
      keep();
    }
    function render() {
      const doubt = undecided.has(name);
      const proof = answers.find((answer) => answer && same(answer.value, says[name]))?.quote;
      element.className = doubt ? "doubt" : "";
      tell();
      const line = h("summary", {},
        h("span", {}, fact.label, " : ", told,
          !doubt && proof && h("span", { class: "soft small" }, ` « ${proof} »`)));
      const details = h("details", { open: unfolded }, line,
        h("div", { class: "stack" },
          fact.hint && h("p", { class: "hint" }, fact.hint),
          doubt && h("ul", { class: "answers" }, answers.map((answer) =>
            h("li", {},
              button("small", capital(words(fact, answer?.value)), () => decide(answer?.value)),
              answer && h("span", { class: "small" }, `« ${answer.quote} »`)))),
          !doubt && editor(fact, says[name], typed),
          h("div", { class: "row" },
            doubt && button("small", "Autre chose", settle),
            !doubt && button("small", "Le texte ne le dit pas", () => decide(undefined)),
            button("small", "Discutable", toggle, { "aria-pressed": open.has(name) }))));
      details.addEventListener("toggle", () => { unfolded = details.open; });
      const held = element.contains(document.activeElement);
      fill(element, details);
      if (held) line.focus({ preventScroll: true });
    }
    element.addEventListener("focusin", () => light(name));
    element.addEventListener("pointerenter", () => light(name));
    render();
    return element;
  }

  const seen = new Set([says, ...one.readings].flatMap(Object.keys));
  const list = h("ul", { class: "facts" });
  const rows = facts.filter(({ name }) => seen.has(name)).map((fact) => [fact, row(fact)]);
  const doubtful = ([{ name }]) => (undecided.has(name) ? 0 : 1);
  rows.sort((one, other) => doubtful(one) - doubtful(other));
  list.append(...rows.map(([, element]) => element));

  const others = facts.filter(({ name }) => !seen.has(name) && !(name in one.fields));
  const more = h("select", { id: "more" },
    h("option", { value: "" }, "Choisir…"),
    others.map((fact) => h("option", { value: fact.name }, fact.label)));
  more.addEventListener("change", () => {
    const fact = facts.find(({ name }) => name === more.value);
    if (!fact) return;
    more.selectedOptions[0].remove();
    const added = row(fact);
    list.append(added);
    added.querySelector("details").open = true;
    added.querySelector("input")?.focus();
  });

  const total = h("span", { role: "status" });
  const next = button("main", null, async () => {
    if (!(await keep(true))) return;
    const left = cases.findIndex((other, at) => at > place && !other.checked);
    const again = left < 0 ? cases.findIndex((other) => !other.checked) : left;
    again < 0 ? finished(facts, cases) : draw(facts, cases, again);
  });
  function progress() {
    const done = cases.filter((other) => other.checked).length;
    fill(total, `${done} sur ${cases.length}`);
    next.disabled = undecided.size > 0;
    fill(next, undecided.size
      ? `Encore ${count(undecided.size, "point")} à trancher`
      : one.checked ? "Toujours juste, suivante" : "Tout est juste, suivante");
  }
  const back = place > 0 && button(null, "Précédente", () => draw(facts, cases, place - 1));

  fill(main,
    h("div", { class: "title" },
      h("div", { class: "stack" },
        h("h1", { tabindex: -1 }, "Vérifier la lecture"),
        h("p", { class: "text soft" }, "Lisez l'annonce, puis la liste. Cliquez sur une ligne " +
          "pour la corriger. « Discutable » : deux personnes attentives ne répondraient pas " +
          "pareil, ce point ne comptera pas."))),
    trouble,
    h("div", { class: "sheet" },
      h("article", { class: "listing", tabindex: 0, "aria-label": "L'annonce" },
        h("h2", {}, title), h("div", { class: "prose" }, text)),
      h("div", { class: "stack" },
        list,
        h("div", { class: "field" },
          h("label", { for: "more" }, "Le texte dit aussi autre chose ?"), more),
        one.told.length > 0 && h("details", { class: "known small" },
          h("summary", {}, "Déjà donné par le site, à ne pas vérifier"),
          h("ul", {}, one.told.map((line) => h("li", {}, line)))),
      )),
    h("div", { class: "next" }, total, saved, back, next),
  );
  progress();
  scrollTo(0, 0);
  main.querySelector("h1").focus({ preventScroll: true });
}

const capital = (text) => text[0].toUpperCase() + text.slice(1);

function finished(facts, cases) {
  fill(main,
    h("div", { class: "stack" },
      h("h1", { tabindex: -1 }, "C'est fini, merci"),
      h("p", { class: "text" }, `Les ${cases.length} annonces sont vérifiées et enregistrées. ` +
        "Vous pouvez fermer cette page."),
      h("div", {}, button(null, "Revoir la première", () => draw(facts, cases, 0)))));
  main.querySelector("h1").focus();
}

const [facts, cases] = await Promise.all([ask("/facts"), ask("/cases")]);
const start = cases.findIndex((one) => !one.checked);
start < 0 ? finished(facts, cases) : draw(facts, cases, start);
