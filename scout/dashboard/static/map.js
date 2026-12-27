/** « Carte »: what a search leaves to sort and what the user follows, where it is.
 *
 * `?search=3`: the search, else the first one. `?from=suivi`: where the way back leads. */
import {
  api, area, asked, button, count, empty, euros, fill, h, icon, link, number, path, shape, start,
} from "/static/base.js";
import { comesFrom, estateAddress, STEPS } from "/static/estate.js";
import { atlas, calm, L, mark } from "/static/atlas.js";

const PLACE = "scout-map"; // where the map was left, in this tab of the browser only
const DRAWN = { new: "Nouvelle annonce", stock: "Déjà en ligne" };
const WIDE = 76; // pixels that a price takes, and those that keep it apart from another
const HIGH = 32;

const tracked = asked("from") === "suivi";
const from = tracked ? "suivi" : null;

// Back from another page, a browser may bring this one back as it was: too old.
addEventListener("pageshow", (event) => event.persisted && location.reload());

const back = () =>
  link(tracked ? "/suivi" : path("/", { search: asked("search") }),
    [icon("left"), tracked ? "Retour au suivi" : "Retour aux nouveautés"], "small");

async function render(main) {
  const searches = (await api("/searches")).filter((one) => one.active);
  const search = searches.find((one) => String(one.id) === asked("search")) ?? searches[0];
  if (!search) {
    fill(main, h("h1", {}, "Carte"),
      empty("search", "Rien à montrer", "Aucune recherche n'est en cours.",
        link("/recherche", "Régler ma recherche", "main")));
    return;
  }
  const found = await api(`/map?search_id=${search.id}`);
  main.classList.add("whole");

  const frame = h("div", { class: "atlas" });
  const under = h("div", { class: "under small soft", id: "under", tabindex: -1 }, words(found));
  fill(main,
    h("div", { class: "over" },
      h("h1", {}, "Carte"),
      searches.length > 1 && h("nav", { "aria-label": "Vos recherches" },
        searches.map((one) =>
          link(path("/carte", { search: one.id, from }), one.name, "small", one === search))),
      h("a", { class: "skip", href: "#under" }, "Passer la carte"),
      back(),
    ),
    frame,
    under,
  );
  draw(frame, found, path("/carte", { search: search.id, from }));
}

/** What the map does not show, and what is drawn on it besides the homes. */
function words({ nowhere, hidden, areas, pins, homes }) {
  const one = nowhere === 1;
  const places = pins.map((pin) => pin.name);
  return [
    homes.length > 0 && h("p", {},
      `${count(homes.length, "bien")} sur la carte.`,
      homes.some(isKept) && " Les prix sur pastille pleine sont ceux des biens gardés."),
    nowhere > 0 && h("p", {}, one
      ? "1 bien n'y est pas : son annonce ne dit pas sûrement dans quelle commune il est."
      : `${number(nowhere)} biens n'y sont pas : leur annonce ne dit pas sûrement dans quelle`
        + " commune ils sont."),
    hidden > 0 && h("p", {},
      `${count(hidden, "autre bien", "autres biens")} : la carte en montre 500 au plus.`),
    areas.length > 0 && h("p", {}, `Zone cherchée : ${areas.map((each) => each.name).join(" · ")}`),
    places.length > 0 && h("p", {}, `Adresses qui comptent : ${places.join(", ")}`),
  ];
}

function draw(frame, { homes, pins, areas }, address) {
  const map = atlas(frame, "Carte des biens. Les flèches la déplacent, plus et moins la"
    + " rapprochent et l'éloignent.");
  const ground = frame.querySelector(".ground");

  const zones = areas.map(({ circle, outline }) => {
    const look = { className: "zone", weight: 1.5, interactive: false };
    return (circle
      ? L.circle([circle.latitude, circle.longitude], { ...look, radius: circle.meters })
      : L.polygon(outline, look)).addTo(map);
  });
  for (const pin of pins) {
    mark(pin, h("p", { class: "at place" }, h("span", {}, pin.name)), 2000).addTo(map);
  }

  // Homes at the very same spot, a town centre most of all, would hide one another for good.
  const spots = new Map();
  for (const home of homes) {
    const key = `${home.spot.latitude},${home.spot.longitude}`;
    spots.set(key, [...(spots.get(key) ?? []), home]);
  }
  const marks = [...spots].map(([key, there]) => {
    const kept = there.some(isKept);
    const element = h("button", {
      class: "at spot", type: "button", data: { kept, key },
      "aria-label": there.length > 1
        ? `${number(there.length)} biens au même endroit${kept ? ", dont un gardé" : ""} : ${
          there.map(named).join(" ; ")}`
        : named(there[0]),
      "aria-expanded": false,
    }, there.length > 1 ? `${number(there.length)} biens` : short(there[0].price));
    const marker = mark(there[0].spot, element).addTo(map);
    element.addEventListener("click", () => open(one));
    element.addEventListener("focus", () => {
      marker.setZIndexOffset(3000);
      // Not by the mouse: the map would move under it.
      if (element.matches(":focus-visible")) map.panInside(marker.getLatLng(), {
        padding: [60, 60], animate: !calm(),
      });
    });
    element.addEventListener("blur", () => marker.setZIndexOffset(element.dataset.dot ? 0 : 1000));
    const one = { key, there, kept, element, marker };
    return one;
  });

  // --- The summary of what stands at one spot ---

  let shown = null; // { mark, card }
  function close(back = true) {
    if (!shown) return;
    const { mark: { element }, card } = shown;
    shown = null;
    card.remove();
    element.setAttribute("aria-expanded", false);
    if (back) element.focus({ preventScroll: true });
  }
  function open(one, focus = true) {
    const again = shown?.mark === one;
    close(again);
    if (again) return;
    const cross = button("small close", icon("remove"), () => close(), { "aria-label": "Fermer" });
    const card = h("div", { class: "summary-card", role: "dialog", "aria-label": "Résumé" },
      cross,
      h("ul", {}, one.there.map((home) => h("li", {}, summary(home, leave)))),
      h("p", { class: "small soft" }, one.there[0].spot.says),
    );
    shown = { mark: one, card };
    one.element.setAttribute("aria-expanded", true);
    one.element.closest(".atlas").append(card);
    if (focus) card.querySelector("a").focus({ preventScroll: true });
  }
  frame.addEventListener("keydown", (event) => event.key === "Escape" && close());
  // Leaflet also tells the map of a click on a price.
  map.on("click", ({ originalEvent }) => originalEvent.target.closest(".spot") || close(false));

  // --- Which prices have room ---

  function declutter() {
    const zoom = map.getZoom();
    const at = ({ latitude, longitude }) => map.project([latitude, longitude], zoom);
    const taken = pins.map(at);
    // Those that the user has kept first, then the order of the sorting.
    for (const one of [...marks].sort((a, b) => b.kept - a.kept)) {
      const point = at(one.there[0].spot);
      const free = taken.every((other) =>
        Math.abs(other.x - point.x) >= WIDE || Math.abs(other.y - point.y) >= HIGH);
      if (free) taken.push(point);
      one.element.toggleAttribute("data-dot", !free);
      one.marker.setZIndexOffset(free ? 1000 : 0);
    }
  }

  // --- Where the map is: the same after a visit to the page of a home ---

  function leave() {
    const { lat, lng } = map.getCenter();
    const view = { address, lat, lng, zoom: map.getZoom(), open: shown?.mark.key };
    sessionStorage.setItem(PLACE, JSON.stringify(view));
    comesFrom(address);
  }
  map.on("zoomend", declutter);
  const before = JSON.parse(sessionStorage.getItem(PLACE));
  if (before?.address === address) {
    sessionStorage.removeItem(PLACE);
    map.setView([before.lat, before.lng], before.zoom, { animate: false });
  } else {
    fit(map, [...marks.map((one) => one.marker.getLatLng()),
      ...pins.map((pin) => [pin.latitude, pin.longitude])], zones);
  }
  declutter();
  const reopened = before?.address === address && marks.find((one) => one.key === before.open);
  if (reopened) open(reopened, false);

  // Leaflet hears the keys while the map itself has the keyboard: on a price, we do.
  const moves = { ArrowLeft: [-80, 0], ArrowRight: [80, 0], ArrowUp: [0, -80], ArrowDown: [0, 80] };
  ground.addEventListener("keydown", (event) => {
    if (event.target === ground || event.ctrlKey || event.altKey || event.metaKey) return;
    if (moves[event.key]) map.panBy(moves[event.key], { animate: !calm() });
    else if (event.key === "+") map.zoomIn();
    else if (event.key === "-") map.zoomOut();
    else return;
    event.preventDefault();
  });

  if (!homes.length) {
    frame.append(h("p", { class: "nothing" },
      "Aucun bien à montrer : rien à trier ni à suivre sur la carte."));
  }
}

/** All the homes and places. Without any, where the search looks, else France. */
function fit(map, points, zones) {
  const bounds = L.latLngBounds(points);
  if (!points.length) zones.forEach((zone) => bounds.extend(zone.getBounds()));
  if (bounds.isValid()) map.fitBounds(bounds.pad(0.1), { maxZoom: 13, animate: false });
}

const isKept = (home) => Object.hasOwn(STEPS, home.choice ?? "");

/** « 289 k€ », « 1,2 M€ »: all that fits on a map. */
const short = (price) => {
  if (!price) return "? €";
  return price < 999_500
    ? `${number(Math.round(price / 1000))}\u00a0k€`
    : `${number(Math.round(price / 100_000) / 10)}\u00a0M€`;
};

const named = (home) =>
  [home.title, home.price ? euros(home.price) : "prix non précisé", isKept(home) && "gardé"]
    .filter(Boolean).join(", ");

/** One home: its title leads to its page, after `leave` has noted where the map is. */
function summary(home, leave) {
  const state = [
    STEPS[home.choice] ?? DRAWN[home.tab],
    home.outcome === "to_check" && !home.choice && "Scout hésite",
    !home.online && "plus disponible",
  ].filter(Boolean).join(" · ");
  return [
    h("h2", {}, h("a", { href: estateAddress(home.id), onclick: leave }, home.title)),
    h("p", {}, h("b", {}, home.price ? euros(home.price) : "Prix non précisé"),
      home.living_area && ` · ${area(home.living_area)}`),
    state && h("p", { class: "small soft" }, state),
  ];
}

start(render, () => [shape("40%"), h("div", { class: "skeleton" })]);
