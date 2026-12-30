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

// Reading cursor: one word of the open paragraph. The last position in every book is remembered.
let cursor = null; // {sentence, word}
let view = null;   // the open paragraph: {slug, paragraph, bar, onSentence}
let positions = {};
try { positions = JSON.parse(localStorage.getItem("positions")) || {}; } catch {}

function setCursor(sentence, word, scroll = false) {
  const newSentence = cursor?.sentence !== sentence;
  cursor = { sentence, word };
  positions[view.slug] = { paragraph: view.paragraph, sentence, word };
  try { localStorage.setItem("positions", JSON.stringify(positions)); } catch {}
  paintCursor(scroll);
  if (newSentence) view.onSentence();
}

function paintCursor(scroll) {
  app.querySelectorAll(".word.cursor, .sentence.current").forEach((n) => n.classList.remove("cursor", "current"));
  const sentence = app.querySelector(`.sentence[data-id="${cursor.sentence}"]`);
  if (!sentence) return;
  const word = sentence.querySelector(`.word[data-side="source"][data-id="${cursor.word}"]`);
  sentence.classList.add("current");
  word?.classList.add("cursor");
  if (scroll) keepVisible(sentence, word);
}

/** Scroll when the current sentence nears the bottom of the window or is hidden by the sticky bar. */
function keepVisible(sentence, word) {
  const top = view.bar.getBoundingClientRect().bottom;
  const room = window.innerHeight - top;
  let box = sentence.getBoundingClientRect();
  if (word && box.height > room * 0.6) box = word.getBoundingClientRect(); // long sentence: follow the word
  if (box.top >= top && box.bottom <= top + room * 0.8) return;
  const calm = matchMedia("(prefers-reduced-motion: reduce)").matches;
  window.scrollBy({ top: box.top - view.bar.offsetHeight - 24, behavior: calm ? "auto" : "smooth" });
}

/** The word at the current audio time, or null before the first one. */
function spokenWord() {
  const now = audio.currentTime * 1000;
  let current = null;
  for (const item of timeline) {
    if (item.start > now) break;
    current = item;
  }
  return current;
}

function followAudio() {
  const item = spokenWord();
  if (!item || !view || (item.sentence === cursor?.sentence && item.word === cursor.word)) return;
  setCursor(item.sentence, item.word, true);
}

function follow() {
  Practice.tick(); // may pause at the end of a sentence, before the cursor moves on
  followAudio();
  if (!audio.paused) requestAnimationFrame(follow);
}

/** Move the audio to the cursor: playback continues from there, or starts there on the next play. */
function seekToCursor() {
  const item = timeline.find((t) => t.sentence === cursor.sentence && t.word === cursor.word)
    || timeline.find((t) => t.sentence === cursor.sentence);
  if (!item) return;
  const seek = () => { audio.currentTime = (item.start + 1) / 1000; }; // just inside the word
  if (audio.readyState > 0) seek();
  else audio.addEventListener("loadedmetadata", () => { if (timeline.includes(item)) seekToCursor(); }, { once: true });
}
audio.addEventListener("play", Practice.onPlay);
audio.addEventListener("play", follow);
audio.addEventListener("seeking", Practice.onSeeking);
audio.addEventListener("ended", Practice.onEnded);
audio.addEventListener("timeupdate", Practice.tick); // also runs in a background tab
for (const event of ["pause", "seeked", "ended"]) audio.addEventListener(event, followAudio);

async function voiceover(book, slug, paragraph) {
  timeline = [];
  if (!book.audio?.includes(paragraph)) return null;
  const base = `data/${slug}/audio/p${String(paragraph).padStart(4, "0")}`;
  const timings = await getJSON(`${base}.json`);
  const src = await getAudioURL(`${base}.mp3`);
  if (audio.getAttribute("src") !== src) audio.setAttribute("src", src);
  // Set together with the source, so the old audio is never matched against the new words.
  timeline = timings.sentences.flatMap((s) => s.words.map(([word, start, end]) =>
    ({ sentence: s.id, word, start, end })));
  setSpeed(settings.speed || 1);
  return el("div", { className: "voiceover" }, audio,
    el("select", { "aria-label": "Speed", onchange: (e) => { setSpeed(Number(e.target.value)); save(); } },
      ...SPEEDS.map((v) => el("option", { value: v, selected: v === (settings.speed || 1) }, `${v}×`))));
}

/** Sentence text as DOM, one clickable span per word; roots are marked inside source words. */
function renderText(text, words, side) {
  const out = el("span", { className: `text ${side}`, lang: side === "source" ? "tr" : settings.native });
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
    span.tabIndex = 0;
    span.setAttribute("role", "button");
    out.append(span);
    position = word.end;
  }
  out.append(text.slice(position));
  return out;
}

/** Highlight the clicked word and everything mapped to it, on both sides. */
function select(block, sentence, span, note) {
  const wasSelected = span.classList.contains("picked");
  document.querySelectorAll(".word.hit, .word.picked").forEach((w) => w.classList.remove("hit", "picked"));
  note.textContent = "";
  if (wasSelected) return;
  const side = span.dataset.side === "source" ? "tr" : "tgt";
  const id = Number(span.dataset.id);
  span.classList.add("picked");
  for (const group of sentence.alignment.filter((g) => g[side].includes(id))) {
    for (const [name, ids] of [["source", group.tr], ["native", group.tgt]]) {
      for (const i of ids) block.querySelector(`.word[data-side="${name}"][data-id="${i}"]`)?.classList.add("hit");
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

/** The book's glosses have no closing punctuation (it stands outside their brackets): take it from the Turkish. */
function closingMark(text, translation) {
  if (!translation || /[.!?…:]["”»’')]*$/.test(translation)) return "";
  return text.match(/([.!?…:]+)["”»’')]*$/)?.[1] ?? "";
}

/** Glosses also start in lower case, being written mid-sentence in the book: follow the Turkish sentence. */
function matchCapital(text, translation) {
  if (!/^[^\p{L}\p{N}]*\p{Lu}/u.test(text)) return translation;
  return translation.replace(/^[^\p{L}\p{N}]*\p{Ll}/u, (start) => start.toUpperCase()); // same length: word offsets hold
}

const NO_TRANSLATION = "[…]";

/** The translation as it is shown, outside the text. */
const nativeText = (sentence) => !sentence.translation ? NO_TRANSLATION
  : matchCapital(sentence.text, sentence.translation) + closingMark(sentence.text, sentence.translation);

/** The paragraph, one sentence per line, with its translation on the next line when translations are on. */
function renderParagraph(sentences, note) {
  const out = el("div", { className: "reading" });
  for (const sentence of sentences) {
    const source = renderText(sentence.text, sentence.words, "source");
    const native = renderText(matchCapital(sentence.text, sentence.translation), sentence.translation_words, "native");
    native.append(closingMark(sentence.text, sentence.translation));
    if (!sentence.translation) {
      native.textContent = NO_TRANSLATION;
      native.title = "No separate translation: see the neighbouring sentence.";
    }
    const ordered = settings.side === "source" ? [source, native] : [native, source];
    const block = el("span", { className: "sentence" }, ordered[0], ...(settings.show ? [" ", ordered[1]] : []));
    block.dataset.id = sentence.id;
    const pick = (event) => {
      const span = event.target.closest(".word");
      if (event.type === "keydown" && (!span || !["Enter", " "].includes(event.key))) return;
      event.preventDefault();
      Practice.interrupt();
      if (span?.dataset.side === "source") setCursor(sentence.id, Number(span.dataset.id));
      else if (cursor.sentence !== sentence.id) setCursor(sentence.id, sentence.words[0]?.id ?? 0);
      else if (!span) return;
      if (span?.dataset.side === "source" || spokenWord()?.sentence !== sentence.id) seekToCursor();
      if (span && settings.show) select(block, sentence, span, note);
    };
    block.addEventListener("click", pick);
    block.addEventListener("keydown", pick);
    out.append(block, " ");
  }
  return out;
}

/** Sticky bar: the player, and the grammar and practice buttons with their panel. Both always refer
 *  to the sentence under the cursor. practiceBook is the slug, or null when there is no practice. */
function readingBar(player, sentences, rules, practiceBook) {
  const toggle = (name) => el("button", { type: "button", className: "small", onclick: () => {
    settings.panel = settings.panel === name ? null : name; // one panel at a time: the bar stays small
    save();
    update();
  } });
  const grammar = toggle("grammar");
  const practice = practiceBook && toggle("practice");
  practice?.append("Practice");
  const quote = el("span", { className: "quote" });
  const panel = el("div");
  function update() {
    const sentence = sentences.find((s) => s.id === cursor.sentence);
    const comments = settings.show ? sentence.comments : [];
    const open = settings.panel === "practice" && !practice ? null : settings.panel;
    grammar.textContent = `Grammar (${sentence.grammar.length})` + (comments.length ? ` · Notes (${comments.length})` : "");
    grammar.setAttribute("aria-expanded", String(open === "grammar"));
    practice?.setAttribute("aria-expanded", String(open === "practice"));
    // The Turkish sentence, unless the text hides it: then the translation to work from.
    const hidden = !settings.show && settings.side === "native";
    quote.lang = hidden ? settings.native : "tr";
    quote.textContent = quote.title = hidden ? nativeText(sentence) : sentence.text;
    panel.className = open === "practice" ? "panel practice" : "panel";
    panel.hidden = !open;
    panel.scrollTop = 0;
    if (open === "practice") {
      panel.replaceChildren(Practice.panel(practiceBook, settings.native, sentence));
      return;
    }
    Practice.leave();
    if (open !== "grammar") return;
    panel.replaceChildren(
      sentence.grammar.length ? grammarList(sentence, rules) : el("p", { className: "muted" }, "No grammar topics for this sentence."),
      ...(comments.length ? [el("ul", { className: "comments" }, ...comments.map((c) => el("li", {}, c.text)))] : []));
  }
  const bar = el("div", { className: "bar" }, player, el("div", { className: "reference" }, grammar, practice, quote), panel);
  return { bar, update };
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
  const [index, rules, practiceAvailable] = await Promise.all([
    getJSON(`${base}/index.json`), getJSON(`data/grammar/${settings.native}/index.json`), Practice.available]);
  const ready = index.paragraphs.filter((p) => p.file);
  const saved = positions[slug];
  const target = wanted || saved?.paragraph; // a book opened without a paragraph resumes where it was left
  const at = Math.max(0, ready.findIndex((p) => p.paragraph === target));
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

  const sentences = data.sentences;
  const start = (saved?.paragraph === entry.paragraph && sentences.find((s) => s.id === saved.sentence)) || sentences[0];
  const word = start.id === saved?.sentence ? saved.word : start.words[0]?.id ?? 0;
  const note = el("p", { className: "note", "aria-live": "polite" });
  const { bar, update } = readingBar(player, sentences, rules, practiceAvailable ? slug : null);
  view = { slug, paragraph: entry.paragraph, bar, onSentence: update };
  cursor = null;

  const blocks = [
    el("p", {}, el("a", { href: "#" }, "← All texts")),
    el("h2", {}, book.title),
    el("div", { className: "controls" },
      direction(book.source_language, settings.native),
      el("button", { type: "button", className: "primary", "aria-pressed": String(settings.show),
        onclick: () => change("show", !settings.show) },
        settings.show ? "Hide translation and roots" : "Show translation and roots")),
    settings.show && el("p", { className: "muted" }, "Click a word in either language to see what it maps to. A Turkish word also moves the reading cursor there."),
    nav(),
    bar,
    renderParagraph(sentences, note),
    note,
    nav()];
  app.replaceChildren(...blocks.filter(Boolean));
  setCursor(start.id, word, start !== sentences[0] || word !== start.words[0]?.id);
  const spoken = spokenWord();
  if (audio.paused && (spoken?.sentence !== start.id || spoken.word !== word)) seekToCursor();
}

async function route() {
  const [slug, second, third] = decodeURIComponent(location.hash.slice(1)).split("/");
  Practice.leave();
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
