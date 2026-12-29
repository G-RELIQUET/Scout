/** « Premiers pas »: what to do on the first day. Nothing is asked twice: each step is checked by
 *  itself once it is done, wherever the user did it, and the page may be left at any moment. */
import { api, fill, h, icon, link, onStatus, percent, refill, start } from "/static/base.js";
import { switches } from "/static/switches.js";

const FIRST = " La première fois, comptez quelques minutes pour les annonces.";

/** One step. `show({ done, says, ways })` changes it, and touches nothing when it is the same.
 *  `still`: done, it keeps all its lines, for what the user has just clicked is under them. */
function step(rank, title, about, { optional = false, still = false } = {}) {
  const mark = h("span", { class: "mark", "aria-hidden": "true" }, rank);
  const known = h("span", { class: "hidden-text" });
  const says = h("p", { class: "text", role: "status" });
  const ways = h("div", { class: "row" });
  const tag = optional && h("span", { class: "tag" }, "Facultatif");
  const heading = h("h2", { tabindex: -1 }, title, known, tag);
  const why = h("p", { class: "text soft" }, about);
  const content = h("div", { class: "stack" }, heading, why, says, ways);
  const element = h("li", {}, mark, content);
  let last = null;
  const show = (now) => {
    const drawn = JSON.stringify([now.done, now.says, now.ways]);
    if (drawn === last) return;
    last = drawn;
    element.toggleAttribute("data-done", now.done);
    fill(mark, now.done ? icon("met") : rank);
    fill(known, now.done && "\u00a0: c'est fait");
    why.hidden = now.done && !still; // it has been read
    if (tag) tag.hidden = now.done && !still;
    fill(says, now.says);
    refill(ways, (now.ways ?? []).map((way) => link(...way)), () => heading);
  };
  return { element, content, show };
}

function claude({ silent, alive, mute, gauge, brain_problem }) {
  if (silent || !alive) {
    return { done: false, says: "Scout est arrêté. Dans un terminal, tapez « scout start »." };
  }
  if (mute) {
    const ways = [["/etat", "Voir quoi faire"]];
    return { done: false, says: "Scout ne donne plus de nouvelles.", ways };
  }
  if (brain_problem) return { done: false, says: brain_problem };
  if (gauge) return { done: true, says: "Claude est connecté." };
  return { done: false, says: "Scout vérifie la connexion. Comptez une minute." };
}

/** `isKept`: there is a search, that runs or that the user has stopped. */
function whereItStops({ five_hour_max_percent: fiveHours, weekly_max_percent: week }) {
  return fiveHours === week
    ? `À ${percent(week)} de la limite de 5 heures ou de celle de la semaine`
    : `À ${percent(fiveHours)} de la limite de 5 heures, ou à ${percent(week)} de celle de la semaine`;
}

function search({ silent, status, lacks, looked }, isKept) {
  if (lacks === "search") {
    const says = isKept && "Votre recherche est arrêtée.";
    const words = isKept ? "Reprendre ma recherche" : "Décrire ma recherche";
    return { done: false, says, ways: [["/recherche", words, "main"]] };
  }
  const isFirst = !silent && status === "running" && !lacks && !looked;
  return {
    done: true,
    says: `Votre recherche est enregistrée.${isFirst ? FIRST : ""}`,
    ways: [["/recherche", "La modifier"]],
  };
}

function alerts(box) {
  const ways = (words) => [["/sources#grands-sites", words], ["/ajouter", "Voir l'extension"]];
  if (!box) return { done: false, ways: ways("Brancher mes alertes") };
  if (box.problem) return { done: false, says: box.problem, ways: ways("Voir ma boîte") };
  return { done: true, says: "Votre boîte aux alertes est branchée.", ways: ways("La voir") };
}

/** What the steps look at beside `/status`. */
const askTheRest = () => Promise.all([api("/searches"), api("/mailbox")]);

start(async (main) => {
  const on = new Set(); // the switches that are
  let last = null; // the fourth step, which has none in the demonstration
  const heard = (address, enabled) => {
    if (enabled) on.add(address);
    else on.delete(address);
    last?.show({ done: on.size > 0 });
  };
  const [status, first, toggles] = await Promise.all([
    api("/status"), // a failure is shown in place of the page, with a retry
    askTheRest(),
    switches(["/autostart", "/notices"], heard),
  ]);
  const steps = [
    step(1, "Claude lit les annonces pour vous",
      `Scout se sert de l'abonnement Claude que vous payez déjà. ${whereItStops(status)}, il` +
      " s'arrête tout seul et vous laisse le reste. Ces pourcentages se règlent dans" +
      " «\u00a0État\u00a0»."),
    step(2, "Dites ce que vous cherchez",
      "Un type de bien, un endroit, un budget. Une phrase suffit\u00a0: Claude remplit le" +
      " formulaire, et vous le corrigez."),
    step(3, "Ajoutez Leboncoin, SeLoger, PAP et Bien'ici",
      "Ces sites interdisent les robots. Scout lit à la place les alertes qu'ils vous envoient," +
      " dans une boîte mail réservée à cela. Une annonce vous plaît sur l'un de ces sites\u00a0?" +
      " Envoyez-la en un clic avec l'extension.", { optional: true }),
  ];
  if (toggles.length) {
    const about = "Chacun de ces réglages se coupe d'un clic, ici ou dans la page « État ».";
    last = step(4, "Laissez Scout veiller", about, { optional: true, still: true });
    last.content.append(...toggles);
    last.show({ done: on.size > 0 });
    steps.push(last);
  }
  const end = h("div", { class: "row" });
  let ready = null;
  const update = (now, [searches, box]) => {
    const asked = now.lacks !== "search";
    steps[0].show(claude(now));
    steps[1].show(search(now, searches.length > 0));
    steps[2].show(alerts(box));
    if (ready === asked) return;
    ready = asked;
    refill(end, link("/", "Voir les nouveautés", asked ? "main" : null));
  };
  let rest = first;
  let turn = 0;
  /** The user may have done a step in another tab. An answer that comes late is left aside. */
  const follow = async (now) => {
    const mine = ++turn;
    const found = await askTheRest().catch(() => rest); // the top bar says what goes wrong
    if (mine === turn) update(now, (rest = found));
  };
  fill(main,
    h("div", { class: "stack" },
      h("h1", {}, "Bienvenue"),
      h("p", { class: "lead" }, "Deux étapes suffisent pour que Scout cherche à votre place. Les",
        " autres peuvent attendre."),
    ),
    h("ol", { class: "steps", role: "list" }, steps.map(({ element }) => element)),
    end,
  );
  update(status, first);
  onStatus(follow);
});
