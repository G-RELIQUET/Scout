/** « Ajouter »: a listing that Scout does not have, pasted here or sent by the extension of the
 *  browser. Then what came of each one.
 *
 * The form is there at once. The two lists come on their own: one that fails leaves the rest of the
 * page alone. What has not changed is not written again, and nothing moves under the pointer.
 */
import {
  api, attempt, button, confirmed, dated, errorLine, fill, h, icon, onStatus, outside, problem,
  refill, say, shape, start, teller, time,
} from "/static/base.js";
import { comesFrom, estateAddress } from "/static/estate.js";

const tell = teller();

function render(main) {
  fill(main,
    h("h1", {}, "Ajouter une annonce"),
    h("p", { class: "text" },
      "Vous avez vu un bien que Scout n'a pas ? Collez son annonce, ou envoyez-la d'un clic."),
    h("div", { class: "ways" },
      h("div", { class: "stack" }, pasting(), sends.element),
      browsers.element,
    ),
  );
  return refresh();
}

const refresh = () => Promise.all([sends.refresh(), browsers.refresh()]);

// What the extension sends from another tab, or what is done there, shows as soon as one is back.
const comeBack = () => document.hidden || refresh();
addEventListener("focus", comeBack);
document.addEventListener("visibilitychange", comeBack);

// Two windows side by side say the same.
const others = new BroadcastChannel("scout-sends");
others.addEventListener("message", refresh);

/** After something that the user did here. */
function changed(list) {
  others.postMessage(null);
  return list.refresh();
}

// --- The two lists -----------------------------------------------------------------------------

/** One of them: `show(answer)` writes it in `content`, which appears with the first answer. When it
 *  fails, what was shown stays below the reason. */
function part(kind, name, address, show, ...content) {
  const title = h("h2", { tabindex: -1 }, name);
  const shapes = ["70%", "45%", "60%"].map(shape);
  const top = h("div", {}, h("div", { class: "waiting stack", "aria-hidden": "true" }, shapes));
  const body = h("div", { class: "stack", hidden: true }, content);
  let asked = 0;
  let shown = 0;

  async function refresh() {
    const mine = (asked += 1);
    let answer = null;
    let trouble = null;
    try {
      answer = await api(address);
    } catch (error) {
      trouble = error;
    }
    if (mine < shown) return; // one that was asked later has come first
    shown = mine;
    still(() => {
      redraw(top, trouble && problem(trouble, retry), () => title);
      if (trouble) return;
      show(answer);
      body.hidden = false;
    });
  }
  // Its button is then a busy one: even the same reason is written, and said, again.
  const retry = (event) => attempt(event.currentTarget, refresh);
  return {
    element: h("section", { class: ["stack", kind] }, title, top, body),
    title,
    refresh,
  };
}

/** Changes the page while what is under the pointer, or has the focus, stays where it is. */
function still(change) {
  const main = document.getElementById("main");
  const on = [...main.querySelectorAll(":hover")].at(-1) ?? main.querySelector(":focus");
  const held = on?.closest("li") ?? on; // its words may be written again, not its line
  const top = held?.getBoundingClientRect().top;
  change();
  const moved = held?.checkVisibility() ? held.getBoundingClientRect().top - top : 0;
  if (!moved) return;
  main.style.minHeight = `${scrollY + innerHeight + moved - main.offsetTop}px`; // room to scroll
  scrollBy(0, moved);
}
// This room was right for the width that the window had.
addEventListener("resize", () => (document.getElementById("main").style.minHeight = ""));

/** Someone may be reading what has not changed, or listening to it: it stays as it is. */
function redraw(element, children, next) {
  const drawn = fill(element.cloneNode(false), children);
  if (!drawn.isEqualNode(element)) refill(element, [...drawn.childNodes], next);
}

// --- To paste a listing ------------------------------------------------------------------------

const SHORTEST = 40; // letters, as the API takes them
const LONGEST = 20_000;
const TOO_SHORT = "Collez toute l'annonce : son prix, sa surface, sa ville et sa description.";
const TOO_LONG =
  "Ce texte est trop long pour une seule annonce. Ne collez que celle qui vous intéresse.";

function pasting() {
  const text = h("textarea", { id: "text", "aria-describedby": "text-hint" });
  const address = h("input", {
    id: "address",
    inputmode: "url",
    maxlength: 4_000, // as the API takes it
    autocomplete: "off",
    "aria-describedby": "address-hint",
    // Held down, Enter would send again. So would a double click: by then, nothing is left here.
    onkeydown: (event) => event.repeat && event.key === "Enter" && event.preventDefault(),
  });
  const wrong = new Map([text, address].map((field) => [field, errorLine(field)]));
  const note = h("p", { class: "hint", id: "sent-note" },
    "Scout lit ce texte sur cet ordinateur. S'il n'y arrive pas seul, ce qui est fréquent, il " +
    "l'envoie à Claude, sans les téléphones ni les e-mails. Ensuite, il garde l'annonce et " +
    "efface le reste.");
  const sender = h("button", {
    class: "button main",
    "aria-describedby": note.id,
    onclick: (event) => event.detail > 1 && event.preventDefault(),
  }, "Envoyer à Scout");
  // Half of an emoji, which is what a cut may leave, would have the whole text refused.
  const written = (field) => field.value.trim().toWellFormed();

  function blame(field, words, isForbidden = false) {
    field.parentElement.classList.toggle("forbidden", isForbidden);
    wrong.get(field).mend(words);
  }
  async function send(event) {
    event.preventDefault();
    const body = { text: written(text), url: written(address) };
    const { length } = [...body.text];
    if (length < SHORTEST) return blame(text, TOO_SHORT);
    if (length > LONGEST) return blame(text, TOO_LONG);
    await attempt(sender, async () => {
      let message;
      try {
        ({ message } = await api("/captures", { method: "POST", body }));
      } catch (error) {
        if (![409, 422].includes(error.status)) throw error;
        return blame(body.url ? address : text, error.message, error.status === 409);
      }
      // What was written while the answer was on its way is for the next one.
      if (written(text) === body.text) text.value = "";
      if (written(address) === body.url) address.value = "";
      say(message);
      await changed(sends);
    });
  }
  addEventListener("beforeunload", (event) =>
    (written(text) || written(address)) && event.preventDefault());

  return h("form", { class: "stack", onsubmit: send },
    h("h2", {}, "Coller une annonce"),
    h("div", { class: "field" },
      h("label", { for: text.id }, "Texte de l'annonce"),
      h("p", { class: "hint", id: "text-hint" },
        "Copiez tout, description comprise : Scout fera le tri."),
      text,
      wrong.get(text).element,
    ),
    h("div", { class: "field" },
      h("label", { for: address.id }, "Adresse de la page"),
      h("p", { class: "hint", id: "address-hint" },
        "Facultative. Elle sert à rouvrir l'annonce sur son site."),
      address,
      wrong.get(address).element,
    ),
    h("div", { class: "row" }, sender, note),
  );
}

// --- What came of each send --------------------------------------------------------------------

const nothing =
  h("p", { class: "soft" }, "Rien pour l'instant. Ce que vous enverrez s'affichera ici.");
const list = h("ul", { class: "lines" });
const sends = part("sends", "Derniers envois", "/captures", showSends, nothing, list);
const lines = new Map(); // by the id of the send: `{ element, show }`
let scout = null; // how it is doing

function showSends(captures) {
  nothing.hidden = captures.length > 0;
  for (const [id, { element }] of lines) {
    if (captures.some((one) => one.id === id)) continue;
    element.remove();
    lines.delete(id);
  }
  const news = captures.map((capture, rank) => {
    if (!lines.has(capture.id)) lines.set(capture.id, line());
    const { element, show } = lines.get(capture.id);
    if (list.children[rank] !== element) list.insertBefore(element, list.children[rank] ?? null);
    return show(capture);
  });
  if (news.some(Boolean)) tell(news);
}

/** One send. `show(capture)` writes what is new, and returns it when its turn has just come. */
function line() {
  const name = h("h3");
  const about = h("p", { class: "small soft" });
  const outcome = h("div", { class: "outcome" });
  let before = null;
  const show = (capture) => {
    const { channel, site, sent_at, status } = capture;
    const title = capture.title || (channel === "paste" ? "Annonce collée" : "Page envoyée");
    redraw(name, title);
    redraw(about, [site ? `${site} · ` : "Collée ", time(sent_at)]);
    redraw(outcome, cameOf(capture, title));
    const isNews = before === "waiting" && status !== before;
    before = status;
    const news = status === "read" ? "Scout a lu cette annonce." : capture.problem;
    return isNews && `${title} : ${news} `;
  };
  return { element: h("li", {}, h("div", {}, name, about), outcome), show };
}

/** The sign of what came of it, then the words. */
function cameOf({ status, for_claude, estate_id, problem: why, url }, title) {
  if (status === "read") {
    return [sign("met"), h("a", {
      href: estateAddress(estate_id),
      "aria-label": `Voir l'annonce : ${title}`,
      onclick: () => comesFrom(location.pathname),
    }, "Voir l'annonce")];
  }
  if (status === "failed") {
    return [sign("not_met"), h("p", {}, why, " ",
      url && h("a", {
        class: "out",
        ...outside(url),
        "aria-label": `Revoir la page dans un nouvel onglet : ${title}`,
      }, "Revoir la page", icon("out")))];
  }
  return [sign("unknown", false), h("p", {}, waiting(for_claude))];
}

const sign = (finding, drawn = true) =>
  h("span", { class: "sign", data: { finding }, "aria-hidden": "true" }, drawn && icon(finding));

function waiting(forClaude) {
  if (!scout) return "En attente.";
  if (!scout.alive) return "Scout la lira quand vous le relancerez.";
  if (scout.mute) return "Scout ne donne plus de nouvelles : la page « État » vous dira quoi faire.";
  if (scout.status === "paused") return "Scout la lira quand il reprendra.";
  if (!forClaude) return "Scout la lira dans la minute.";
  return ["Claude doit encore la lire.", scout.brain_problem].filter(Boolean).join(" ");
}

// Every ten seconds. A listing may be sent from a window beside, and nobody comes back to this one.
onStatus((status) => {
  scout = status;
  if (!status.silent) refresh();
});

// --- The extension -----------------------------------------------------------------------------

const PLACE = "chrome://extensions";
const MOST = 5; // as the base keeps them

const paired = h("ul", { class: "lines" });
const another = h("summary", {}, "Relier un autre navigateur");
const full = h("p", { class: "small soft" },
  "Cinq navigateurs au plus : un nouveau prendra la place de celui qui n'a rien envoyé depuis le " +
  "plus longtemps.");
const steps = h("details", {}, another, h("div", { class: "stack" },
  h("p", { class: "small soft" },
    "L'extension marche avec Chrome, Edge, Brave et Opera. Pour Firefox et Safari, elle n'existe " +
    "pas encore : collez les annonces à la main."),
  full,
  howTo(),
));
const browsers = part("extension", "L'extension du navigateur", "/browsers", showBrowsers,
  h("p", {}, "Devant une annonce, un clic sur l'icône de Scout l'envoie ici."),
  h("p", { class: "small soft" },
    "L'extension ne fait rien sans ce clic, ne lit que la page affichée et n'envoie rien " +
    "ailleurs que sur cet ordinateur. Scout traite ensuite cette page comme un texte collé."),
  paired,
  steps,
);

/** The steps are there for the first browser, and folded for the next ones. */
function showBrowsers(all) {
  redraw(paired, all.map(browser));
  full.hidden = all.length < MOST;
  const isNew = all.length === 0;
  if (another.hidden === isNew) return; // the user may have unfolded them
  const held = steps.contains(document.activeElement);
  another.hidden = isNew;
  steps.open = isNew;
  if (held) browsers.title.focus();
}

function browser({ id, name, paired_at, last_sent_at }) {
  const about = last_sent_at
    ? ["Dernier envoi ", time(last_sent_at)]
    : ["Relié ", time(paired_at, dated), ". Aucun envoi pour l'instant"];
  return h("li", {},
    h("div", {}, h("h3", {}, name), h("p", { class: "small soft" }, about, ".")),
    button("small", ["Délier", h("span", { class: "hidden-text" }, ` ${name}`)],
      (event) => unpair(event.currentTarget, id, name)),
  );
}

async function unpair(pressed, id, name) {
  const sure = await confirmed(`Délier « ${name} » ?`,
    "Son extension ne pourra plus rien envoyer à Scout. Pour la relier, vous cliquerez de " +
    "nouveau sur son icône depuis cette page.", "Délier");
  if (!sure) return;
  await attempt(pressed, async () => {
    await api(`/browsers/${id}`, { method: "DELETE" });
    say(`« ${name} » n'envoie plus rien à Scout.`);
    await changed(browsers);
    browsers.title.focus();
  });
}

function howTo() {
  const place = h("code", {}, PLACE);
  const copy = () => {
    getSelection().selectAllChildren(place);
    // The pages of Scout are refused any other way to the clipboard.
    say(document.execCommand("copy")
      ? "Adresse copiée."
      : "L'adresse est sélectionnée : copiez-la avec votre clavier.");
  };
  return h("ol", { class: "steps" }, [
    h("a", { class: "button", href: "/extension.zip", download: true },
      icon("import"), "Télécharger l'extension"),
    ["Ouvrez ce fichier, puis rangez le dossier « extension-scout » là où il restera : votre " +
      "navigateur en a besoin à chaque démarrage."],
    ["Dans un nouvel onglet, allez à cette adresse :",
      h("div", { class: "row" }, place,
        button("small", ["Copier", h("span", { class: "hidden-text" }, " l'adresse")], copy))],
    ["Activez le « Mode développeur », et laissez-le activé : sans lui, l'extension disparaît au " +
      "prochain démarrage."],
    ["Cliquez sur « Charger l'extension non empaquetée », puis choisissez le dossier " +
      "« extension-scout »."],
    ["Revenez ici et cliquez sur l'icône de Scout, à droite de la barre d'adresse. Elle se cache " +
      "peut-être derrière la pièce de puzzle."],
  ].map((step) => h("li", {}, h("div", {}, step))));
}

document.addEventListener("scout-paired", ({ detail }) => {
  const { name, problem: why } = JSON.parse(detail);
  if (why) return say(why, { alert: true });
  say(`« ${name} » est relié. Ouvrez une annonce, puis cliquez sur l'icône de Scout.`);
  changed(browsers);
});

start(render);
