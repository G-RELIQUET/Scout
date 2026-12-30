/** « État »: does Scout work, and what to do when it does not?
 *
 * The page may stay open for days. Its frame never moves, and each part of it is drawn
 * again only when what it shows has changed: nothing jumps, the focus stays where it is,
 * and a screen reader hears a change once.
 */
import {
  api,
  ask,
  attempt,
  chooseLook,
  chosenLook,
  clock,
  count,
  fill,
  h,
  icon,
  link,
  number,
  onStatus,
  percent,
  refill,
  refreshStatus,
  start,
  time,
} from "/static/base.js";
import { switches } from "/static/switches.js";

const MINUTE = 60_000;
const HEARD = 1.5 * MINUTE; // the loop speaks every ten seconds: beyond that, it won't answer
const OLD = 30 * MINUTE; // it reads the gauge every quarter of an hour at least

const since = (iso) => Date.now() - Date.parse(iso);
const today = () => new Date().toDateString(); // « demain à 9 h 00 » is only true for a day

/** An element that `draw(values)` fills each time that `read(status)` gives other values. What had
 *  the focus there keeps it, or gives it to the first sentence of the page. */
function part(element, read, draw = (values) => values) {
  let last = null;
  const show = (status) => {
    const values = read(status);
    if (JSON.stringify(values) === last) return;
    last = JSON.stringify(values);
    refill(element, draw(values), () => headline.element);
  };
  return { element, show };
}

// --- In one sentence ----------------------------------------------------------------------

const SILENCE =
  "Le tableau de bord ne répond plus. Relancez-le dans un terminal." +
  " Ce qui suit date de son dernier signe de vie.";

/** The first sentence, and those that explain it. */
function sentences({ silent, sentence }) {
  const text = silent ? SILENCE : sentence;
  const end = `${text} `.indexOf(". ") + 1;
  return [text.slice(0, end), text.slice(end).trim()];
}

/** A check, it works. A cross, stopped. A question, nobody knows yet. */
function signOf({ silent, alive, status, lacks, next_pass_at, searching, reading }) {
  if (silent) return "unknown";
  if (!alive) return "not_met";
  if (status === "paused" || lacks) return "pause";
  return next_pass_at || searching || reading ? "met" : "unknown";
}

const signed = (finding, picture = finding) =>
  h("span", { class: "sign", data: { finding }, "aria-hidden": "true" }, icon(picture));

const sign = part(h("div"), signOf, (finding) => signed(finding));
const headline = part(h("h1", { tabindex: -1 }), (status) => sentences(status)[0]);
const details = part(h("p", { class: "text" }), (status) => sentences(status)[1]);

/** What to type when one half of Scout is stopped. */
const remedy = part(
  h("div", { class: "stack" }),
  ({ silent, alive }) => (silent || !alive) && (silent ? "page" : "search"),
  (stopped) => stopped && [
    h("p", {}, h("code", { class: "command" }, "scout start")),
    h("p", { class: "text" }, NOTES[stopped]),
    h("details", {},
      h("summary", {}, "Comment ouvrir un terminal\u00a0?"),
      h("p", {}, "Sur Mac\u00a0: ", h("kbd", {}, "Cmd"), " + ", h("kbd", {}, "Espace"),
        ", tapez «\u00a0Terminal\u00a0», puis ", h("kbd", {}, "Entrée"), "."),
      h("p", {}, "Sur Windows\u00a0: ", h("kbd", {}, "Windows"), " + ", h("kbd", {}, "X"),
        ", puis «\u00a0Terminal\u00a0» ou «\u00a0Windows PowerShell\u00a0»."),
    ),
  ],
);

const WAYS = {
  search: ["/recherche", "Régler ma recherche"],
  site: ["/sources", "Voir les sources"],
};

/** Where to go when Scout runs, but has nothing to do. */
const way = part(
  h("div", { class: "row" }),
  ({ silent, alive, status, lacks }) => !silent && alive && status !== "paused" && lacks,
  (lacks) => lacks && link(...WAYS[lacks], "main"),
);

const NOTES = {
  search:
    "Vous pourrez refermer le terminal\u00a0: Scout continue sans lui." +
    " Cette page se mettra à jour toute seule.",
  page: "Votre tableau de bord s'ouvrira de nouveau.",
};

// --- What may be asked --------------------------------------------------------------------

const ACTIONS = {
  run_now: ["Chercher maintenant", "search", "main"],
  pause: ["Mettre en pause", "pause"],
  resume: ["Reprendre", "play", "main"],
};

const NO_ANSWER =
  "Scout n'a pas répondu. Votre demande est gardée\u00a0: il s'en occupera dès qu'il le pourra." +
  " Si cela dure, tapez «\u00a0scout stop\u00a0», puis «\u00a0scout start\u00a0» dans un terminal.";

const buttons = h("div", { class: "row" });
const answer = h("p", { class: "answer", role: "status" });

/** What makes sense now. At a limit of the plan, Scout resumes by itself: only another limit, lower
 *  on this page, has it start again sooner. */
function possible({ silent, alive, seen_at, status, pause_reason, lacks }) {
  if (silent || !alive || !(since(seen_at) < HEARD)) return [];
  if (status === "paused") return pause_reason === "user" ? ["resume"] : [];
  return lacks ? [] : ["run_now", "pause"];
}

function showButtons(status) {
  const kinds = possible(status);
  if (kinds.join() !== buttons.dataset.kinds) {
    const held = buttons.contains(document.activeElement);
    buttons.dataset.kinds = kinds.join();
    fill(buttons, kinds.map(button));
    if (held) (buttons.querySelector("button") ?? headline.element).focus();
  }
  // Already looking: this one waits in its place, and keeps the focus.
  const search = buttons.querySelector("[data-kind=run_now]");
  if (search) search.ariaDisabled = status.searching ? "true" : null;
}

function button(kind) {
  const [label, picture, look] = ACTIONS[kind];
  const onclick = (event) => request(kind, event.currentTarget);
  const about = { class: ["button", look], type: "button", data: { kind }, onclick };
  return h("button", about, icon(picture), label);
}

const now = () => [time(new Date().toISOString(), clock), "\u00a0: "];
let turn = 0;
let answeredAt = 0;

/** Leaves a request, then writes what the loop answers. With its time, since it stays there. */
async function request(kind, pressed) {
  if (pressed.ariaBusy === "true") return;
  if (pressed.ariaDisabled === "true") {
    fill(answer, now(), "Scout cherche déjà.");
    return;
  }
  const mine = (turn += 1);
  const write = (...words) => mine === turn && fill(answer, words);
  write("Demande envoyée. Scout répond en moins de dix secondes.");
  const done = await attempt(pressed, async () => {
    const words = await ask(kind);
    write(now(), words ?? NO_ANSWER);
  });
  answeredAt = Date.now(); // a failure is said too
  if (done) return;
  write("");
  refreshStatus(); // it may have stopped since
}

// --- What goes wrong ----------------------------------------------------------------------

/** What is broken in red. A site that refuses is left alone, and Scout reads the others: it is
 *  only good to know. */
const problems = part(
  h("section"),
  ({ problems, resting }) => ({ problems, resting }),
  ({ problems: all, resting }) => {
    const rests = (one) => resting.some((name) => one.startsWith(`${name} : `));
    const [calm, wrong] = [all.filter(rests), all.filter((one) => !rests(one))];
    const list = (picture, kind, lines) => lines.length > 0 &&
      h("ul", { class: ["problems", kind] },
        lines.map((one) => h("li", {}, icon(picture), h("span", {}, one))));
    return all.length > 0 && [
      h("h2", {}, wrong.length ? "Ce qui ne va pas" : "Bon à savoir"),
      list("alert", null, wrong),
      list("pause", "calm", calm),
      h("p", { class: "small soft" },
        "L'état de chaque site est dans ", h("a", { href: "/sources" }, "Sources"),
        ", vos critères dans ", h("a", { href: "/recherche" }, "Ma recherche"), "."),
    ];
  },
);

const told = h("p", { class: "hidden-text", role: "status" });
let heard = null;

/** To a screen reader: what is new, unless it comes from what the user has just asked. */
function tell(status) {
  const [first, rest] = sentences(status);
  const found = status.problems;
  if (heard) {
    const news = found.filter((one) => !heard.found.includes(one));
    if (first !== heard.first) news.unshift(first, rest);
    if (news.length && Date.now() - answeredAt > 2 * 10_000) fill(told, news.join(" "));
  }
  heard = { first, found };
}

// --- The subscription -----------------------------------------------------------------------

const plan = part(
  h("section"),
  ({ gauge, usage, five_hour_max_percent, weekly_max_percent }) => ({
    today: today(),
    usage,
    fiveHours: gauge && { ...gauge.five_hour, over: since(gauge.five_hour.resets_at) > 0 },
    week: gauge && { ...gauge.weekly, over: since(gauge.weekly.resets_at) > 0 },
    stops: [five_hour_max_percent, weekly_max_percent],
    readAt: gauge?.read_at,
    old: gauge && since(gauge.read_at) > OLD,
  }),
  ({ usage, fiveHours, week, stops, readAt, old }) => [
    h("h2", {}, "Votre abonnement Claude"),
    h("p", { class: "text" },
      "Scout se sert de l'abonnement que vous payez déjà, sans frais en plus. Ces jauges comptent" +
      " aussi votre propre usage de Claude."),
    readAt ? [
      h("div", { class: "gauges" },
        gauge("five-hours", "Limite de 5 heures", fiveHours, stops[0]),
        gauge("week", "Limite de la semaine", week, stops[1]),
      ),
      h("p", { class: ["small", !old && "soft"] },
        "Dernière lecture ", time(readAt), ".", old && " Ces chiffres ont pu changer depuis."),
    ] : h("p", { class: "text" },
      "Scout ne connaît pas votre consommation pour l'instant. Tant qu'il ne la connaît pas, il" +
      " ne demande rien à Claude."),
    h("p", { class: "text" }, whatItTook(usage)),
  ],
);

/** Scout's own share. The gauges above count everything. */
function whatItTook({ read, questions, tokens }) {
  if (!questions) return "Depuis sept jours, Scout n'a rien demandé à Claude.";
  const listings = read > 0 ? `, qui a lu ${count(read, "annonce")}` : "";
  return `Depuis sept jours, Scout a posé ${count(questions, "question")} à Claude${listings}.` +
    ` Cela représente ${count(tokens, "token")}, l'unité dans laquelle Claude compte ce qu'il lit` +
    " et ce qu'il écrit.";
}

/** One limit of the plan. `over`: it was reset since the reading, and the figure is wrong. */
function gauge(id, name, { percent: value, resets_at, over }, stop) {
  const used = `${percent(value)} ${value < 2 ? "utilisé" : "utilisés"}`;
  const full = value >= stop;
  const limit = `${full ? "Limite atteinte\u00a0: " : ""}Scout s'arrête à ${percent(stop)}`;
  const bar = {
    class: "gauge",
    role: "meter",
    "aria-labelledby": id,
    "aria-valuemin": 0,
    "aria-valuemax": 100,
    "aria-valuenow": Math.min(value, 100),
    "aria-valuetext": `${used}. ${limit}.`,
    data: { full },
    style: { "--value": `${value}%`, "--stop": `${stop}%` },
  };
  const reset = resets_at
    ? ["Repart à zéro ", time(resets_at)]
    : "Claude ne dit pas quand elle repart à zéro";
  return h("div", { class: "limit", data: { over } },
    h("div", { class: "spread" }, h("h3", { id }, name), h("strong", { class: "figure" }, used)),
    h("div", bar),
    h("div", { class: "spread small" },
      h("span", {}, reset, over && "\u00a0: ce chiffre n'est plus à jour"),
      h("span", {}, limit),
    ),
  );
}

// --- Where Scout stops -----------------------------------------------------------------------

const LIMITS = {
  five_hour_max_percent: "Limite de 5 heures\u00a0: arrêter Scout à",
  weekly_max_percent: "Limite de la semaine\u00a0: arrêter Scout à",
};
const PERCENTS = Array.from({ length: 18 }, (_, step) => 10 + 5 * step); // as the API takes them
const stopped = h("p", { class: "text small", role: "status" });

/** Not drawn again at every status: a list that is open would close. */
function stops(status) {
  const fields = Object.entries(LIMITS).map(([name, label]) => stopAt(name, label, status[name]));
  return h("section", {},
    h("h2", {}, "Quand Scout s'arrête"),
    h("p", { class: "text" },
      "Votre abonnement a deux limites\u00a0: l'une repart à zéro toutes les 5 heures, l'autre" +
      " chaque semaine. Dès que votre consommation atteint l'un de ces pourcentages, Scout se met" +
      " en pause jusqu'à la remise à zéro. Plus il est bas, plus il vous en reste."),
    h("div", { class: "gauges stops" }, fields),
    stopped,
  );
}

function stopAt(name, label, atFirst) {
  const box = h("select", { onchange: () => save() });
  let known = null; // what the server has
  let saving = false;
  let savedAt = 0;
  const show = (value) => {
    known = value;
    if (Number(box.value) === value) return;
    const all = [...new Set([...PERCENTS, value])].sort((one, other) => one - other);
    fill(box, all.map((one) => h("option", { value: one }, percent(one))));
    box.value = value;
  };
  show(atFirst);
  // With the arrows of the keyboard, some browsers choose each line on the way.
  const save = async () => {
    if (saving) return;
    saving = true;
    while (Number(box.value) !== known) {
      const body = { [name]: Number(box.value) };
      const done = await attempt(box, async () => {
        const answer = await api("/limits", { method: "PUT", body });
        known = answer[name];
        fill(stopped, answer.told);
      });
      if (!done) box.value = known;
    }
    saving = false;
    savedAt = performance.now();
    refreshStatus();
  };
  // A status that was asked before the choice still holds the one before.
  onStatus((status) => {
    if (!status.silent && !saving && status.askedAt >= savedAt) show(status[name]);
  });
  return h("label", { class: "field" }, h("span", {}, label), box);
}

// --- Light or dark ----------------------------------------------------------------------------

const LOOKS = [[null, "Comme l'ordinateur"], ["light", "Clair"], ["dark", "Sombre"]];

/** The button of the top bar goes from one to the other. Here one can also leave it to the
 *  computer again. */
function looks() {
  const boxes = LOOKS.map(([chosen]) =>
    h("input", { type: "radio", name: "look", onchange: () => chooseLook(chosen) }));
  const show = () => boxes.forEach((box, index) => { box.checked = LOOKS[index][0] === chosenLook(); });
  show();
  addEventListener("storage", show);
  return h("section", {},
    h("h2", { id: "looks" }, "Affichage"),
    h("div", { class: "choices", role: "radiogroup", "aria-labelledby": "looks" },
      LOOKS.map(([, name], index) => h("label", {}, boxes[index], name))),
  );
}

// --- On this computer --------------------------------------------------------------------------

const onThisComputer = h("section"); // not shown as long as it is empty

async function showSwitches() {
  const lines = await switches(["/autostart", "/notices", "/updates"]);
  if (lines.length) fill(onThisComputer, h("h2", {}, "Sur cet ordinateur"), lines);
}

// --- The last passes -------------------------------------------------------------------------

const passes = part(
  h("section"),
  ({ runs }) => ({ today: today(), runs }),
  ({ runs }) => [
    h("h2", { id: "passes" }, "Derniers passages"),
    runs.length
      ? [
          h("p", { class: "small soft" },
            "À chaque passage, Scout fait le tour des sites. Trouvées : les annonces de votre" +
            " zone. Nouvelles : jamais vues avant. Ouvertes : celles dont il a lu la page."),
          table(runs),
        ]
      : h("p", {}, "Aucun pour l'instant."),
  ],
);

/** The roles are written: once its cells are stacked, a narrow window forgets that it's a table. */
function table(runs) {
  const title = (name, right) =>
    h("th", { role: "columnheader", scope: "col", class: right && "right" }, name);
  return h("table", { class: "table passes", role: "table", "aria-labelledby": "passes" },
    h("thead", { role: "rowgroup" },
      h("tr", { role: "row" },
        ["Début", "Résultat"].map((name) => title(name)),
        ["Trouvées", "Nouvelles", "Ouvertes"].map((name) => title(name, true)),
        title("Soucis"),
      ),
    ),
    h("tbody", { role: "rowgroup" }, runs.map(line)),
  );
}

const ENDS = { done: "met", interrupted: "unknown", failed: "not_met", too_long: "not_met" };

function line(run) {
  const cell = (kind, ...children) => h("td", { role: "cell", class: kind }, children);
  const complete = run.outcome === "done";
  // Only a complete pass has counted: for the others, 0 would be a lie.
  const figure = (value, one) => cell("right", complete && [
    number(value),
    h("span", { class: "word" }, ` ${one}${value < 2 ? "" : "s"}`),
  ]);
  const { started_at, finished_at } = run;
  const length = finished_at && lasted(Date.parse(finished_at) - Date.parse(started_at));
  const end = [run.label, length && ` ${complete ? "en" : "au bout de"} ${length}`];
  return h("tr", { role: "row" },
    h("th", { role: "rowheader", scope: "row" }, time(started_at)),
    cell("end",
      h("div", {}, signed(ENDS[run.outcome], ENDS[run.outcome] ?? "again"), h("span", {}, end)),
      run.joined > 0 && h("p", { class: "small soft" },
        `${count(run.joined, "annonce")} d'un bien déjà connu`)),
    figure(run.found, "trouvée"),
    figure(run.new, "nouvelle"),
    figure(run.opened, "ouverte"),
    cell("errors", run.errors.map((one) => h("p", {}, one))),
  );
}

/** « moins d'une minute », « 8 minutes », « 1 h 05 ». */
function lasted(milliseconds) {
  const minutes = Math.floor(milliseconds / MINUTE);
  if (minutes < 1) return "moins d'une minute";
  if (minutes < 60) return count(minutes, "minute");
  return `${Math.floor(minutes / 60)}\u00a0h\u00a0${String(minutes % 60).padStart(2, "0")}`;
}

// --- Its version -----------------------------------------------------------------------------

const ORIGIN = "https://github.com/G-RELIQUET/Scout"; // shown, never opened

const version = part(
  h("section"),
  ({ version, newer }) => [version, newer],
  ([version, newer]) => [
    newer && h("h2", {}, `La version ${newer} de Scout est prête`),
    newer && h("p", { class: "text" },
      "Pour l'installer, écrivez à Claude Code\u00a0: «\u00a0Mets à jour Scout depuis ", ORIGIN,
      "\u00a0». Vos données sont conservées."),
    h("p", { class: "small soft" }, `Version ${version} de Scout`),
    h("p", { class: "small" }, link("/bienvenue", "Revoir les premiers pas")),
  ],
);

// --- The page ----------------------------------------------------------------------------------

function update(status) {
  const parts = [sign, headline, details, remedy, way, problems, plan, passes, version];
  for (const one of parts) one.show(status);
  showButtons(status);
  tell(status);
}

start(async (main) => {
  const status = await api("/status"); // a failure is shown in place of the page, with a retry
  fill(main,
    h("div", { class: "now" },
      sign.element,
      h("div", { class: "stack" },
        headline.element,
        details.element,
        remedy.element,
        way.element,
        h("div", { class: "row asked" }, buttons, answer),
      ),
    ),
    problems.element,
    plan.element,
    stops(status),
    looks(),
    onThisComputer,
    passes.element,
    version.element,
    told,
  );
  update(status);
  onStatus(update);
  showSwitches();
});
