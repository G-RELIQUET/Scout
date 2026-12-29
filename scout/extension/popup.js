/** What a click on the icon of Scout does, at once:
 *
 *  - on a page of Scout, it asks for the right to send pages;
 *  - on any other, it sends the one on the screen to Scout, on this computer, and says its answer.
 *
 *  Nothing runs without this click, and the manifest lets nothing go anywhere else.
 */

const browser = globalThis.browser ?? globalThis.chrome; // Firefox, then the others

/** What to say above the reason that Scout gives for taking nothing. */
const REFUSED = {
  401: "À relier de nouveau",
  409: "Pas sur ce site",
  422: "Rien à envoyer ici",
};

setTimeout(() => {
  const words = document.querySelector(".waiting p"); // none, once there is an answer
  if (!words) return;
  words.textContent = printed("C'est plus long que d'habitude. Gardez cette fenêtre ouverte.");
}, 4_000);

const [tab] = await browser.tabs.query({ active: true, currentWindow: true });
// No address: a page that the browser keeps for itself, or one that is not there yet.
const { hostname, origin } = new URL(tab.url || "about:blank");
say(...(await (hostname === "127.0.0.1" ? pair(origin) : send())));

/** Gives a title and a sentence, for `say`. So does `send`. */
async function pair(server) {
  const { paired, problem } = (await inPage(askForTheRight, server, nameOf(navigator))) ?? {};
  if (paired) {
    return [
      "C'est relié",
      "Quand une annonce vous intéresse sur un site, cliquez sur cette icône : Scout la reçoit" +
        " aussitôt.",
    ];
  }
  if (problem) return ["Pas encore relié", problem];
  return [
    "Scout ne répond pas",
    "Si cette page est votre tableau de bord, rechargez-la, puis cliquez de nouveau sur cette" +
      " icône.",
  ];
}

async function send(wordsAlone = false) {
  const { server, token } = await browser.storage.local.get(["server", "token"]);
  if (!token) {
    return [
      "Reliez d'abord Scout",
      "Ouvrez votre tableau de bord, la page où Scout montre vos annonces, puis cliquez de" +
        " nouveau sur cette icône. Une seule fois suffit.",
    ];
  }
  const seen = await inPage(readPage, wordsAlone);
  if (!seen) {
    return [
      "Rien à envoyer ici",
      "Scout ne peut pas lire cette page. Ouvrez l'annonce d'un bien à vendre, attendez qu'elle" +
        " s'affiche, puis recommencez.",
    ];
  }
  if (tab.url.length > 4_000) { // as much as Scout takes
    return [
      "Adresse trop longue",
      "Scout ne peut pas recevoir cette page. Copiez le texte de l'annonce, puis collez-le dans" +
        " « Ajouter une annonce », sur votre tableau de bord.",
    ];
  }
  // Half of an emoji, which is what a cut may leave, would have the whole page refused.
  const [title, html] = [tab.title.slice(0, 300), seen.html].map((text) => text.toWellFormed());
  const page = JSON.stringify({ url: tab.url, title, html });
  const mark = String(new Uint8Array(await hashOf(token + page))); // nothing of it stays here
  if (await wasSent(mark)) return ["Déjà envoyée", "Scout a reçu cette page il y a un instant."];
  const answer = await deliver(server, token, page);
  if (!answer) {
    return [
      "Scout ne répond pas",
      "Rouvrez votre tableau de bord : tapez « scout start » dans un terminal. Quand il" +
        " s'affiche, cliquez de nouveau sur cette icône.",
    ];
  }
  if (answer.status === 413 && !wordsAlone) return send(true);
  if (!answer.taken) return [REFUSED[answer.status] ?? "Pas envoyée", answer.message];
  await browser.storage.session.set({ sent: { mark, at: Date.now() } });
  const less = " Cette page est très longue : seul son texte est parti, sans ses photos.";
  return ["C'est envoyé", answer.message + (seen.whole ? "" : less)];
}

/** What Scout says of a page. Null when nobody answers, or when somebody else does.
 *
 *  When Scout has stopped, any program of this computer may listen at its address. So before the
 *  page and the token go there, whoever listens has to show that they know this token: by what it
 *  makes of an address and of words drawn at random. */
async function deliver(server, token, page) {
  const asked = crypto.randomUUID();
  const proofs = (await ask(server, "proofs", JSON.stringify({ asked })))?.said?.proofs;
  if (!Array.isArray(proofs)) return null;
  if (!proofs.includes(await proofOf(token, `${new URL(server).host} ${asked}`))) {
    return {
      taken: false,
      status: 401,
      message: "Ce navigateur n'est plus relié à Scout. Ouvrez votre tableau de bord, puis" +
        " cliquez de nouveau sur cette icône.",
    };
  }
  const answer = await ask(server, "pages", page, { Authorization: `Bearer ${token}` });
  const message = answer?.said?.message;
  return message ? { taken: answer.ok, status: answer.status, message } : null;
}

/** Null when nothing comes that can be read. */
async function ask(server, what, body, headers = {}) {
  try {
    const reply = await fetch(`${server}/api/${what}`, {
      method: "POST",
      headers: { "Content-Type": "application/json", ...headers },
      body,
      signal: AbortSignal.timeout(30_000), // the longest page takes Scout a second or two
    });
    return { ok: reply.ok, status: reply.status, said: await reply.json() };
  } catch {
    return null;
  }
}

/** The same as `Browsers.proofs`: Scout only keeps a hash of the token. */
async function proofOf(token, words) {
  const kind = { name: "HMAC", hash: "SHA-256" };
  const key = await crypto.subtle.importKey("raw", await hashOf(token), kind, false, ["sign"]);
  const signed = await crypto.subtle.sign("HMAC", key, new TextEncoder().encode(words));
  const written = (byte) => byte.toString(16).padStart(2, "0");
  return [...new Uint8Array(signed)].map(written).join("");
}

function hashOf(text) {
  return crypto.subtle.digest("SHA-256", new TextEncoder().encode(text));
}

/** The popup may be closed before its answer is read. Opened again on the same page, it says that
 *  Scout has it. After a minute, or once the page has changed, it is sent again. */
async function wasSent(mark) {
  const { sent } = await browser.storage.session.get("sent");
  return sent?.mark === mark && Date.now() - sent.at < 60_000;
}

// --- In the page on the screen ----------------------------------------------------------------

/** What `act` gives there. Nothing when the browser keeps the page for itself (its settings, its
 *  shop, an error), or when the page is still not there after ten seconds. */
async function inPage(act, ...args) {
  const late = new Promise((_, refuse) => setTimeout(refuse, 10_000));
  const run = browser.scripting.executeScript({ target: { tabId: tab.id }, func: act, args });
  try {
    const [{ result }] = await Promise.race([run, late]);
    return result;
  } catch {
    return null;
  }
}

/** Runs in a page of Scout, which asks in our place: see `pair` in its `base.js`. What it is given
 *  is kept from there, for the popup may be closed before the answer comes. This extension always
 *  takes the same name: paired again, it is the same browser. It never shows the token it has. */
async function askForTheRight(server, name) {
  const { local } = (globalThis.browser ?? globalThis.chrome).storage;
  const ask = async () => {
    const { extension = crypto.randomUUID() } = await local.get("extension");
    await local.set({ extension });
    const answer = new Promise((resolve) => {
      const hear = async ({ detail }) => {
        const { token, problem } = JSON.parse(detail);
        if (token) await local.set({ server, token });
        resolve({ paired: Boolean(token), problem });
      };
      document.addEventListener("scout-paired", hear, { once: true });
      setTimeout(resolve, 5_000, null); // the page of another program
    });
    const detail = JSON.stringify({ name, extension });
    document.dispatchEvent(new CustomEvent("scout-pair", { detail }));
    return answer;
  };
  // Clicked again before the answer, it waits for the same one. This is kept where the extension
  // alone looks: a lock belongs to the page, and Firefox does not let it wait for an extension.
  globalThis.scoutAnswers ??= ask().finally(() => delete globalThis.scoutAnswers);
  return globalThis.scoutAnswers;
}

/** Runs in the page that the user is looking at. Null for a PDF or a photo, that the browser shows
 *  in a page of its own.
 *
 *  All is done on a copy, in a document apart: there, no picture is asked of the site again and
 *  none of its scripts wakes up. The page itself never changes. Its scripts may hold the account
 *  of the user, and its fields what they have typed: neither goes, but for the data that the site
 *  writes for search engines. */
function readPage(wordsAlone) {
  if (!document.contentType.includes("html")) return null;
  const typed = '[contenteditable]:not([contenteditable="false" i])'; // a field that a site made
  if (!wordsAlone) {
    const apart = document.implementation.createHTMLDocument("");
    const copy = apart.importNode(document.documentElement, true);
    // Many a page keeps a window closed that says « cette annonce n'est plus disponible ». Without
    // its styles, Scout would not know that nobody sees it.
    const drawn = "body :not(script)";
    const copied = copy.querySelectorAll(drawn);
    const holdsWords = (node) => node.nodeType === Node.TEXT_NODE && node.data.trim();
    document.querySelectorAll(drawn).forEach((one, at) => {
      if (![...one.childNodes].some(holdsWords)) return;
      if (one.checkVisibility({ visibilityProperty: true, opacityProperty: true })) return;
      copied[at].setAttribute("data-scout-unseen", "");
    });
    const leftOut =
      'script:not([type*="ld+json" i]), style, svg, iframe, noscript, template, input, textarea,' +
      ` select, ${typed}, canvas, video, audio, object, embed`;
    for (const one of copy.querySelectorAll(leftOut)) one.remove();
    const comments = apart.createNodeIterator(copy, NodeFilter.SHOW_COMMENT);
    for (let one; (one = comments.nextNode()); ) one.remove();
    const html = copy.outerHTML;
    if (html.length <= 2_000_000) return { html, whole: true }; // as much as Scout takes
  }
  const linesOf = (element) => element.innerText.split("\n").filter((line) => line.trim());
  const theirs = new Set([...document.querySelectorAll(typed)].flatMap(linesOf));
  const escaped = (line) => line.replace(/[&<>]/g, (sign) => `&#${sign.charCodeAt()};`);
  const lines = linesOf(document.body).filter((line) => !theirs.has(line));
  const html = lines.map((line) => `<p>${escaped(line)}</p>`).join("");
  return { html: html.slice(0, 1_000_000), whole: false }; // in bytes, never too much for Scout
}

// --- Words ------------------------------------------------------------------------------------

/** « Chrome sur Mac »: how the user will know this browser among those that Scout lists. Exported
 *  for its test. */
export function nameOf({ userAgentData, userAgent }) {
  const brands = userAgentData?.brands.map(({ brand }) => brand).join() || userAgent;
  const system = (userAgentData?.platform || userAgent).replace("mac", "Mac");
  const first = (names, text) => names.find((name) => text.includes(name));
  const name = first(["Edge", "Brave", "Opera", "Firefox", "Chrome", "Chromium"], brands);
  const on = first(["Mac", "Windows", "Linux"], system);
  return (name ?? "Navigateur") + (on ? ` sur ${on}` : "");
}

function say(title, text) {
  const status = document.querySelector("[role=status]");
  status.classList.remove("waiting");
  status.querySelector("h1").textContent = printed(title);
  status.querySelector("p").textContent = printed(text);
}

/** A text as French prints it. The same as in the `base.js` of the dashboard. */
function printed(text) {
  return text
    .replace(/«[^»]{1,20}»/g, (quote) => quote.replaceAll(" ", "\u00a0"))
    .replace(/ (?=[:;?!»])|(?<=«) |(?<=(?:^|\s)à|\s:) (?=\d)/g, "\u00a0")
    .replace(/(?<=\p{L})'(?=[\p{L}\d«])/gu, "’");
}
