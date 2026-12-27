// Static reader. Routes: "#" = list of texts, "#<slug>/<paragraph>" = reader,
// "#grammar/<lang>" = grammar index, "#grammar/<lang>/<topic_id>" = one grammar page.
const app = document.getElementById("app");
const NATIVE = { en: "English", ru: "Русский" };
const SOURCE = { tr: "Türkçe" };
const cache = new Map();

const settings = { native: "en", side: "source", show: false };
try { Object.assign(settings, JSON.parse(localStorage.getItem("reader") || "{}")); } catch {}
const save = () => { try { localStorage.setItem("reader", JSON.stringify(settings)); } catch {} };

async function getJSON(url) {
  if (!cache.has(url)) {
    const response = await fetch(url);
    if (!response.ok) throw new Error(`${url}: HTTP ${response.status}`);
    cache.set(url, await response.json());
  }
  return cache.get(url);
}

function el(tag, props = {}, ...children) {
  const node = document.createElement(tag);
  for (const [key, value] of Object.entries(props)) {
    if (key.startsWith("on")) node.addEventListener(key.slice(2), value);
    else if (key in node) node[key] = value;
    else node.setAttribute(key, value);
  }
  node.append(...children.filter((c) => c !== null && c !== false && c !== undefined));
  return node;
}

// ------------------------------------------------------------ list of texts

async function showLibrary() {
  const books = await getJSON("data/books.json");
  app.replaceChildren(
    el("h2", {}, "Books and texts"),
    el("ul", { className: "books" }, ...books.map((b) => el("li", {},
      el("a", { href: `#${b.slug}` },
        el("strong", {}, b.title),
        el("span", { className: "muted" },
          `${SOURCE[b.source_language]} → ${b.languages.map((l) => NATIVE[l]).join(", ")} · ` +
          `${b.ready} of ${b.total} paragraphs available`))))));
}

// ------------------------------------------------------------ reader

/** Sentence text as DOM, one clickable span per word; roots are marked inside source words. */
function renderText(text, words, side) {
  const out = el("p", { className: `text ${side}`, lang: side === "source" ? "tr" : settings.native });
  let position = 0;
  for (const word of words) {
    out.append(text.slice(position, word.start));
    const surface = text.slice(word.start, word.end);
    const span = el("span", { className: "word" });
    span.dataset.side = side;
    span.dataset.id = word.id;
    if (side === "source" && settings.show && word.root) {
      span.append(el("b", { className: "root" }, surface.slice(0, word.root.length)), surface.slice(word.root.length));
    } else span.textContent = surface;
    if (settings.show) { span.tabIndex = 0; span.setAttribute("role", "button"); }
    out.append(span);
    position = word.end;
  }
  out.append(text.slice(position));
  return out;
}

/** Highlight the clicked word and everything mapped to it, on both sides. */
function select(card, sentence, span, note) {
  const wasSelected = span.classList.contains("picked");
  document.querySelectorAll(".word.hit, .word.picked").forEach((w) => w.classList.remove("hit", "picked"));
  document.querySelectorAll(".note").forEach((n) => { n.textContent = ""; });
  if (wasSelected) return;
  const side = span.dataset.side === "source" ? "tr" : "tgt";
  const id = Number(span.dataset.id);
  span.classList.add("picked");
  for (const group of sentence.alignment.filter((g) => g[side].includes(id))) {
    for (const [name, ids] of [["source", group.tr], ["native", group.tgt]]) {
      for (const i of ids) card.querySelector(`.word[data-side="${name}"][data-id="${i}"]`)?.classList.add("hit");
    }
    if (group.note) note.textContent = group.note;
  }
}

const topicName = (topic) => `${topic.topic_name} · ${topic.topic_name_tr}`;

/** Links to the grammar pages used in a sentence, each topic once. */
function grammarList(sentence, topics) {
  const ids = [...new Set(sentence.grammar.map((g) => g.topic_id))];
  return el("ul", { className: "grammar" }, ...ids.map((id) => {
    const topic = topics.find((t) => t.topic_id === id);
    return el("li", {}, el("a", { href: `#grammar/${settings.native}/${id}`, target: "_blank", rel: "noopener" },
      topic ? topicName(topic) : id));
  }));
}

// ------------------------------------------------------------ grammar pages

const languageToggle = (languages, current, topicId) => el("div", { className: "controls" },
  toggle("Language", Object.fromEntries(languages.map((l) => [l, NATIVE[l]])), current, (language) => {
    settings.native = language;
    save();
    location.hash = ["grammar", language, topicId].filter(Boolean).join("/");
  }));

async function showGrammarIndex(language) {
  const topics = await getJSON(`data/grammar/${language}/index.json`);
  const levels = [...new Set(topics.map((t) => t.level))];
  app.replaceChildren(
    el("p", {}, el("a", { href: "#" }, "← All texts")),
    el("h2", {}, "Grammar reference"),
    languageToggle(Object.keys(NATIVE), language),
    ...levels.flatMap((level) => [
      el("h3", {}, level),
      el("ul", {}, ...topics.filter((t) => t.level === level).map((t) =>
        el("li", {}, el("a", { href: `#grammar/${language}/${t.topic_id}` }, topicName(t))))),
    ]));
}

const table = (data) => el("div", { className: "scroll" }, el("table", {},
  el("thead", {}, el("tr", {}, ...data.headers.map((h) => el("th", {}, h)))),
  el("tbody", {}, ...data.rows.map((row) => el("tr", {}, ...row.map((cell) => el("td", {}, cell)))))));

async function showTopic(language, id) {
  const topic = await getJSON(`data/grammar/${language}/${id}.json`);
  app.replaceChildren(
    el("p", {}, el("a", { href: `#grammar/${language}` }, "← All grammar topics")),
    el("h2", {}, topic.topic_name),
    el("p", { className: "muted" }, el("span", { lang: "tr" }, topic.topic_name_tr), ` · ${topic.level}`),
    languageToggle(Object.keys(NATIVE), language, id),
    el("p", {}, topic.description),
    ...topic.rules.map((rule) => el("section", { className: "rule" },
      el("h3", {}, rule.title),
      el("p", {}, rule.explanation),
      rule.pattern && el("p", {}, el("code", {}, rule.pattern)),
      rule.table && table(rule.table),
      el("ul", {}, ...(rule.examples || []).map((e) =>
        el("li", {}, el("b", { lang: "tr" }, e.tr), ` — ${e.translation}`))))),
    topic.exceptions.length > 0 && el("section", {}, el("h3", {}, "Exceptions"),
      el("ul", {}, ...topic.exceptions.map((e) => el("li", {}, e)))),
    topic.common_mistakes.length > 0 && el("section", {}, el("h3", {}, "Common mistakes"),
      el("ul", {}, ...topic.common_mistakes.map((m) => el("li", {},
        el("s", { lang: "tr" }, m.wrong), " → ", el("b", { lang: "tr" }, m.correct), `. ${m.explanation}`)))),
    el("p", { className: "muted" }, "Sources: ", ...topic.source_urls.map((url, i) =>
      el("a", { href: url, target: "_blank", rel: "noopener" }, `[${i + 1}] `))));
}

function sentenceCard(sentence, rules) {
  const note = el("p", { className: "note", "aria-live": "polite" });
  const source = renderText(sentence.text, sentence.words, "source");
  const native = renderText(sentence.translation, sentence.translation_words, "native");
  if (!sentence.translation) native.textContent = "No separate translation: see the neighbouring sentence.";
  const ordered = settings.side === "source" ? [source, native] : [native, source];
  const card = el("article", { className: "sentence" }, ...(settings.show ? ordered : ordered.slice(0, 1)));

  if (settings.show) {
    const pick = (event) => {
      const span = event.target.closest(".word");
      if (!span || (event.type === "keydown" && !["Enter", " "].includes(event.key))) return;
      event.preventDefault();
      select(card, sentence, span, note);
    };
    card.addEventListener("click", pick);
    card.addEventListener("keydown", pick);
    card.append(note);
  }

  const extras = el("div", { className: "extras" });
  const panel = (label, build) => {
    let content = null;
    const button = el("button", {
      type: "button", className: "small", "aria-expanded": "false",
      onclick: () => {
        if (content) { content.remove(); content = null; }
        else { content = build(); card.append(content); }
        button.setAttribute("aria-expanded", String(!!content));
      },
    }, label);
    extras.append(button);
  };
  if (sentence.grammar.length) panel(`Grammar (${sentence.grammar.length})`, () => grammarList(sentence, rules));
  if (settings.show && sentence.comments.length) {
    panel(`Notes (${sentence.comments.length})`,
      () => el("ul", { className: "comments" }, ...sentence.comments.map((c) => el("li", {}, c.text))));
  }
  card.append(extras);
  return card;
}

function toggle(label, options, current, onPick) {
  return el("fieldset", {}, el("legend", {}, label), ...Object.entries(options).map(([value, text]) =>
    el("button", { type: "button", "aria-pressed": String(value === current), onclick: () => onPick(value) }, text)));
}

async function showBook(slug, wanted) {
  const book = (await getJSON("data/books.json")).find((b) => b.slug === slug);
  if (!book) return showLibrary();
  if (!book.languages.includes(settings.native)) settings.native = book.languages[0];
  const base = `data/${slug}/${settings.native}`;
  const [index, rules] = await Promise.all([
    getJSON(`${base}/index.json`), getJSON(`data/grammar/${settings.native}/index.json`)]);
  const ready = index.paragraphs.filter((p) => p.file);
  const at = Math.max(0, ready.findIndex((p) => p.paragraph === wanted));
  const entry = ready[at];
  const data = await getJSON(`${base}/${entry.file}`);

  const go = (i) => { location.hash = `${slug}/${ready[i].paragraph}`; };
  const change = (key, value) => { settings[key] = value; save(); route(); };
  const nav = () => el("nav", { className: "pager" },
    el("button", { type: "button", disabled: at === 0, onclick: () => go(at - 1) }, "← Previous"),
    el("select", { "aria-label": "Paragraph", onchange: (e) => go(Number(e.target.value)) },
      ...ready.map((p, i) => el("option", { value: i, selected: i === at }, `${p.paragraph}. ${p.preview}`))),
    el("button", { type: "button", disabled: at === ready.length - 1, onclick: () => go(at + 1) }, "Next →"));

  app.replaceChildren(
    el("p", {}, el("a", { href: "#" }, "← All texts")),
    el("h2", {}, book.title),
    el("div", { className: "controls" },
      toggle("Read in", { source: SOURCE[book.source_language], native: NATIVE[settings.native] },
        settings.side, (v) => change("side", v)),
      toggle("Native language", Object.fromEntries(book.languages.map((l) => [l, NATIVE[l]])),
        settings.native, (v) => change("native", v)),
      el("button", { type: "button", className: "primary", "aria-pressed": String(settings.show),
        onclick: () => change("show", !settings.show) },
        settings.show ? "Hide translation and roots" : "Show translation and roots")),
    settings.show && el("p", { className: "muted" }, "Click a word in either language to see what it maps to."),
    nav(),
    ...data.sentences.map((s) => sentenceCard(s, rules)),
    nav());
}

async function route() {
  const [slug, second, third] = decodeURIComponent(location.hash.slice(1)).split("/");
  try {
    if (slug === "grammar") {
      const language = second in NATIVE ? second : settings.native;
      await (third ? showTopic(language, third) : showGrammarIndex(language));
    } else await (slug ? showBook(slug, Number(second)) : showLibrary());
  } catch (error) {
    app.replaceChildren(el("p", { className: "error" }, `Could not load the data. ${error.message}`));
  }
}

window.addEventListener("hashchange", () => { route(); window.scrollTo(0, 0); });
route();
