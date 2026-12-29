/** Light or dark, as the user chose it. In the head of every page and before its colours, so that
 *  none is drawn in the wrong ones first: a module would come too late. Without a choice, a page
 *  looks like the rest of the computer. `chooseLook`, in base.js, writes it. */
(() => {
  const show = () => {
    const root = document.documentElement;
    const chosen = localStorage.getItem("look");
    if (["light", "dark"].includes(chosen)) root.dataset.look = chosen;
    else delete root.dataset.look;
  };
  show();
  addEventListener("storage", show); // chosen in another tab, or in this one
})();
