
"use strict";
(() => {
  const pages = [...document.querySelectorAll(".page")];
  const links = new Map([...document.querySelectorAll("nav a")].map((a) => [a.hash, a]));
  const query = document.getElementById("query");
  const search = document.getElementById("search");
  const hits = document.getElementById("hits");
  const found = document.getElementById("found");
  const project = document.title;
  const LIMIT = 200;
  let index = null;

  function show(page) {
    for (const p of pages) p.hidden = p !== page;
    for (const a of links.values()) a.removeAttribute("aria-current");
    const link = page.id && [...links.values()].find((a) => decodeURIComponent(a.hash.slice(1)) === page.id);
    if (link) {
      link.setAttribute("aria-current", "page");
      const box = link.closest("details");
      if (box) box.open = true;
      link.scrollIntoView({ block: "nearest" });
    }
    document.title = `${page.querySelector("h1").textContent} · ${project}`;
  }

  function route() {
    let id = "";
    try { id = decodeURIComponent(location.hash.slice(1)); } catch { /* not an address of this page */ }
    if (id === "main") return;
    const target = document.getElementById(id);
    const page = target?.closest(".page") ?? document.getElementById("overview");
    query.value = "";
    show(page);
    if (target && target !== page) target.scrollIntoView();
    else scrollTo(0, 0);
  }

  function build() {
    const items = [...document.querySelectorAll(".entry")].map((el) => [el, el.dataset.title]);
    for (const p of pages) if (/^((ORG-)?ADR|HIH)-/.test(p.id)) items.push([p, p.querySelector("h1").textContent]);
    return items.map(([el, title]) => {
      const text = el.textContent.replace(/\s+/g, " ");
      return { id: el.id, title, text, low: text.toLowerCase(), name: title.toLowerCase() };
    });
  }

  function find() {
    const words = query.value.toLowerCase().split(/\s+/).filter(Boolean);
    if (!words.length) { route(); return; }
    index ??= build();
    const all = index.filter((x) => words.every((w) => x.low.includes(w) || x.name.includes(w)));
    // matches in the name first; the sort is stable
    all.sort((a, b) => words.every((w) => b.name.includes(w)) - words.every((w) => a.name.includes(w)));
    hits.replaceChildren(...all.slice(0, LIMIT).map((x) => {
      const li = document.createElement("li");
      const a = document.createElement("a");
      a.href = "#" + encodeURIComponent(x.id);
      a.textContent = x.title;
      const at = Math.max(0, x.low.indexOf(words[0]) - 80);
      const p = document.createElement("p");
      p.textContent = (at ? "… " : "") + x.text.slice(at, at + 240) + (x.text.length > at + 240 ? " …" : "");
      li.append(a, p);
      return li;
    }));
    found.textContent = all.length > LIMIT ? `${all.length} results, the first ${LIMIT} are shown` : `${all.length} ${all.length === 1 ? "result" : "results"}`;
    show(search);
  }

  document.documentElement.classList.add("js");
  document.getElementById("tools").hidden = false;
  query.addEventListener("input", find);
  // a hit or menu entry for the current address changes no hash, so `hashchange` does not fire
  document.addEventListener("click", (e) => {
    const a = e.target.closest?.('a[href^="#"]');
    if (a && a.hash === location.hash) route();
  });
  addEventListener("hashchange", route);
  route();
})();
