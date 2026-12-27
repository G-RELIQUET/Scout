/** What the pages with a map share. Leaflet draws it: its licence is in `leaflet/LICENSE.txt`.
 *
 * `Gate` (`scout/dashboard/auth.py`) lets these pages alone create one policy, this one. No text
 * becomes HTML there either, but for the constant that Leaflet tries as it starts, to know what
 * the browser can draw. So never give it words: an element, always. */
import { button, fill, h, icon } from "/static/base.js";

window.trustedTypes?.createPolicy("default", {
  createHTML: (text) => (text === "<svg/>" ? text : null),
});
await import("/static/leaflet/leaflet.js"); // after the policy, that it needs at once

export const L = window.L;

/** The plan of the IGN, the State's mapmaker: free, without a key. It sees what part of the
 *  country is on the screen: around the home, on its own page. */
const GROUND = "https://data.geopf.fr/wmts?SERVICE=WMTS&REQUEST=GetTile&VERSION=1.0.0"
  + "&LAYER=GEOGRAPHICALGRIDSYSTEMS.PLANIGNV2&STYLE=normal&FORMAT=image/png"
  + "&TILEMATRIXSET=PM&TILEMATRIX={z}&TILEROW={y}&TILECOL={x}";

export const calm = () => matchMedia("(prefers-reduced-motion: reduce)").matches;

/** Fill `frame` with a map of France, its credit and its buttons. Leaflet does the rest: moving
 *  it with the mouse, the fingers or the arrows of the keyboard. `name` is for who only hears it.
 *  `still`: a small map in a page that scrolls. The wheel and one finger go on with the page. */
export function atlas(frame, name, { still = false } = {}) {
  const ground = h("div", { class: "ground", role: "group", "aria-label": name });
  const zoom = (name, label, turn) => button(null, icon(name), turn, { "aria-label": label });
  const trouble = h("p", { class: "trouble", role: "status" });
  fill(frame,
    h("div", { class: "zoom" },
      zoom("add", "Voir de plus près", () => map.zoomIn()),
      zoom("less", "Voir de plus loin", () => map.zoomOut())),
    ground,
    trouble,
    h("p", { class: "credit" }, "Fond de carte : © IGN, Géoplateforme"),
  );
  const low = matchMedia("(height < 30rem)").matches; // there, the page has to scroll
  const moving = !calm();
  const map = L.map(ground, {
    zoomControl: false,
    attributionControl: false,
    zoomSnap: 0.5,
    scrollWheelZoom: !still && !low,
    dragging: !((still || low) && matchMedia("(pointer: coarse)").matches),
    zoomAnimation: moving,
    fadeAnimation: moving,
    markerZoomAnimation: moving,
    inertia: moving,
  });
  let drawn = false;
  L.tileLayer(GROUND, { maxZoom: 18, referrerPolicy: "no-referrer" })
    .on("tileload", () => {
      drawn = true;
      fill(trouble);
    })
    .on("tileerror", () => {
      if (!drawn && !trouble.textContent) {
        fill(trouble, h("span", {}, "Le fond de carte ne vient pas. Les repères restent justes."));
      }
    })
    .addTo(map);
  const resized = new ResizeObserver(() => map.invalidateSize());
  resized.observe(ground);
  map.on("unload", () => resized.disconnect());
  return map.setView([46.6, 2.4], 6);
}

/** One of our own elements at a point of the map. `above`: over the others. */
export const mark = ({ latitude, longitude }, element, above = 0) =>
  L.marker([latitude, longitude], {
    icon: L.divIcon({ html: element, className: "", iconSize: [0, 0] }),
    keyboard: false, // the element is reached by itself, when it can be
    zIndexOffset: above,
  });
