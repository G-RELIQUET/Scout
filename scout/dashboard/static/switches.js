/** What the user turns on or off for this computer. For « État » and « Premiers pas ». */
import { api, attempt, fill, h } from "/static/base.js";

const SWITCHES = {
  "/autostart": [
    "Démarrer Scout avec l'ordinateur",
    "Scout cherchera dès que vous ouvrirez votre session, sans fenêtre à garder ouverte.",
  ],
  "/notices": [
    "Me prévenir des nouveautés",
    "Une notification quand un bien arrive ou qu'un prix baisse. Une par demi-heure au plus," +
      " et jamais entre 22 h et 8 h.",
  ],
  "/updates": [
    "Me signaler les nouvelles versions",
    "Une fois par jour, Scout regarde sur GitHub si une version plus récente est publiée." +
      " Il ne l'installe jamais tout seul.",
  ],
};

/** Those of these addresses, without the ones that leave nothing to choose: in the demonstration,
 *  none is left. Asked once: nothing changes them but the page, or a command that is typed.
 *  `heard(address, enabled)` is called for each of them, then each time that the user changes it. */
export async function switches(addresses, heard = () => {}) {
  return (await Promise.all(addresses.map((one) => draw(one, heard)))).filter(Boolean);
}

async function draw(address, heard) {
  const [label, about] = SWITCHES[address];
  let enabled;
  try {
    ({ enabled } = await api(address));
  } catch (error) {
    return h("p", { class: "text" }, error.message);
  }
  if (enabled === null) return null;
  heard(address, enabled);
  const id = `about${address.replace("/", "-")}`;
  const toggle = h("input", {
    type: "checkbox",
    role: "switch",
    class: "switch",
    checked: enabled,
    "aria-describedby": id,
    onchange: () => turn(toggle, address, told, heard),
  });
  const told = h("p", { class: "text small soft", role: "status" });
  return h("div", { class: "choice" },
    h("label", {}, toggle, h("span", {}, label)),
    h("p", { class: "text", id }, about),
    told,
  );
}

async function turn(toggle, address, told, heard) {
  const enabled = toggle.checked;
  const body = { enabled };
  fill(told);
  const done = await attempt(toggle, async () => {
    const answer = await api(address, { method: "PUT", body });
    fill(told, answer.told);
    heard(address, enabled);
  });
  if (!done) toggle.checked = !enabled;
}
