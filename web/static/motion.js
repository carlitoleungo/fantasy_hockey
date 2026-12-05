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
      panel.classList.add("mo-deal", "mo-dith");
      setTimeout(() => panel.classList.remove("mo-dith"), DITH_MS);
      trace(panel, i);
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
  // Trace: the card frame draws itself in steps as the panel lands. An SVG rect covers the
  // hidden border (it sits just inside it, since the panel clips its children) and goes away
  // once drawn.
  const DITH_MS = 1600; // longest first-load dither (6 panels, 8 rows), then .mo-dith comes off
  const TRACE_MS = 700;
  const SVG = "http://www.w3.org/2000/svg";
  function trace(panel, i) {
    const svg = document.createElementNS(SVG, "svg");
    svg.setAttribute("class", "mo-trace");
    svg.setAttribute("aria-hidden", "true");
    const rect = document.createElementNS(SVG, "rect");
    for (const [k, v] of [["x", 0], ["y", 0], ["width", "100%"], ["height", "100%"], ["rx", 8], ["pathLength", 1]]) rect.setAttribute(k, v);
    svg.appendChild(rect);
    panel.classList.add("mo-tracing");
    panel.appendChild(svg);
    setTimeout(() => { svg.remove(); panel.classList.remove("mo-tracing"); }, i * 70 + TRACE_MS + 30);
  }

  // Draw-ins: blocks whose charts draw themselves once (CSS under .mo-in). Off-screen blocks
  // wait, paused on their first frame, until they scroll into view.
  const DRAW = ".you-g, .pj-score, .pj-strip, .pj-cmp, .ms-chart, .ms-heat";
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
    for (const el of block.querySelectorAll("[data-count]")) count(el);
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

  // Count: a meter's number ticks up in the same 12 steps as its fill (data-count="62").
  const STEPS = 12;
  const COUNT_MS = 600;
  function count(el) {
    const to = Number(el.dataset.count);
    if (!Number.isFinite(to)) return;
    const text = el.textContent;
    let n = 0;
    el.setAttribute("aria-label", text.trim());
    const tick = setInterval(() => {
      n += 1;
      el.textContent = n >= STEPS ? text : text.replace(String(to), String(Math.round((to * n) / STEPS)));
      if (n >= STEPS) { clearInterval(tick); el.removeAttribute("aria-label"); }
    }, COUNT_MS / STEPS);
    el.textContent = text.replace(String(to), "0");
  }

  // Spinner: braille frames for every .mo-spin on the page (skeletons), only while any exist.
  const FRAMES = "⠋⠙⠹⠸⠼⠴⠦⠧⠇⠏";
  let spinning = null;
  let frame = 0;
  function spin() {
    if (spinning || still() || !document.querySelector(".mo-spin")) return;
    spinning = setInterval(() => {
      const spins = document.querySelectorAll(".mo-spin");
      if (!spins.length) { clearInterval(spinning); spinning = null; return; }
      frame = (frame + 1) % FRAMES.length;
      for (const el of spins) el.textContent = FRAMES[frame];
    }, 80);
  }

  // Drop the classes once played, so nothing replays when Alpine re-shows an element.
  document.addEventListener("animationend", (e) => {
    const el = e.target;
    if (e.animationName === "mo-deal") el.classList.remove("mo-deal");
    else if (e.animationName === "mo-row") el.classList.remove("mo-row");
    else if (e.animationName === "mo-bump") el.classList.remove("mo-bump");
  });

  // Roll: a number that changes across an htmx swap rolls like an odometer from its old value
  // to the new one (elements carry data-roll="name"; the name pairs old and new). Digits roll,
  // other characters swap. Afterwards the element gets its plain text back.
  const ROLL_MS = 560;
  const isDigit = (c) => c === " " || (c >= "0" && c <= "9");
  function roll(el, from, to) {
    const n = Math.max(from.length, to.length);
    from = from.padStart(n, " ");
    to = to.padStart(n, " ");
    const cs = getComputedStyle(el);
    const lh = cs.lineHeight === "normal" ? parseFloat(cs.fontSize) * 1.2 : parseFloat(cs.lineHeight);
    const box = document.createElement("span");
    box.className = "mo-roll";
    box.setAttribute("aria-hidden", "true");
    box.style.setProperty("--mo-lh", `${lh}px`);
    const reels = [];
    [...to].forEach((c, i) => {
      const a = from[i];
      if (isDigit(c) && isDigit(a) && !(c === " " && a === " ")) {
        const reel = document.createElement("span");
        reel.className = "mo-reel";
        const strip = document.createElement("span");
        strip.className = "mo-strip";
        strip.innerHTML = [" ", 0, 1, 2, 3, 4, 5, 6, 7, 8, 9].map((d) => `<span>${d === " " ? "&nbsp;" : d}</span>`).join("");
        const at = (ch) => (ch === " " ? 0 : Number(ch) + 1);
        strip.style.transform = `translateY(${-at(a) * lh}px)`;
        // Rightmost digit moves first, like a mechanical counter.
        strip.style.transitionDelay = `${(n - 1 - i) * 40}ms`;
        reel.appendChild(strip);
        box.appendChild(reel);
        reels.push([strip, at(c)]);
      } else if (c !== " ") {
        box.appendChild(document.createTextNode(c));
      }
    });
    el.setAttribute("aria-label", to.trim());
    el.textContent = "";
    el.appendChild(box);
    void box.offsetWidth; // start from the old value
    for (const [strip, idx] of reels) strip.style.transform = `translateY(${-idx * lh}px)`;
    setTimeout(() => { el.textContent = to.trim(); el.removeAttribute("aria-label"); }, ROLL_MS + n * 40);
  }
  const rollable = (root) => new Map([...root.querySelectorAll("[data-roll]")].map((el) => [el.dataset.roll, el.textContent.trim()]));

  // Rows slide: on a Waiver Wire filter change, rows that stay on the page slide from their old
  // place to their new one (FLIP); new rows fade in; shading fades into the new columns.
  const rowTops = (root) => new Map([...root.querySelectorAll("[data-key]")].filter(shown)
    .map((el) => [el.dataset.key, el.getBoundingClientRect().top]));
  function slideRows(root, before) {
    let fresh = 0;
    for (const el of root.querySelectorAll("[data-key]")) {
      if (!shown(el)) continue;
      const was = before.get(el.dataset.key);
      if (was === undefined) {
        el.animate([{ opacity: 0 }, { opacity: 1 }], { duration: 200, delay: Math.min(fresh++, ROWS) * 20, fill: "backwards" });
        continue;
      }
      const dy = was - el.getBoundingClientRect().top;
      if (Math.abs(dy) > 1) {
        el.animate([{ transform: `translateY(${dy}px)` }, { transform: "none" }],
          { duration: 320, easing: "cubic-bezier(.2, .8, .2, 1)" });
      }
    }
    root.classList.add("mo-reshade");
    setTimeout(() => root.classList.remove("mo-reshade"), 400);
  }

  // Scan: when a table repaints with different rows (another week, page or team), a line
  // sweeps down each panel and every row appears as the line passes it.
  const SCAN_MS = 650;
  const tableRows = (el) => [...el.querySelectorAll("tbody > tr:not(.pj-work), .pg-row")].filter(shown);
  function scan(root) {
    const panels = [...root.querySelectorAll(".grid-panel")].filter(shown);
    for (const panel of panels.length ? panels : [root]) {
      const rows = tableRows(panel);
      if (!rows.length) continue;
      const box = panel.getBoundingClientRect();
      const top = rows[0].getBoundingClientRect().top;
      const span = Math.max(rows[rows.length - 1].getBoundingClientRect().bottom - top, 1);
      const line = document.createElement("span");
      line.className = "mo-scan";
      line.setAttribute("aria-hidden", "true");
      line.style.top = `${top - box.top - panel.clientTop}px`;
      panel.classList.add("mo-scanning");
      panel.appendChild(line);
      line.animate([{ transform: "translateY(0)" }, { transform: `translateY(${span}px)` }],
        { duration: SCAN_MS, easing: "linear" }).onfinish = () => {
        line.remove();
        panel.classList.remove("mo-scanning");
      };
      for (const row of rows) {
        const at = ((row.getBoundingClientRect().top - top) / span) * SCAN_MS;
        row.animate([{ opacity: 0 }, { opacity: 1 }], { duration: 80, delay: at, fill: "backwards" });
      }
    }
  }

  // A swap is "first content" when it replaces a skeleton or a panel with no rows yet.
  const isFirst = (target) =>
    !!target.querySelector('[data-testid="skeleton"]') || !target.querySelector("tbody > tr, .pg-row");
  const snap = new WeakMap();
  document.addEventListener("htmx:beforeSwap", (e) => {
    const t = e.detail.target;
    if (!t) return;
    t.dataset.moFirst = isFirst(t) ? "1" : "";
    if (still()) return;
    snap.set(t, { rolls: rollable(t), rows: rowTops(t), moves: !!t.querySelector(".wv-mv") });
  });
  document.addEventListener("htmx:afterSwap", (e) => {
    const t = e.detail.target;
    if (!t) return;
    spin();
    if (t.dataset.moFirst === "1") deal(t);
    const before = snap.get(t);
    snap.delete(t);
    if (!before || still()) return;
    for (const el of t.querySelectorAll("[data-roll]")) {
      const from = before.rolls.get(el.dataset.roll);
      const to = el.textContent.trim();
      if (from === undefined || from === to || !shown(el)) continue;
      roll(el, from, to);
      if (el.hasAttribute("data-bump")) el.classList.add("mo-bump");
    }
    if (t.dataset.moFirst !== "1") {
      // Same players re-ranked: slide them. Different rows altogether: scan the new ones in.
      const keys = [...t.querySelectorAll("[data-key]")].filter(shown).map((el) => el.dataset.key);
      if (keys.some((k) => before.rows.has(k))) slideRows(t, before.rows);
      else scan(t);
    }
    // Moves icons stamp in when Week impact has just been switched on.
    const marks = [...t.querySelectorAll(".wv-mv")].filter(shown);
    if (marks.length && !before.moves) {
      marks.slice(0, 12).forEach((m, i) => m.style.setProperty("--mo-s", i));
      t.classList.add("mo-stamp");
      setTimeout(() => t.classList.remove("mo-stamp"), 1400);
    }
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
  spin();
})();
