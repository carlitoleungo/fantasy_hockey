// Motion: the small amount of JS behind docs/design-system.md "Motion". Loaded at the end of
// <body> (not deferred) so first-load classes are on before the first paint. Every effect
// checks prefers-reduced-motion and does nothing when it is set; the CSS side switches off too.
(() => {
  const reduce = window.matchMedia("(prefers-reduced-motion: reduce)");
  const still = () => reduce.matches;
  const PANELS = 6; // panels dealt per page
  const ROWS = 8; // rows that cascade per panel; the rest appear with the panel
  // Hidden copies (the phone grid on desktop, Alpine's other Projection view) never animate
  // or scroll into view, so they would sit on their first frame: leave them out everywhere.
  const shown = (el) => el.getClientRects().length > 0;

  // Deal: panels drop in like cards dealt onto a table, then their first rows fade up.
  // Runs on first load and when a panel first replaces a skeleton or an empty prompt, never
  // on a filter change (that is what the roll and the row slide are for).
  function deal(root) {
    if (still() || !root) return;
    draw(root);
    [...root.querySelectorAll(".grid-panel")].filter(shown).slice(0, PANELS).forEach((panel, i) => {
      panel.style.setProperty("--mo-i", i);
      panel.classList.add("mo-deal");
      // Desktop rows and phone rows are both in the page (one is hidden); cascade each.
      for (const rows of [panel.querySelectorAll("tbody > tr:not(.pj-work)"), panel.querySelectorAll(".pg-row")]) {
        [...rows].filter(shown).slice(0, ROWS).forEach((row, j) => {
          row.style.setProperty("--mo-i", i);
          row.style.setProperty("--mo-j", j);
          row.classList.add("mo-row");
        });
      }
    });
  }
  // Draw-ins: blocks whose charts draw themselves once (CSS under .mo-in). Off-screen blocks
  // wait, paused on their first frame, until they scroll into view.
  const DRAW = ".you-g, .pj-strip, .pj-cmp, .ms-chart, .ms-heat";
  const DRAW_MS = 2600; // longer than the longest draw-in, then .mo-in comes off
  const seen = "IntersectionObserver" in window
    ? new IntersectionObserver((entries) => {
        for (const en of entries) {
          if (!en.isIntersecting) continue;
          seen.unobserve(en.target);
          start(en.target);
        }
      }, { threshold: 0.1 })
    : null;
  function start(block) {
    block.classList.remove("mo-wait");
    setTimeout(() => block.classList.remove("mo-in"), DRAW_MS);
  }
  function draw(root) {
    const blocks = [...root.querySelectorAll(DRAW)].filter(shown);
    // Waiver Wire: the week strips draw with the table they sit in.
    for (const wk of root.querySelectorAll(".wk")) {
      const panel = wk.closest(".grid-panel");
      if (panel && shown(panel) && !blocks.includes(panel)) blocks.push(panel);
    }
    for (const block of blocks) {
      block.classList.add("mo-in");
      if (seen) { block.classList.add("mo-wait"); seen.observe(block); } else start(block);
    }
  }

  // Drop the classes once played, so nothing replays when Alpine re-shows an element.
  document.addEventListener("animationend", (e) => {
    const el = e.target;
    if (e.animationName === "mo-deal") el.classList.remove("mo-deal");
    else if (e.animationName === "mo-row") el.classList.remove("mo-row");
  });

  // A swap is "first content" when it replaces a skeleton or a panel with no rows yet.
  const isFirst = (target) =>
    !!target.querySelector('[data-testid="skeleton"]') || !target.querySelector("tbody > tr, .pg-row");
  document.addEventListener("htmx:beforeSwap", (e) => {
    const t = e.detail.target;
    if (t) t.dataset.moFirst = isFirst(t) ? "1" : "";
  });
  document.addEventListener("htmx:afterSwap", (e) => {
    const t = e.detail.target;
    if (t && t.dataset.moFirst === "1") deal(t);
  });

  // Nav: one accent underline that glides to the tapped page while the next page loads.
  // Desktop only; the phone menu is a vertical list.
  function navGlide() {
    const nav = document.querySelector("header nav");
    if (!nav) return;
    const desk = window.matchMedia("(min-width: 768px)");
    const pages = [...nav.querySelectorAll("a[data-nav-page]")];
    const current = pages.find((a) => a.getAttribute("aria-current") === "page");
    if (!current) return;
    const ul = document.createElement("span");
    ul.className = "nav-ul";
    ul.setAttribute("aria-hidden", "true");
    nav.appendChild(ul);
    nav.classList.add("nav-glide");
    const place = (a, animate) => {
      if (!desk.matches) return;
      ul.style.transition = animate && !still() ? "" : "none";
      ul.style.transform = `translateX(${a.offsetLeft}px)`;
      ul.style.width = `${a.offsetWidth}px`;
    };
    place(current, false);
    window.addEventListener("resize", () => place(current, false));
    desk.addEventListener("change", () => place(current, false));
    if (document.fonts) document.fonts.ready.then(() => place(current, false));
    nav.addEventListener("click", (e) => {
      const a = e.target.closest("a[data-nav-page]");
      if (a && !e.metaKey && !e.ctrlKey && !e.shiftKey && e.button === 0) place(a, true);
    });
    // Back/forward restores the old page as it was left: put the line home again.
    window.addEventListener("pageshow", () => place(current, false));
  }

  deal(document.querySelector("body > main"));
  navGlide();
})();
