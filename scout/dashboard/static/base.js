/** What every page of Scout shares: the way in, the API, French wording, common parts.
 *
 * A page is an empty `<main id="main" class="page">` and a module that calls `start`:
 *
 *     import { api, h, start } from "/static/base.js";
 *     start(async (main) => main.append(h("h1", {}, "Suivi")));
 *
 * No text ever becomes HTML: elements are made one by one with `h`. A listing may hold
 * anything, and the browser refuses `innerHTML` and inline scripts or styles anyway.
 */

// --- Making elements -------------------------------------------------------------------

const SVG = "http://www.w3.org/2000/svg";
const PROPERTIES = new Set(["value", "checked", "disabled", "hidden", "open", "indeterminate"]);
const LINK = /^(https?:\/\/|[/#?])/;

const present = (child) => child || child === 0;

/** A text as French prints it: no line starts with « : » or ends with « « », and apostrophes are
 *  curved. Neither the API nor the listings write it so. A figure also stays with the « à » or the
 *  « : » before it, and the few words of a short quotation together. */
const printed = (text) =>
  text
    .replace(/«[^»]{1,20}»/g, (quote) => quote.replaceAll(" ", "\u00a0"))
    .replace(/ (?=[:;?!»])|(?<=«) |(?<=(?:^|\s)à|\s:) (?=\d)/g, "\u00a0")
    .replace(/(?<=\p{L})'(?=[\p{L}\d«])/gu, "’");

/** What may enter the page. */
const ready = (children) =>
  children.flat(Infinity).filter(present).map((child) =>
    typeof child === "string" ? printed(child) : child);

/** One element. `h("a", { href, class: ["button", main && "main"], onclick: open }, "Ouvrir")`
 *
 * - null and undefined leave out a property. So does false, except for `aria-…`, where it
 *   is written « false ».
 * - null, undefined, false and "" leave out a child. Lists of children are opened.
 * - `class` takes a text or a list, `style` an object of CSS names, `data` an object.
 * - Links only lead to the web or to Scout itself.
 */
export function h(tag, properties, ...children) {
  const element = ["svg", "path"].includes(tag)
    ? document.createElementNS(SVG, tag)
    : document.createElement(tag);
  // Ours have no bullets, and Safari then no longer says that they are lists.
  if (["ul", "ol"].includes(tag)) element.setAttribute("role", "list");
  for (const [name, value] of Object.entries(properties ?? {})) {
    if (value === null || value === undefined) continue;
    set(element, name, value);
  }
  element.append(...ready(children));
  return element;
}

function set(element, name, value) {
  if (name.startsWith("on")) {
    element.addEventListener(name.slice(2), value);
  } else if (name === "class") {
    element.setAttribute("class", [value].flat().filter(Boolean).join(" "));
  } else if (name === "style") {
    for (const [key, one] of Object.entries(value)) element.style.setProperty(key, one);
  } else if (name === "data") {
    for (const [key, one] of Object.entries(value)) if (present(one)) element.dataset[key] = one;
  } else if (name.startsWith("aria-")) {
    element.setAttribute(name, value);
  } else if (PROPERTIES.has(name)) {
    element[name] = value;
  } else if (value !== false && (name !== "href" || LINK.test(value))) {
    element.setAttribute(name, value === true ? "" : value);
  }
}

/** Empties an element, then fills it. */
export function fill(element, ...children) {
  element.replaceChildren(...ready(children));
  return element;
}

/** Fills an element again. What had the focus in it gets it back: the same link, or the button
 *  of the same name. Else `next()`, which is its first link or button. */
export function refill(element, children, next = () => element.querySelector("a, button")) {
  const held = element.contains(document.activeElement) ? document.activeElement : null;
  const name = (one) => one.href ?? one.textContent;
  fill(element, children);
  if (!held) return;
  const same = (one) => one.tagName === held.tagName && name(one) === name(held);
  const all = [...element.querySelectorAll("a, button, summary")];
  (all.find(same) ?? next())?.focus({ preventScroll: true });
}

/** Writes a text when it is a new one: a screen reader only says what has changed. */
export function write(element, text) {
  if (element.textContent !== printed(text)) fill(element, text);
}

const ICONS = {
  met: "M5 12.5l4.5 4.5L19 7.5",
  not_met: "M6 6l12 12M18 6L6 18",
  unknown: "M8.5 9a3.5 3.5 0 1 1 5.2 3c-1.1.7-1.7 1.4-1.7 2.6M12 18.4v.1",
  down: "M12 5v14M6 13l6 6 6-6",
  up: "M12 19V5M6 11l6-6 6 6",
  right: "M5 12h14M13 6l6 6-6 6",
  left: "M19 12H5M11 6l-6 6 6 6",
  open: "M6 9l6 6 6-6",
  out: "M10 6H6v12h12v-4M13 5h6v6M19 5l-8 8",
  add: "M12 5v14M5 12h14",
  less: "M5 12h14",
  remove: "M7 7l10 10M17 7L7 17",
  undo: "M8 7l-4 4 4 4M4 11h10a5 5 0 0 1 0 10h-3",
  trash: "M5 7h14M10 4h4M7 7l1 13h8l1-13M10.5 11v5M13.5 11v5",
  note: "M5 19l1-4L16 5l3 3L9 18zM14 7l3 3",
  heart:
    "M12 20S4 15 4 9.3A4.3 4.3 0 0 1 12 7a4.3 4.3 0 0 1 8 2.3C20 15 12 20 12 20z",
  photo: "M4 8h3l2-3h6l2 3h3v11H4zM12 16.5a3.3 3.3 0 1 0 0-6.6 3.3 3.3 0 0 0 0 6.6z",
  pause: "M9 6v12M15 6v12",
  play: "M8 5.5v13l10-6.5z",
  again: "M19 12a7 7 0 1 1-2-4.9M19 4v4h-4",
  import: "M12 4v11M7 10l5 5 5-5M5 20h14",
  export: "M12 15V4M7 9l5-5 5 5M5 20h14",
  alert: "M12 4L2.8 20h18.4zM12 10v4.5M12 17.3v.1",
  info: "M12 21a9 9 0 1 0 0-18 9 9 0 0 0 0 18zM12 11v5.5M12 7.6v.1",
  search: "M10.5 17a6.5 6.5 0 1 0 0-13 6.5 6.5 0 0 0 0 13zM15.5 15.5L20 20",
  sun:
    "M12 16a4 4 0 1 0 0-8 4 4 0 0 0 0 8zM12 2.8v2M12 19.2v2M2.8 12h2M19.2 12h2M5.5 5.5l1.4 1.4" +
    "M17.1 17.1l1.4 1.4M5.5 18.5l1.4-1.4M17.1 6.9l1.4-1.4",
  moon: "M20 14.2A8.3 8.3 0 1 1 9.8 4a6.6 6.6 0 0 0 10.2 10.2z",
  keyboard: "M3 6h18v12H3zM7 10h.1M11 10h.1M15 10h.1M18 10h.1M8 14h8",
  map: "M3.5 6.5L9 4l6 2.5L20.5 4v13.5L15 20l-6-2.5L3.5 20zM9 4v13.5M15 6.5V20",
  car:
    "M4 16v-3.5l2-5h12l2 5V16M4 16h16M4 16v2.5h3V16M17 16v2.5h3V16M4.5 12.5h15M7.5 14.2h.1" +
    "M16.5 14.2h.1",
  walk:
    "M12.8 6a1.6 1.6 0 1 0 0-3.2 1.6 1.6 0 0 0 0 3.2zM12.5 8.5l-2.3 5.7 3.6 2.6 1.2 4.4" +
    "M10.2 14.2L8 21M7.5 12l1.4-2.8 3.6-.7 2 2.8 2.8.9",
};

/** A small drawing beside a word. Alone in a button, the button needs an `aria-label`. */
export function icon(name) {
  const line = h("path", { d: ICONS[name] });
  return h("svg", { class: "icon", viewBox: "0 0 24 24", "aria-hidden": "true" }, line);
}

/** `button("keep", "Garder", keep)`. `kind` adds classes, `more` other properties. */
export const button = (kind, words, onclick, more) =>
  h("button", { class: ["button", kind], type: "button", onclick, ...more }, words);

/** A link that looks like a button. `current`: it leads to what is already shown. */
export const link = (href, words, kind = null, current = false) =>
  h("a", { class: ["button", kind], href, "aria-current": current || null }, words);

/** What a link to another site needs: `h("a", outside(url), words)`. It opens in another tab, so
 *  that Scout stays open: a single one, even for a double click. The site is not told where the
 *  visit comes from. */
export const outside = (url) => ({
  href: url,
  target: "_blank",
  rel: "noreferrer noopener",
  onclick: (event) => event.detail > 1 && event.preventDefault(),
});

const DRAWINGS = {
  house:
    "M6 30L32 9l26 21M12 26v29h40V26M27 55V40h10v15" +
    "M18 34h6v7h-6zM41 34h6v7h-6zM45 19v-8h5v12",
  apartment:
    "M14 57V9h36v48M8 57h48M21 17h6v7h-6zM37 17h6v7h-6z" +
    "M21 30h6v7h-6zM37 30h6v7h-6zM28 57V44h8v13",
  building:
    "M8 57V21h20v36M28 57V8h28v49M4 57h56M14 28h8M14 36h8M14 44h8" +
    "M35 16h6M45 16h5M35 25h6M45 25h5M35 34h6M45 34h5M39 57V44h8v13",
  land:
    "M4 45c10-9 19-3 28-7s17-12 28-7M4 54c12-9 20-3 30-7s16-10 26-6" +
    "M8 35c8-6 14-3 21-6s12-9 20-7M40 23V9M40 9l11 4-11 4",
  other: "M8 57V22L32 9l24 13v35M8 57h48M18 57V34h28v23M18 42h28M18 49h28",
  search:
    "M28 48a20 20 0 1 0 0-40 20 20 0 0 0 0 40zM42.5 42.5L58 58" +
    "M18 28l10-8 10 8M21 26v11h14V26",
  sign: "M32 58V8M14 14h30l8 7-8 7H14zM50 34H22l-8 7 8 7h28z",
};

/** A line drawing, for a property without a photo or a page without content. */
export function drawing(name) {
  const line = h("path", { d: DRAWINGS[name] ?? DRAWINGS.other });
  return h("svg", { class: "drawing", viewBox: "0 0 64 64", "aria-hidden": "true" }, line);
}

// --- French wording ----------------------------------------------------------------------

const MONEY = new Intl.NumberFormat("fr-FR", {
  style: "currency",
  currency: "EUR",
  maximumFractionDigits: 0,
});
const NUMBER = new Intl.NumberFormat("fr-FR", { maximumFractionDigits: 1 });
const DAY = new Intl.DateTimeFormat("fr-FR", { weekday: "long", day: "numeric", month: "long" });
const DATE = new Intl.DateTimeFormat("fr-FR", { day: "numeric", month: "long", year: "numeric" });

/** « 350 000 € ». */
export const euros = (value) => MONEY.format(value);

/** « 1 250 », « 92,5 ». */
export const number = (value) => NUMBER.format(value);

/** « 92 m² ». */
export const area = (value) => `${number(value)}\u202fm²`;

/** « 80 % ». */
export const percent = (value) => `${number(value)}\u202f%`;

/** `count(3, "chambre")` is « 3 chambres ». `many` for an irregular plural. */
export const count = (value, one, many = `${one}s`) =>
  `${number(value)}\u00a0${value < 2 ? one : many}`;

const midnight = (moment) =>
  new Date(moment.getFullYear(), moment.getMonth(), moment.getDate());

/** « aujourd'hui », « hier », « demain », « mardi 1er décembre », « 3 mars 2025 ». */
export function day(iso) {
  const moment = new Date(iso);
  const apart = Math.round((midnight(moment) - midnight(new Date())) / 86_400_000);
  const near = { "-1": "hier", 0: "aujourd'hui", 1: "demain" }[apart];
  if (near) return near;
  return (Math.abs(apart) < 180 ? DAY : DATE).format(moment).replace(/(?<!\d)1 /, "1er ");
}

/** « hier », « le mardi 15 décembre »: `day` inside a sentence. */
export function dated(iso) {
  const words = day(iso);
  return /^(hier|demain|aujourd'hui)$/.test(words) ? words : `le ${words}`;
}

/** « 14 h 05 ». */
export function clock(iso) {
  const moment = new Date(iso);
  return `${moment.getHours()}\u00a0h\u00a0${String(moment.getMinutes()).padStart(2, "0")}`;
}

/** « aujourd'hui à 14 h 05 ». */
export const when = (iso) => `${day(iso)} à ${clock(iso)}`;

/** « jusqu'à 14 h 05 », « jusqu'à demain, 9 h 00 », « jusqu'au mardi 15 décembre ». */
function until(iso) {
  const words = day(iso);
  if (words === "aujourd'hui") return `jusqu'à ${clock(iso)}`;
  return words === "demain" ? `jusqu'à demain, ${clock(iso)}` : `jusqu'au ${words}`;
}

/** A date that programs can read too. `wording` is `day`, `dated`, `when` or `clock`. */
export const time = (iso, wording = when) => h("time", { datetime: iso }, wording(iso));

// --- The way in, and the API ---------------------------------------------------------------

const KEY = "scout-key";

/** An answer that isn't a success. `message` is French and may be shown as it is. */
export class Refusal extends Error {
  constructor(status, message, problems = []) {
    super(message);
    this.status = status;
    this.problems = problems;
  }
}

const SILENCE =
  "Le tableau de bord ne répond plus. Pour le rouvrir, tapez « scout start » dans un terminal.";

const PATIENCE = 30_000; // the loop may keep the database busy for ten seconds

async function send(address, { method = "GET", body, keepalive } = {}) {
  const headers = { Authorization: `Bearer ${localStorage.getItem(KEY) ?? ""}` };
  if (body !== undefined) headers["Content-Type"] = "application/json";
  let response;
  try {
    response = await fetch(`/api${address}`, {
      method,
      // What saves something is waited for: it may have been heard, and would be done twice.
      signal: method === "GET" ? AbortSignal.timeout(PATIENCE) : null,
      keepalive,
      headers,
      body: body === undefined ? undefined : JSON.stringify(body),
    });
  } catch {
    throw new Refusal(0, SILENCE);
  }
  if (response.status === 204) return null;
  const answer = await response.json().catch(() => undefined); // its end has not come
  if (response.ok && answer !== undefined) return answer;
  const status = response.ok ? 0 : response.status;
  throw new Refusal(status, answer?.message ?? SILENCE, answer?.problems);
}

const ticket = () => new URLSearchParams(location.hash.slice(1)).get("ticket");

/** Turns the ticket of the address, good once, into the key that this browser keeps. */
async function enter() {
  if (!ticket()) return;
  try {
    const { key } = await send("/session", { method: "POST", body: { ticket: ticket() } });
    if (key !== localStorage.getItem(KEY)) forget();
    localStorage.setItem(KEY, key);
  } catch (error) {
    if (error.status !== 403) throw error; // used, or too old: an earlier key may still do
  }
  history.replaceState(null, "", location.pathname + location.search);
}

/** Another key is another folder of Scout: the notes left here are about other properties. */
function forget() {
  sessionStorage.removeItem(LATE);
  for (const name of Object.keys(localStorage)) {
    if (name.startsWith("scout-")) localStorage.removeItem(name);
  }
}

const LATE = "scout-late"; // in this tab of the browser only
const RECENT = 60_000;

/** What was sent and had no answer yet, by this page or the one before it:
 *  `{ address: { at, method, body } }`. */
const unanswered = () => JSON.parse(sessionStorage.getItem(LATE)) ?? {};
const note = (all) => sessionStorage.setItem(LATE, JSON.stringify(all));

/** Notes a request until its answer, for the next page. Returns what forgets it. */
function untilAnswered(address, { method, body }) {
  const at = `${Date.now()} ${Math.random()}`;
  note({ ...unanswered(), [address]: { at, method, body } });
  return () => answered(address, at);
}

/** Unless the same address has been asked something else since. */
function answered(address, at) {
  const { [address]: last, ...others } = unanswered();
  if (last?.at === at) note(others);
}

/** Who decides and leaves at once may be ahead of the server: on a slow computer, the last wish
 *  comes after what this page asks for, which would show the one before. So it is said again
 *  first. Twice changes nothing. */
async function sayAgain() {
  const said = Object.entries(unanswered()).map(async ([address, { at, ...wish }]) => {
    const isRecent = Date.now() - parseInt(at) < RECENT;
    if (isRecent) await send(address, { ...wish, keepalive: true }).catch(() => {});
    answered(address, at);
  });
  // A dashboard that does not answer is said by the rest of the page.
  await Promise.race([Promise.all(said), new Promise((go) => setTimeout(go, 5_000))]);
}

let entered = null;
let locked = false;

/** Asks the API: `await api("/searches", { method: "POST", body })`. Throws a `Refusal`.
 *  With `keepalive`, a small request reaches it even if the page is closed meanwhile. */
export async function api(address, options) {
  const heard = options?.keepalive && untilAnswered(address, options);
  try {
    await (entered ??= enter().then(sayAgain));
  } catch (error) {
    entered = null; // the ticket was not used: the next call shows it again
    throw error;
  }
  try {
    return await send(address, options);
  } catch (error) {
    if (error.status === 401) showLocked();
    throw error;
  } finally {
    heard?.();
  }
}

/** `path("/estates", { id: 3, tab: null })` is « /estates?id=3 ». A list repeats its name. */
export function path(base, parameters) {
  const given = new URLSearchParams();
  for (const [name, value] of Object.entries(parameters)) {
    for (const one of [value].flat()) if (present(one)) given.append(name, one);
  }
  return given.size ? `${base}?${given}` : base;
}

/** What the address of the page asks for: `asked("id")`. */
export const asked = (name) => new URLSearchParams(location.search).get(name);

// --- The page -------------------------------------------------------------------------------

const PAGES = [
  ["/", "Nouveautés"],
  ["/suivi", "Suivi"],
  ["/baisses", "Baisses"],
  ["/recherche", h("span", { class: "mine" }, h("span", {}, "Ma "), "recherche")],
  ["/sources", "Sources"],
  ["/etat", "État"],
];

/** Draws the page: `render(main)` fills it, and may throw a `Refusal`, which is then shown.
 *  `shapes` are those of what it waits for, when a few lines of text look like nothing there. */
export function start(render, shapes = () => ["60%", "85%", "70%", "40%"].map(shape)) {
  const main = document.getElementById("main");
  main.tabIndex = -1;
  const links = PAGES.map(([address, name]) =>
    h("a", { href: address, "aria-current": address === location.pathname ? "page" : null },
      name, address === "/baisses" && lowered),
  );
  document.body.prepend(
    h("a", { class: "skip", href: "#main" }, "Aller au contenu"),
    h("header", { class: "top" },
      h("a", { class: "home", href: "/" }, mark(), "Scout"),
      h("nav", { "aria-label": "Pages" }, links),
      state,
      look,
    ),
    demo,
  );
  document.body.append(h("div", { class: "say" }, messages, alerts), spoken);
  addEventListener("keydown", ({ key }) => key === "Escape" && unsay());
  // What takes the place of a button or of a link was not there when the user aimed, nor was the
  // question that opens above it. The second click of a double click does not count for them, nor
  // does Enter when it is held down.
  let aimed = null;
  const around = (element) => element.closest("dialog");
  addEventListener("click", (event) => {
    if (event.detail < 2) aimed = event.target;
    else if (!aimed?.checkVisibility() || around(aimed) !== around(event.target)) {
      event.preventDefault();
      event.stopPropagation();
    }
  }, true);
  addEventListener("keydown", (event) => {
    const presses = event.key === "Enter" && event.target.matches("a, button");
    if (presses && event.repeat) event.preventDefault();
  });
  // Where the letters are wide, the bar may scroll: show the name of this page.
  const here = document.querySelector(".top [aria-current]");
  here?.scrollIntoView({ block: "nearest", inline: "center" });
  // The address of a new ticket, pasted in this tab, does not load the page again by itself.
  addEventListener("hashchange", () => ticket() && location.reload());
  document.addEventListener("scout-pair", pair);
  every(10_000, refreshStatus);
  const waiting = { class: "waiting stack", "aria-hidden": "true" };
  fill(main, h("div", waiting, h("h1", {}, pageName()), shapes()));
  return reload(main, render);
}

/** The extension of this browser, clicked on a page of Scout, asks it for the right to send the
 *  pages that the user looks at, and to do nothing else. The page asks the API in its place: the
 *  extension never holds the key. Texts alone go from one to the other: a `BrowserReceived`, then
 *  `scout-paired` with a `BrowserPaired` or `{ problem }`. */
async function pair({ detail }) {
  let answer;
  try {
    answer = await api("/browsers", { method: "POST", body: JSON.parse(detail) });
  } catch (error) {
    answer = { problem: wordsOf(error) };
  }
  document.dispatchEvent(new CustomEvent("scout-paired", { detail: JSON.stringify(answer) }));
}

const pageName = () => document.title.split(" · ")[0];

/** A grey shape, of this width, in place of words to come. */
export const shape = (width) =>
  h("div", { class: "skeleton", style: { width, height: "1.25rem" } });

/** A house whose round door is an eye. The same as icon.svg, in the colours of the page. */
function mark() {
  const square =
    "M6.5 0h11A6.5 6.5 0 0 1 24 6.5v11a6.5 6.5 0 0 1-6.5 6.5h-11A6.5 6.5 0 0 1 0 17.5" +
    "v-11A6.5 6.5 0 0 1 6.5 0z";
  const house = "M12 4.6 19 10v8.2a1.3 1.3 0 0 1-1.3 1.3H6.3A1.3 1.3 0 0 1 5 18.2V10z" +
    "M12 16.4a2.9 2.9 0 1 0 0-5.8 2.9 2.9 0 0 0 0 5.8z";
  return h("svg", { viewBox: "0 0 24 24", width: 28, height: 28, "aria-hidden": "true" },
    h("path", { d: square, fill: "var(--ink)" }),
    h("path", { d: house, fill: "var(--paper)", "fill-rule": "evenodd" }),
  );
}

/** Draws again, for instance after a change. What was there stays until `render` fills it.
 *  When it takes away what had the focus, the keyboard goes on from the title of the page. */
export async function reload(main, render) {
  const held = main.contains(document.activeElement);
  let failed = false;
  main.setAttribute("aria-busy", "true");
  try {
    await render(main);
  } catch (error) {
    if (!locked) {
      fill(main, h("div", { class: "stack" }, h("h1", {}, pageName()), problem(error, again)));
      failed = true;
    }
  } finally {
    main.removeAttribute("aria-busy");
  }
  if (held && !main.contains(document.activeElement)) {
    const next = main.querySelector(failed ? "button" : "h1") ?? main;
    if (!failed) next.tabIndex = -1;
    next.focus();
  }

  async function again() {
    await reload(main, render);
    refreshStatus(); // the top bar may have said that the dashboard was silent
  }
}

function showLocked() {
  if (locked) return;
  locked = true;
  state.remove();
  const title = h("h1", { tabindex: -1 }, "Ouvrez Scout depuis votre terminal");
  fill(
    document.getElementById("main"),
    h("div", { class: "empty" },
      drawing("sign"),
      title,
      h("p", {}, "Votre tableau de bord ne s'ouvre qu'à vous. Ce navigateur n'a pas sa clé."),
      h("p", {},
        "Dans un terminal, tapez ",
        h("code", {}, "scout start"),
        " : cette page s'ouvrira de nouveau, avec la clé.",
      ),
    ),
  );
  title.focus();
}

/** What went wrong, with a way to try again. */
export function problem(error, retry) {
  const again = { class: "button small", type: "button", onclick: retry };
  return notice("alert", h("p", {}, wordsOf(error)), retry && h("button", again, "Réessayer"));
}

function wordsOf(error) {
  if (error instanceof Refusal) return error.message;
  console.error(error);
  return "Cette page a rencontré un problème. Rechargez-la, puis réessayez.";
}

/** A message in the page. `kind`: "info", "new" or "alert". */
export function notice(kind, content, ...actions) {
  return h("div", { class: ["notice", kind], role: kind === "alert" ? "alert" : null },
    icon(kind === "alert" ? "alert" : "info"),
    h("div", {}, content),
    actions,
  );
}

/** A page or a list with nothing in it: says why, and what to do. */
export function empty(picture, title, text, ...actions) {
  return h("div", { class: "empty" },
    drawing(picture),
    h("h2", {}, title),
    h("p", { class: "soft" }, text),
    actions.flat().some(present) && h("div", { class: "row" }, actions),
  );
}

// Both are in the page from the start: a screen reader only says what enters them later.
const messages = h("div", { role: "status" });
const alerts = h("div", { role: "alert" });

/** A short message at the bottom. It leaves by itself, unless the pointer is on it. An `alert`
 *  stays until the user closes it, or tries again: it may take time to read. */
export function say(text, { alert = false } = {}) {
  const before = document.activeElement;
  const close = () => {
    unsay();
    before.focus({ preventScroll: true });
  };
  const line = h("div", { class: "pill" },
    alert && icon("alert"),
    h("p", {}, text),
    alert && button("small", "Fermer", close),
  );
  unsay();
  (alert ? alerts : messages).append(line);
  const leave = () => (line.matches(":hover") ? setTimeout(leave, 1000) : line.remove());
  if (!alert) setTimeout(leave, 5_000);
}

/** Also what Escape does: a message may hide what the keyboard is on. */
function unsay() {
  messages.replaceChildren();
  alerts.replaceChildren();
}

/** Says to a screen reader what the others see at a glance: `const tell = teller()`, with the
 *  page, for only what enters the line later is said. */
export function teller() {
  const quiet = h("p", { class: "hidden-text", role: "status" });
  document.body.append(quiet);
  return (text) => fill(quiet, text);
}

/** What is wrong with a field, to be put under it: `blame(text)` says it, until one types.
 *  `mend(text)` also takes the user there. */
export function errorLine(input) {
  const element = h("p", { class: "error", id: `${input.id}-error`, hidden: true });
  const known = input.getAttribute("aria-describedby");
  input.setAttribute("aria-describedby", known ? `${known} ${element.id}` : element.id);
  const blame = (text) => {
    if (spoken.textContent === element.textContent) fill(spoken); // no longer true
    element.hidden = !text;
    fill(element, text);
    input.ariaInvalid = text ? "true" : null;
  };
  const mend = (text) => {
    blame(text);
    // Whoever pressed Enter was there already: the focus would have nothing read to them.
    if (document.activeElement === input) fill(spoken, text);
    input.focus();
  };
  input.addEventListener("input", () => blame(null));
  return { element, blame, mend };
}

/** Runs an action of the user: the button waits, a failure is said. True when it went well. */
export async function attempt(button, action) {
  if (button?.ariaBusy === "true") return false;
  alerts.replaceChildren(); // the failure of the last try, which this one may mend
  if (button) button.ariaBusy = "true";
  try {
    await action();
    return true;
  } catch (error) {
    if (!locked) say(wordsOf(error), { alert: true });
    return false;
  } finally {
    if (button) button.ariaBusy = null;
  }
}

/** For a button that takes back what it did when it is pressed again: a double click would do
 *  nothing. `button(null, "Trop cher", once(explain))`. */
export const once = (action) => (event) => event.detail < 2 && action(event);

/** Asks before what can't be undone: `if (await confirmed("Supprimer ?", why, "Supprimer"))`. */
export function confirmed(title, text, label) {
  return new Promise((resolve) => {
    const closed = () => {
      dialog.remove();
      resolve(dialog.returnValue === "yes");
    };
    const words = { "aria-labelledby": "confirm-title", "aria-describedby": "confirm-text" };
    const dialog = h("dialog", { class: "dialog", role: "alertdialog", ...words, onclose: closed },
      h("form", { method: "dialog", class: "stack" },
        h("h2", { id: "confirm-title" }, title),
        h("p", { id: "confirm-text" }, text),
        h("div", { class: "row" },
          h("button", { class: "button danger", value: "yes" }, label),
          h("button", { class: "button", value: "no", autofocus: true }, "Annuler"),
        ),
      ),
    );
    document.body.append(dialog);
    dialog.showModal();
  });
}

// --- Between the tabs of the browser ------------------------------------------------------------

const others = new BroadcastChannel("scout");

/** Tells the other tabs what the user has just decided of a property: `{ id, wanted, note }`,
 *  where `wanted` is `{ choice, reason }`, or null when it is to be sorted again. */
export const tellOthers = (news) => others.postMessage(news);
export const onOthers = (hear) =>
  others.addEventListener("message", ({ data }) => hear(data));

// --- Light or dark ---------------------------------------------------------------------------

const LOOK = "look"; // not « scout-… »: a taste is kept when the folder of Scout is another one
const byNight = matchMedia("(prefers-color-scheme: dark)");

/** « light », « dark », or `null` when the pages look like the rest of the computer. */
export const chosenLook = () => document.documentElement.dataset.look ?? null;

/** Every page that is open follows: the other tabs hear of it from the browser. */
export function chooseLook(chosen) {
  if (chosen) localStorage.setItem(LOOK, chosen);
  else localStorage.removeItem(LOOK);
  dispatchEvent(new StorageEvent("storage", { key: LOOK }));
}

/** Its name says what a click does, its drawing too: a sun when it is dark. */
const look = h("button", {
  class: "look",
  type: "button",
  onclick: () => chooseLook(isDark() ? "light" : "dark"),
});
const isDark = () => (chosenLook() ?? (byNight.matches ? "dark" : "light")) === "dark";
function drawLook() {
  const words = isDark() ? "Passer en clair" : "Passer en sombre";
  look.ariaLabel = look.title = words;
  fill(look, icon(isDark() ? "sun" : "moon"));
}
drawLook();
addEventListener("storage", ({ key }) => [LOOK, null].includes(key) && drawLook());
byNight.addEventListener("change", drawLook);

// --- How Scout is doing ----------------------------------------------------------------------

const state = h("a", { class: "state", href: "/etat" }, "…");
const lowered = h("span", { class: "fresh" });
const spoken = h("p", { class: "hidden-text", role: "status" });
const demo = h("aside", { class: "demo", "aria-label": "Démonstration", hidden: true },
  "Démonstration : ces annonces et leurs photos sont inventées. Tout s'efface à la fin.");
const watchers = new Set();
let lastStatus = null;
let lastAsked = 0; // when its question was, for two may cross

/** Calls `show(status)` now if it is known, then every ten seconds. See `StatusSent`.
 *  `status.silent` is true when the dashboard has stopped answering since. `status.askedAt` is a
 *  `performance.now()`: what the user changed after it is not in there. */
export function onStatus(show) {
  watchers.add(show);
  if (lastStatus?.version) show(lastStatus);
}

/** Asks at once, for instance after a request to the loop. */
export async function refreshStatus() {
  const askedAt = performance.now();
  let status;
  try {
    status = { ...(await api("/status")), askedAt };
  } catch (error) {
    if (locked) return;
    status = { ...lastStatus, silent: true };
  }
  if (askedAt < lastAsked) return; // a later question has had its answer: this one is too old
  lastAsked = askedAt;
  lastStatus = status;
  const [kind, words, address = "/etat", end = ""] = stateOf(lastStatus);
  // The page « État » says it by itself.
  const isNews = ![undefined, kind].includes(state.dataset.state) && location.pathname !== "/etat";
  if (isNews) fill(spoken, lastStatus.silent ? SILENCE : `${words}${end}.`);
  state.dataset.state = kind;
  state.href = address;
  state.title = lastStatus.sentence ?? "";
  if (state.textContent !== printed(words + end)) {
    fill(state, h("span", {}, words, h("span", { class: "end" }, end)));
  }
  demo.hidden = !lastStatus.demo;
  tellDrops(lastStatus.new_drops);
  if (lastStatus.version) for (const show of watchers) show(lastStatus);
}

/** Beside « Baisses » in the menu: how many homes cost less, and were not seen since. */
function tellDrops(many = 0) {
  if (lowered.textContent === (many ? `${number(many)}${newDrops(many)}` : "")) return;
  fill(lowered, many > 0 && [
    h("span", { class: "count new" }, number(many)),
    h("span", { class: "hidden-text" }, newDrops(many)),
  ]);
}

const newDrops = (many) => (many > 1 ? " nouvelles" : " nouvelle");

/** Runs `action` now, then regularly, but only while the page can be seen. */
function every(milliseconds, action) {
  let next = null;
  let running = false;
  const turn = async () => {
    clearTimeout(next);
    if (running || locked || document.hidden) return;
    running = true;
    try {
      await action();
    } catch (error) {
      wordsOf(error); // the top bar already says that the dashboard is silent
    }
    running = false;
    next = setTimeout(turn, milliseconds);
  };
  document.addEventListener("visibilitychange", turn);
  turn();
}

/** « running », « partly », « paused », « trouble » or « stopped », the few words of the top bar,
 *  the page that says more, and when it ends, which is left out where there is no room for it. A
 *  site in trouble is no alarm as long as Scout reads the others. */
function stateOf(status) {
  if (status.silent) return ["trouble", "Ne répond plus"];
  if (!status.alive) return ["stopped", "Scout est arrêté"];
  if (status.status === "paused") {
    return ["paused", "En pause", "/etat", status.resume_at && ` ${until(status.resume_at)}`];
  }
  if (status.lacks === "search") return ["paused", "Aucune recherche", "/recherche"];
  if (status.lacks === "site") return ["paused", "Sites éteints", "/sources"];
  const { problems, unread, sites, searching, reading } = status;
  if (problems.length > unread.length) return ["trouble", count(problems.length, "problème")];
  if (unread.length && unread.length === sites.length) {
    return ["trouble", "Aucun site lu", "/sources"];
  }
  if (searching) return ["running", "Recherche en cours"];
  if (!unread.length) return ["running", reading ? "Claude lit des annonces" : "En marche"];
  return ["partly", `En marche, sauf ${count(unread.length, "site")}`, "/sources"];
}

/** Leaves a request to the loop, « pause », « resume » or « run_now », and gives its answer. */
export async function ask(kind) {
  const { id } = await api("/controls", { method: "POST", body: { kind } });
  return answerTo(id);
}

/** The answer of the loop to a request, or null when it takes more than half a minute. */
export async function answerTo(id) {
  for (let turn = 0; turn < 30; turn += 1) {
    await new Promise((resolve) => setTimeout(resolve, 1000));
    const { answer } = await api(`/controls/${id}`);
    if (answer) {
      refreshStatus();
      return answer;
    }
  }
  return null;
}

// --- A field that proposes --------------------------------------------------------------------

let suggestions = 0;

/** Makes a text field propose while the user types: towns, for instance.
 *
 *     const town = suggest(h("input", { id: "town" }), {
 *       find: (text) => api(path("/towns", { text })),
 *       label: (town) => town.label,
 *       choose: (town) => add(town),
 *     });
 *     field.append(town.element);
 *
 * - `find(text)` gives a list, or the promise of one. `null` closes the list.
 * - `choose(found)` gets the one that is picked. The field is emptied first.
 * - Arrows move, Enter picks and never sends the form, Escape closes. For whoever types faster
 *   than the answers come, Enter first waits for the right ones: « Nant » is a town too.
 * - `none` is said when nothing is found.
 * - `propose(list)` shows a list that was found another way, on the click of a button.
 */
export function suggest(input, { find, label, choose, none = "Rien à ce nom.", least = 2 }) {
  const id = `suggest-${(suggestions += 1)}`;
  // Not on the way of Tab, even when it is long enough to scroll.
  const about = { id, role: "listbox", "aria-label": "Propositions", tabindex: -1 };
  const list = h("ul", { ...about, hidden: true });
  const told = h("p", { class: "hidden-text", role: "status" });
  let found = [];
  let typed = "";
  let active = -1;
  let turn = 0;
  let wait = null;

  const close = () => {
    clearTimeout(wait);
    turn += 1; // an answer still on its way is forgotten
    found = [];
    active = -1;
    list.hidden = true;
    input.setAttribute("aria-expanded", "false");
    input.removeAttribute("aria-activedescendant");
  };
  const point = (index) => {
    active = index;
    [...list.children].forEach((line, i) => line.setAttribute("aria-selected", i === index));
    input.setAttribute("aria-activedescendant", `${id}-${index}`);
    list.children[index].scrollIntoView({ block: "nearest" });
  };
  const pick = (index) => {
    const picked = found[index];
    close();
    input.value = "";
    fill(told);
    choose(picked);
    // The arrows may have scrolled the page to show the last proposals.
    if (document.activeElement === input) input.scrollIntoView({ block: "nearest" });
  };
  const propose = (answer, text = input.value.trim()) => {
    close();
    if (!answer) return;
    found = answer;
    typed = text;
    const lines = found.map((one, index) =>
      h("li", { id: `${id}-${index}`, role: "option", onclick: () => pick(index) }, label(one)),
    );
    const nothing = { role: "option", class: "soft", "aria-disabled": "true" };
    fill(list, lines.length ? lines : h("li", nothing, none));
    fill(told, lines.length ? count(lines.length, "proposition") : none);
    list.hidden = false;
    input.setAttribute("aria-expanded", "true");
    if (lines.length) point(0);
  };
  const look = async () => {
    const text = input.value.trim();
    if (text.length < least) return propose(null);
    const mine = (turn += 1);
    let answer = null;
    try {
      answer = await find(text);
    } catch (error) {
      if (mine === turn && !locked) say(wordsOf(error), { alert: true });
    }
    if (mine === turn) propose(answer, text);
  };

  Object.entries({
    role: "combobox",
    autocomplete: "off",
    spellcheck: "false",
    "aria-autocomplete": "list",
    "aria-expanded": "false",
    "aria-controls": id,
  }).forEach(([name, value]) => input.setAttribute(name, value));
  input.addEventListener("input", () => {
    clearTimeout(wait);
    turn += 1; // the answer on its way is for another text
    wait = setTimeout(look, 150);
  });
  input.addEventListener("keydown", (event) => {
    if (event.isComposing) return;
    const moves = { ArrowDown: 1, ArrowUp: found.length - 1 };
    const isRight = found.length && typed === input.value.trim();
    if (event.key === "Enter") isRight ? pick(active) : look();
    else if (event.key in moves && found.length) point((active + moves[event.key]) % found.length);
    else if (event.key === "Escape" && !list.hidden) close();
    else return;
    event.preventDefault();
  });
  input.addEventListener("blur", close);
  list.addEventListener("mousedown", (event) => event.preventDefault()); // the field keeps focus

  return { element: h("div", { class: "suggest" }, input, list, told), propose, close };
}
