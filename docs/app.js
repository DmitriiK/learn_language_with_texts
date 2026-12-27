// Static reader. Routes: "#" = list of texts, "#<slug>/<paragraph>" = reader,
// "#grammar/<lang>" = grammar index, "#grammar/<lang>/<topic_id>" = one grammar page.
const app = document.getElementById("app");
const NATIVE = { en: "English", ru: "Русский" };
const SOURCE = { tr: "Türkçe" };
const LANGUAGE_NAMES = { ...SOURCE, ...NATIVE };
const cache = new Map();

const settings = { native: "en", side: "source", show: false };
try { Object.assign(settings, JSON.parse(localStorage.getItem("reader") || "{}")); } catch {}
const save = () => { try { localStorage.setItem("reader", JSON.stringify(settings)); } catch {} };

/** A paragraph's audio held in memory: seeking then works even if the server lacks range requests. */
async function getAudioURL(url) {
  if (!cache.has(url)) {
    const response = await fetch(url);
    if (!response.ok) throw new Error(`${url}: HTTP ${response.status}`);
    cache.set(url, URL.createObjectURL(await response.blob()));
  }
  return cache.get(url);
}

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

/** Country flag as an image (emoji flags are not drawn on Windows). */
const flag = (language) => el("img", {
  className: "flag", src: `flags/${language}.svg`,
  alt: LANGUAGE_NAMES[language], title: LANGUAGE_NAMES[language] });

/** User preference in the header: the native language, used by every page. */
function preferences(current) {
  document.getElementById("preferences").replaceChildren(...Object.keys(NATIVE).map((language) =>
    el("button", {
      type: "button", className: "flag-button", "aria-pressed": String(language === current),
      "aria-label": `Native language: ${NATIVE[language]}`,
      onclick: () => {
        settings.native = language;
        save();
        const [page, , topic] = location.hash.slice(1).split("/");
        // Grammar pages carry the language in their address.
        if (page === "grammar") location.hash = ["grammar", language, topic].filter(Boolean).join("/");
        else route();
      },
    }, flag(language))));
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
          flag(b.source_language), " → ", ...b.languages.map(flag),
          ` · ${b.ready} of ${b.total} paragraphs available`))))));
}

// ------------------------------------------------------------ reader

// One player for the whole app, so that re-rendering the page does not interrupt playback.
const audio = el("audio", { controls: true });
const SPEEDS = [0.5, 0.65, 0.8, 0.9, 1, 1.15, 1.3, 1.5];
let timeline = []; // words of the loaded paragraph: {sentence, word, start, end} in ms

function setSpeed(speed) {
  settings.speed = speed;
  audio.defaultPlaybackRate = audio.playbackRate = speed; // loading a new file resets to the default
}

/** Reading cursor: mark the Turkish word being spoken. */
function moveCursor() {
  const now = audio.currentTime * 1000;
  let current = null;
  if (now > 0 && !audio.ended) {
    for (const item of timeline) {
      if (item.start > now) break;
      current = item;
    }
  }
  const span = current && app.querySelector(
    `.sentence[data-id="${current.sentence}"] .word[data-side="source"][data-id="${current.word}"]`);
  app.querySelectorAll(".word.spoken").forEach((w) => w !== span && w.classList.remove("spoken"));
  span?.classList.add("spoken");
}

function follow() {
  moveCursor();
  if (!audio.paused) requestAnimationFrame(follow);
}
/** Move the audio to a word: playback continues from there, or starts there on the next play. */
function seek(sentenceId, wordId) {
  const item = timeline.find((t) => t.sentence === sentenceId && t.word === wordId);
  if (!item) return;
  audio.currentTime = (item.start + 1) / 1000; // just inside the word, so the cursor lands on it
  moveCursor();
}
audio.addEventListener("play", follow);
for (const event of ["pause", "seeked", "ended"]) audio.addEventListener(event, moveCursor);

async function voiceover(book, slug, paragraph) {
  timeline = [];
  if (!book.audio?.includes(paragraph)) return null;
  const base = `data/${slug}/audio/p${String(paragraph).padStart(4, "0")}`;
  const timings = await getJSON(`${base}.json`);
  timeline = timings.sentences.flatMap((s) => s.words.map(([word, start, end]) =>
    ({ sentence: s.id, word, start, end })));
  const src = await getAudioURL(`${base}.mp3`);
  if (audio.getAttribute("src") !== src) audio.setAttribute("src", src);
  setSpeed(settings.speed || 1);
  return el("div", { className: "voiceover" }, audio,
    el("select", { "aria-label": "Speed", onchange: (e) => { setSpeed(Number(e.target.value)); save(); } },
      ...SPEEDS.map((v) => el("option", { value: v, selected: v === (settings.speed || 1) }, `${v}×`))));
}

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
    // Turkish words are always clickable when there is audio; translations only show the mapping.
    if (settings.show || (side === "source" && timeline.length)) { span.tabIndex = 0; span.setAttribute("role", "button"); }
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

async function showGrammarIndex(language) {
  const topics = await getJSON(`data/grammar/${language}/index.json`);
  const levels = [...new Set(topics.map((t) => t.level))];
  app.replaceChildren(
    el("p", {}, el("a", { href: "#" }, "← All texts")),
    el("h2", {}, "Grammar reference"),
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

  card.dataset.id = sentence.id;

  const pick = (event) => {
    const span = event.target.closest('.word[role="button"]');
    if (!span || (event.type === "keydown" && !["Enter", " "].includes(event.key))) return;
    event.preventDefault();
    if (span.dataset.side === "source") seek(sentence.id, Number(span.dataset.id));
    if (settings.show) select(card, sentence, span, note);
  };
  card.addEventListener("click", pick);
  card.addEventListener("keydown", pick);
  if (settings.show) card.append(note);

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

/** One button showing the reading direction; clicking swaps which language comes first. */
function direction(source, native) {
  const order = settings.side === "source" ? [source, native] : [native, source];
  return el("button", {
    type: "button", className: "direction",
    "aria-label": `${LANGUAGE_NAMES[order[0]]} first, then ${LANGUAGE_NAMES[order[1]]}. Swap`,
    onclick: () => { settings.side = settings.side === "source" ? "native" : "source"; save(); route(); },
  }, flag(order[0]), " → ", flag(order[1]));
}

async function showBook(slug, wanted) {
  const book = (await getJSON("data/books.json")).find((b) => b.slug === slug);
  if (!book) return showLibrary();
  if (!book.languages.includes(settings.native)) settings.native = book.languages[0];
  preferences(settings.native);
  const base = `data/${slug}/${settings.native}`;
  const [index, rules] = await Promise.all([
    getJSON(`${base}/index.json`), getJSON(`data/grammar/${settings.native}/index.json`)]);
  const ready = index.paragraphs.filter((p) => p.file);
  const at = Math.max(0, ready.findIndex((p) => p.paragraph === wanted));
  const entry = ready[at];
  const data = await getJSON(`${base}/${entry.file}`);
  const player = await voiceover(book, slug, entry.paragraph);

  const go = (i) => { location.hash = `${slug}/${ready[i].paragraph}`; };
  const change = (key, value) => { settings[key] = value; save(); route(); };
  const nav = () => el("nav", { className: "pager" },
    el("button", { type: "button", disabled: at === 0, onclick: () => go(at - 1) }, "← Previous"),
    el("select", { "aria-label": "Paragraph", onchange: (e) => go(Number(e.target.value)) },
      ...ready.map((p, i) => el("option", { value: i, selected: i === at }, `${p.paragraph}. ${p.preview}`))),
    el("button", { type: "button", disabled: at === ready.length - 1, onclick: () => go(at + 1) }, "Next →"));

  const blocks = [
    el("p", {}, el("a", { href: "#" }, "← All texts")),
    el("h2", {}, book.title),
    el("div", { className: "controls" },
      direction(book.source_language, settings.native),
      el("button", { type: "button", className: "primary", "aria-pressed": String(settings.show),
        onclick: () => change("show", !settings.show) },
        settings.show ? "Hide translation and roots" : "Show translation and roots")),
    settings.show && el("p", { className: "muted" }, "Click a word in either language to see what it maps to. A Turkish word also moves the audio there."),
    nav(),
    player,
    ...data.sentences.map((s) => sentenceCard(s, rules)),
    nav()];
  app.replaceChildren(...blocks.filter(Boolean));
  moveCursor();
}

async function route() {
  const [slug, second, third] = decodeURIComponent(location.hash.slice(1)).split("/");
  try {
    if (slug === "grammar") {
      const language = second in NATIVE ? second : settings.native;
      preferences(language);
      await (third ? showTopic(language, third) : showGrammarIndex(language));
    } else {
      preferences(settings.native);
      await (slug ? showBook(slug, Number(second)) : showLibrary());
    }
  } catch (error) {
    app.replaceChildren(el("p", { className: "error" }, `Could not load the data. ${error.message}`));
  }
}

window.addEventListener("hashchange", () => { route(); window.scrollTo(0, 0); });
route();
