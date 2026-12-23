// Calculon's website: typing sheets, the right-click menu, download links.
// The sheets and their answers come from sheets.js, made by scripts/build_site.py.
(() => {
  "use strict";

  const lang = document.documentElement.lang === "uk" ? "uk" : "en";
  const DATA = window.CALCULON[lang];
  const ASSETS = new URL(".", document.currentScript.src);
  const REPO = "sprytnyk/calculon";
  const calm = window.matchMedia("(prefers-reduced-motion: reduce)").matches;

  const TEXT = {
    en: {
      linux: "Download for Linux",
      windows: "Download for Windows",
      mac_arm64: "macOS · Apple Silicon",
      mac_x64: "macOS · Intel",
      all: "All downloads",
      closeTab: "Close tab",
      keepTab: "Double-click to keep this tab open",
      toLight: "Switch to the light theme",
      toDark: "Switch to the dark theme",
    },
    uk: {
      linux: "Завантажити для Linux",
      windows: "Завантажити для Windows",
      mac_arm64: "macOS · Apple Silicon",
      mac_x64: "macOS · Intel",
      all: "Усі завантаження",
      closeTab: "Закрити вкладку",
      keepTab: "Двічі клацніть, щоб залишити вкладку відкритою",
      toLight: "Увімкнути світлу тему",
      toDark: "Увімкнути темну тему",
    },
  }[lang];

  const el = (tag, cls, text) => {
    const node = document.createElement(tag);
    if (cls) node.className = cls;
    if (text !== undefined) node.textContent = text;
    return node;
  };

  const icon = (name) => {
    const node = el("span", "icon");
    const url = `url("${new URL(`icons/${name}.svg`, ASSETS)}")`;
    node.style.maskImage = url;
    node.style.webkitMaskImage = url;
    node.style.background = `var(--icon-${DATA.icon_groups[name] || "neutral"})`;
    node.setAttribute("aria-hidden", "true");
    return node;
  };

  const remember = (key, value) => {
    try {
      localStorage.setItem(key, value);
    } catch {
      // private mode: the choice just isn't kept
    }
  };

  function themes() {
    const site = document.documentElement;
    const toggle = document.querySelector('[data-theme-toggle="site"]');
    if (!toggle) return;
    const systemTheme = window.matchMedia("(prefers-color-scheme: dark)");

    function render() {
      const theme = site.dataset.theme || (systemTheme.matches ? "dark" : "light");
      const dark = theme === "dark";
      const label = dark ? TEXT.toLight : TEXT.toDark;
      toggle.dataset.nextTheme = dark ? "light" : "dark";
      toggle.setAttribute("aria-label", label);
      toggle.title = label;
      toggle.hidden = false;
    }

    toggle.addEventListener("click", () => {
      const theme = toggle.dataset.nextTheme;
      site.dataset.theme = theme;
      remember("calculon-site-theme", theme);
      render();
    });
    if (systemTheme.addEventListener) {
      systemTheme.addEventListener("change", render);
    } else {
      systemTheme.addListener?.(render);
    }
    render();
  }

  // pieces of a line, each with its colour class, cut at the misspelled word
  function pieces(line, miss) {
    const cuts = new Set([0, line.text.length]);
    for (const [a, b] of line.spans) cuts.add(a).add(b);
    if (miss) cuts.add(miss[0]).add(miss[1]);
    const points = [...cuts].filter((x) => x <= line.text.length).sort((a, b) => a - b);
    const out = [];
    for (let i = 0; i < points.length - 1; i++) {
      const [a, b] = [points[i], points[i + 1]];
      const span = line.spans.find(([s, e]) => s <= a && b <= e);
      out.push({ a, b, cls: span ? span[2] : "", miss: miss && miss[0] <= a && b <= miss[1] });
    }
    return out;
  }

  function drawLine(src, line, miss, length = Infinity) {
    src.replaceChildren();
    for (const part of pieces(line, miss)) {
      if (part.a >= length) break;
      const text = line.text.slice(part.a, Math.min(part.b, length));
      const span = el("span", part.cls, text);
      if (part.miss) span.classList.add("miss");
      src.append(span);
    }
    if (length < Infinity) src.append(el("span", "caret"));
  }

  function contextMenu(box, sheet) {
    const menu = el("div", "ctxmenu");
    menu.tabIndex = 0;
    sheet.suggestions.forEach((word, i) => {
      menu.append(el("div", `item suggestion${i === 0 ? " hl" : ""}`, word));
    });
    menu.append(el("hr"));
    for (const [key, name] of [
      ["spell_add", "spell_add"],
      ["spell_ignore", "spell_ignore"],
    ]) {
      const item = el("div", "item");
      item.append(icon(name), el("span", "", DATA.ui[key]));
      menu.append(item);
    }
    for (const group of DATA.ui.menu) {
      menu.append(el("hr"));
      for (const [label, keys, name] of group) {
        const item = el("div", "item");
        item.append(icon(name), el("span", "", label), el("span", "keys", keys));
        menu.append(item);
      }
    }
    box.append(menu);
    positionMenu(box);
    requestAnimationFrame(() => menu.classList.add("shown"));
  }

  function positionMenu(box) {
    const menu = box.querySelector(".ctxmenu");
    const word = box.querySelector(".miss");
    if (!menu || !word) return;
    const at = word.getBoundingClientRect();
    const base = box.getBoundingClientRect();
    const left = Math.min(at.left - base.left + 8, base.width - menu.offsetWidth - 8);
    const top = at.bottom - base.top + 6;
    menu.style.left = `${Math.max(8, left)}px`;
    menu.style.top = `${top}px`;
    box.style.minHeight = `${top + menu.offsetHeight + 16}px`;
  }

  // a click on a sheet in the sidebar opens it, like in the app; directories, Help and Trash
  // are only labels
  function heroWindow() {
    const win = document.querySelector("[data-hero]");
    if (!win) return;
    const menubar = win.querySelector(".menubar");
    DATA.ui.menus.forEach((name) => menubar.append(el("span", "", name)));
    const side = win.querySelector(".side");
    const tabs = win.querySelector(".tabs");
    const box = win.querySelector(".sheet");
    function closeMenu() {
      box.querySelector(".ctxmenu")?.remove();
      box.style.minHeight = "";
    }
    new ResizeObserver(() => requestAnimationFrame(() => positionMenu(box))).observe(box);
    box.addEventListener("click", closeMenu);
    win.addEventListener("keydown", (event) => {
      if (event.key === "Escape") closeMenu();
    });
    const status = win.querySelector(".total");
    let timer;
    const picker = el("select");
    picker.setAttribute("aria-label", DATA.ui.sheets);
    win.querySelector(".titlebar").append(picker);
    picker.addEventListener("change", () => open(picker.value));

    // the status bar button hides and shows the sidebar, as in the app
    const toggle = el("button", "side-toggle");
    toggle.type = "button";
    toggle.title = DATA.ui.toggle_sidebar;
    toggle.setAttribute("aria-label", DATA.ui.toggle_sidebar);
    toggle.setAttribute("aria-pressed", "true");
    toggle.append(icon("sidebar"));
    toggle.addEventListener("click", () => {
      const hidden = win.classList.toggle("no-side");
      toggle.setAttribute("aria-pressed", String(!hidden));
    });
    status.parentElement.prepend(toggle);

    function addTab(key, preview) {
      const name = DATA.sheets[key].name;
      const tab = el("div", preview ? "tab preview" : "tab");
      tab.dataset.sheet = key;
      const label = el("button", "tab-name", name);
      label.type = "button";
      label.title = preview ? TEXT.keepTab : name;
      label.addEventListener("click", () => open(key));
      label.addEventListener("dblclick", () => keepTab(key));
      const close = el("button", "tab-close", "×");
      close.type = "button";
      close.title = TEXT.closeTab;
      close.setAttribute("aria-label", `${TEXT.closeTab} ${name}`);
      close.addEventListener("click", () => {
        const next = tab.nextElementSibling || tab.previousElementSibling;
        if (!next) return;
        tab.remove();
        if (picker.value === key) open(next.dataset.sheet);
        tabs.querySelector("[aria-current]").focus({ preventScroll: true });
      });
      tab.append(label, close);
      const previous = tabs.querySelector(".preview");
      if (preview && previous) previous.replaceWith(tab);
      else tabs.append(tab);
      return tab;
    }

    function keepTab(key) {
      const tab = tabs.querySelector(`[data-sheet="${key}"]`);
      tab.classList.remove("preview");
      tab.querySelector(".tab-name").title = DATA.sheets[key].name;
    }

    function open(key, animate = false) {
      clearTimeout(timer);
      picker.value = key;
      const tab = tabs.querySelector(`[data-sheet="${key}"]`) || addTab(key, true);
      tabs.querySelector("[aria-current]")?.removeAttribute("aria-current");
      tab.querySelector(".tab-name").setAttribute("aria-current", "true");
      if (tab.offsetLeft < tabs.scrollLeft) tabs.scrollLeft = tab.offsetLeft;
      else if (tab.offsetLeft + tab.offsetWidth > tabs.scrollLeft + tabs.clientWidth) {
        tabs.scrollLeft = tab.offsetLeft + tab.offsetWidth - tabs.clientWidth;
      }
      box.replaceChildren();
      box.style.minHeight = "";
      for (const button of side.querySelectorAll("button")) {
        if (button.dataset.sheet === key) button.setAttribute("aria-current", "true");
        else button.removeAttribute("aria-current");
      }

      const sheet = DATA.sheets[key];
      status.textContent = sheet.total;
      sheet.lines.forEach((line, n) => {
        const row = el("div", "line");
        const src = el("span", "src");
        const ans = el("span", "ans", line.answer);
        if (line.total) ans.classList.add("total");
        row.append(el("span", "n", String(n + 1)), src, ans);
        box.append(row);

        const word = sheet.misspelled;
        const miss = word?.line === n ? [word.start, word.end] : null;
        if (!animate || n !== sheet.lines.length - 1) {
          drawLine(src, line, miss);
          return;
        }

        row.classList.add("current");
        ans.textContent = "";
        status.textContent = sheet.lines[n - 1].status;
        let length = 0;
        function type() {
          drawLine(src, line, miss, length);
          if (length < line.text.length) {
            length++;
            timer = setTimeout(type, 55);
          } else {
            ans.textContent = line.answer;
            status.textContent = sheet.total;
          }
        }
        type();
      });
      if (sheet.suggestions) contextMenu(box, sheet);
    }

    const row = (name, text, cls, tag = "div") => {
      const r = el(tag, `row ${cls || ""}`);
      r.append(icon(name), el("span", "", text));
      side.append(r);
      return r;
    };
    const title = el("div", "row muted", DATA.ui.sheets);
    title.style.fontSize = "12.5px";
    side.append(title);
    for (const [directory, keys] of [...DATA.sidebar, [null, ["basics", "money", "dates"]]]) {
      if (directory) row("directory", directory);
      for (const key of keys) {
        const b = row("sheet", DATA.sheets[key].name, directory ? "child" : "", "button");
        b.type = "button";
        b.dataset.sheet = key;
        picker.add(new Option(DATA.sheets[key].name, key));
        b.addEventListener("click", () => open(key));
        b.addEventListener("dblclick", () => keepTab(key));
      }
    }
    side.append(el("div", "gap"));
    row("help", DATA.ui.help);
    row("trash", DATA.ui.trash);
    addTab("hero", false);
    addTab("basics", false);
    open("hero", !calm);
  }

  function system() {
    const p = `${navigator.userAgentData?.platform || ""} ${navigator.platform || ""} ${navigator.userAgent}`;
    if (/android|iphone|ipad|ipod/i.test(p)) return "";
    if (/win/i.test(p)) return "windows";
    if (/mac/i.test(p)) return "mac";
    if (/linux|x11|cros/i.test(p)) return "linux";
    return "";
  }

  async function latestRelease() {
    try {
      const kept = sessionStorage.getItem("release");
      if (kept) return JSON.parse(kept);
    } catch {
      // no session storage: ask GitHub
    }
    const reply = await fetch(`https://api.github.com/repos/${REPO}/releases/latest`, {
      headers: { Accept: "application/vnd.github+json" },
    });
    if (!reply.ok) throw new Error(`GitHub said ${reply.status}`);
    const release = await reply.json();
    const kept = {
      tag: release.tag_name,
      url: release.html_url,
      files: Object.fromEntries(release.assets.map((a) => [a.name, a.browser_download_url])),
    };
    try {
      sessionStorage.setItem("release", JSON.stringify(kept));
    } catch {
      // fine, we'll ask again next time
    }
    return kept;
  }

  async function downloads() {
    const os = system();
    if (!os) return;
    const buttons = document.querySelector(".downloads");
    const all = buttons.querySelector("a");
    all.className = "";
    all.textContent = TEXT.all;
    const platforms = {
      linux: [["_linux_x64.tar.gz", TEXT.linux]],
      windows: [["_windows_x64.zip", TEXT.windows]],
      mac: [
        ["_macos_arm64.zip", TEXT.mac_arm64],
        ["_macos_x64.zip", TEXT.mac_x64],
      ],
    };
    const links = platforms[os].map(([suffix, label]) => {
      const link = el("a", "button primary", label);
      link.href = all.href;
      buttons.insertBefore(link, all);
      return [suffix, link];
    });
    let release;
    try {
      release = await latestRelease();
    } catch {
      return; // the buttons already point at the releases page
    }
    for (const [suffix, link] of links) {
      const file = Object.keys(release.files).find(name => name.endsWith(suffix));
      if (file) link.href = release.files[file];
    }
    all.href = release.url;
    document.querySelector(".download-note").prepend(`${release.tag} · `);
  }

  for (const link of document.querySelectorAll("[data-lang]")) {
    link.addEventListener("click", () => remember("lang", link.dataset.lang));
  }

  for (const date of document.querySelectorAll("[data-rates-date]")) {
    date.textContent = DATA.rates_date;
  }
  heroWindow();
  downloads();
  themes();
})();
