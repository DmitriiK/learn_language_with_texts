// Practice mode: type or say the sentence under the reading cursor in Turkish and have it checked.
// Playing audio while the practice panel is open pauses after each sentence, to repeat it.
// Needs the local server (src/practice/server.py); without it the Practice button is not shown.
// Loaded before app.js; uses its el, settings, save, audio and timeline.
const Practice = (() => {
  const PAUSES = [1, 1.5, 2, 3]; // pause length as a multiple of the sentence's playing time
  const MAX_RECORDING_MS = 60_000;
  const SAMPLE_RATE = 16_000;
  const drafts = new Map(); // "<book>/<language>/<sentence>" -> {text, result, note, busy, error}
  const available = fetch("api/health").then((r) => r.ok && r.json()).then((j) => !!j.practice).catch(() => false);

  let shown = null;     // the panel on screen: {key, book, language, sentenceId, root}
  let recording = null; // {recorder, draft}
  let starting = false; // waiting for the microphone
  let target = null;    // drill: the sentence being listened to
  let wait = null;      // drill: the pause for repeating it, {until, timer}
  let turn = null;      // element showing the countdown
  let repeated = null;  // drill: the sentence of the latest pause

  const hasWord = (text) => /[\p{L}\p{N}]/u.test(text);
  const current = () => drafts.get(shown.key);
  /** Redraw, if the panel on screen still belongs to this draft. */
  const refresh = (draft) => { if (shown && current() === draft) render(); };

  /** The learner is answering: stop the audio, so that the panel stays on this sentence. */
  function engage() {
    cancelWait();
    audio.pause();
  }

  // ---------------------------------------------------------- panel

  function panel(book, language, sentence) {
    const key = `${book}/${language}/${sentence.id}`;
    if (shown?.key !== key) {
      cancelWait();
      stopRecording();
    }
    if (!drafts.has(key)) drafts.set(key, { text: "" });
    shown = { key, book, language, sentenceId: sentence.id, root: el("div") };
    render();
    return shown.root;
  }

  function render() {
    const draft = current();
    turn = el("span", { className: "turn", role: "status" });
    const actions = el("div", { className: "practice-actions" });
    const pause = el("label", { className: "muted pause" }, "Repeat pause ", el("select", {
      onchange: (e) => { settings.pause = Number(e.target.value); save(); },
    }, ...PAUSES.map((v) => el("option", { value: v, selected: v === (settings.pause || 1.5) }, `${v}×`))));
    const content = draft.result ? resultView(draft, actions) : editView(draft, actions);
    if (draft.busy) actions.append(el("span", { className: "muted", role: "status" }, draft.busy));
    if (draft.error) actions.append(el("span", { className: "problem", role: "alert" }, draft.error));
    actions.append(turn, pause);
    shown.root.replaceChildren(...content, actions);
    showWait();
  }

  function editView(draft, actions) {
    const submit = el("button", {
      type: "button", className: "small", disabled: !!draft.busy, hidden: !hasWord(draft.text), onclick: check,
    }, "Evaluate");
    const input = el("textarea", {
      lang: "tr", rows: 2, spellcheck: false, readOnly: !!draft.busy, value: draft.text,
      placeholder: "Say or write this sentence in Turkish", "aria-label": "Your Turkish sentence",
      onfocus: engage,
      onclick: engage, // the box may have kept the focus from before
      oninput: () => {
        engage();
        draft.text = input.value;
        submit.hidden = !hasWord(draft.text);
      },
      onkeydown: (e) => {
        if (e.key !== "Enter" || e.shiftKey || e.isComposing) return;
        e.preventDefault();
        check();
      },
    });
    // Autocorrection would hide the mistakes to be found.
    input.setAttribute("autocorrect", "off");
    input.setAttribute("autocapitalize", "off");
    input.setAttribute("autocomplete", "off");
    const speaking = recording?.draft === draft && recording.recorder.state === "recording";
    const microphone = el("button", {
      type: "button", "aria-pressed": String(speaking), disabled: !!draft.busy,
      "aria-label": speaking ? "Stop recording" : "Say it", onclick: toggleRecording,
    }, speaking ? "Stop" : "Speak");
    actions.append(submit);
    return [el("div", { className: "answer-row" }, input, microphone)];
  }

  /** The answer with correct and partly correct words marked; a partly correct one explains itself. */
  function resultView(draft, actions) {
    const { result } = draft;
    const characters = Array.from(result.text); // offsets from the server count code points
    const explanation = el("p", { className: "explanation", "aria-live": "polite" }, draft.note || "");
    const answer = el("p", { className: "answer", lang: "tr" });
    let position = 0;
    for (const word of result.user_words) {
      answer.append(characters.slice(position, word.start).join(""));
      const match = result.matches.find((m) => m.user_word_ids.includes(word.id));
      const props = { className: match?.status || "", textContent: characters.slice(word.start, word.end).join("") };
      if (match?.note) {
        const explain = () => { draft.note = explanation.textContent = match.note; };
        Object.assign(props, {
          title: match.note, tabIndex: 0, role: "button", onclick: explain,
          onkeydown: (e) => { if (["Enter", " "].includes(e.key)) { e.preventDefault(); explain(); } },
        });
      }
      answer.append(el("span", props));
      position = word.end;
    }
    answer.append(characters.slice(position).join(""));
    actions.append(
      el("button", { type: "button", className: "small", onclick: () => {
        draft.result = null;
        render();
        shown.root.querySelector("textarea").focus();
      } }, "Edit"),
      el("span", { className: "summary" },
        el("span", { className: "correct" }, `Correct ${result.correct}`), " · ",
        el("span", { className: "partial" }, `Partly ${result.partial}`), " · ",
        `Missed ${result.missed}`));
    return [answer, explanation];
  }

  // ---------------------------------------------------------- server

  async function post(url, type, body) {
    const response = await fetch(url, { method: "POST", headers: { "Content-Type": type }, body });
    const data = await response.json().catch(() => ({}));
    if (!response.ok) throw new Error(typeof data.detail === "string" ? data.detail : `HTTP ${response.status}`);
    return data;
  }

  async function run(draft, label, task) {
    Object.assign(draft, { busy: label, error: "" });
    refresh(draft);
    try {
      await task();
    } catch (error) {
      draft.error = error.message;
    }
    draft.busy = "";
    refresh(draft);
  }

  function check() {
    const { book, language, sentenceId } = shown;
    const draft = current();
    const text = draft.text.normalize("NFC").trim();
    if (!hasWord(text) || draft.busy) return;
    engage();
    run(draft, "Checking…", async () => {
      const result = await post("api/evaluate", "application/json",
        JSON.stringify({ book, language, sentence_id: sentenceId, text }));
      Object.assign(draft, { result: { ...result, text }, note: "" });
    });
  }

  // ---------------------------------------------------------- voice input

  async function toggleRecording() {
    if (recording) return stopRecording();
    if (starting) return;
    engage();
    const { key } = shown;
    const draft = current();
    let stream;
    starting = true;
    try {
      stream = await navigator.mediaDevices.getUserMedia({ audio: true });
    } catch (error) {
      draft.error = `No microphone: ${error.message}`;
      return refresh(draft);
    } finally {
      starting = false;
    }
    const release = () => stream.getTracks().forEach((track) => track.stop());
    if (shown?.key !== key) return release(); // moved on while the browser was asking
    const recorder = new MediaRecorder(stream);
    const chunks = [];
    const limit = setTimeout(stopRecording, MAX_RECORDING_MS);
    recorder.ondataavailable = (e) => chunks.push(e.data);
    recorder.onstop = () => {
      clearTimeout(limit);
      release();
      recording = null;
      run(draft, "Writing down what you said…", async () => {
        const wav = await toWav(new Blob(chunks, { type: recorder.mimeType }));
        const { text } = await post("api/transcribe", "audio/wav", wav);
        if (!text) throw new Error("No speech heard.");
        Object.assign(draft, { text: [draft.text.trim(), text].filter(Boolean).join(" "), result: null });
      });
    };
    recording = { recorder, draft };
    draft.error = "";
    recorder.start();
    refresh(draft);
  }

  function stopRecording() {
    if (recording?.recorder.state === "recording") recording.recorder.stop();
  }

  /** The speech model does not read what browsers record (WebM, MP4): make a 16 kHz mono WAV. */
  async function toWav(blob) {
    const context = new AudioContext();
    const decoded = await context.decodeAudioData(await blob.arrayBuffer()).finally(() => context.close());
    const offline = new OfflineAudioContext(1, Math.max(1, Math.ceil(decoded.duration * SAMPLE_RATE)), SAMPLE_RATE);
    const source = offline.createBufferSource();
    source.buffer = decoded;
    source.connect(offline.destination);
    source.start();
    const samples = (await offline.startRendering()).getChannelData(0);
    const view = new DataView(new ArrayBuffer(44 + samples.length * 2));
    const chars = (at, value) => [...value].forEach((c, i) => view.setUint8(at + i, c.charCodeAt(0)));
    chars(0, "RIFF");
    view.setUint32(4, 36 + samples.length * 2, true);
    chars(8, "WAVEfmt ");
    view.setUint32(16, 16, true);              // size of the format block
    view.setUint16(20, 1, true);               // PCM
    view.setUint16(22, 1, true);               // mono
    view.setUint32(24, SAMPLE_RATE, true);
    view.setUint32(28, SAMPLE_RATE * 2, true); // bytes per second
    view.setUint16(32, 2, true);               // bytes per sample
    view.setUint16(34, 16, true);              // bits per sample
    chars(36, "data");
    view.setUint32(40, samples.length * 2, true);
    samples.forEach((s, i) => view.setInt16(44 + i * 2, Math.max(-1, Math.min(1, s)) * 0x7fff, true));
    return new Blob([view.buffer], { type: "audio/wav" });
  }

  // ---------------------------------------------------------- repeat drill

  /** Start and end of every sentence in the audio, and where the next one starts (ms). */
  function segments() {
    const out = [];
    for (const { sentence, start, end } of timeline) {
      const last = out.at(-1);
      if (last?.id === sentence) {
        last.end = Math.max(last.end, end);
      } else {
        if (last) last.next = start;
        out.push({ id: sentence, start, end, next: Infinity });
      }
    }
    return out;
  }

  /** Called while the audio plays: pause when the sentence being listened to is over. */
  function tick() {
    if (!shown || audio.paused || audio.seeking) return;
    const now = audio.currentTime * 1000;
    if (!target || now < target.start - 1000 || now > target.end + 1000) {
      target = segments().find((s) => s.end > now + 100);
    }
    if (!target) return;
    const stop = Math.min(target.end + 150, target.next - 50);
    if (now < stop) return;
    audio.pause();
    if (now >= target.next) audio.currentTime = stop / 1000; // ran late: stay on this sentence
    startWait(target, true);
    target = null;
  }

  function startWait(segment, resume) {
    cancelWait();
    repeated = segment.id;
    const length = (segment.end - segment.start) / audio.playbackRate * (settings.pause || 1.5);
    const until = Date.now() + Math.max(2000, length);
    wait = { until, timer: setInterval(() => {
      if (Date.now() < until) return showWait();
      cancelWait();
      if (resume) audio.play();
    }, 200) };
    showWait();
  }

  function cancelWait() {
    clearInterval(wait?.timer);
    wait = null;
    showWait();
  }

  function showWait() {
    if (turn) turn.textContent = wait ? `Your turn… ${Math.max(1, Math.ceil((wait.until - Date.now()) / 1000))} s` : "";
  }

  // ---------------------------------------------------------- events from the reader

  return {
    available,
    panel,
    tick,
    interrupt: cancelWait,
    /** The panel is closed or the page is being redrawn. */
    leave() {
      cancelWait();
      stopRecording();
      shown = turn = target = repeated = null;
    },
    onPlay() {
      cancelWait();
      stopRecording(); // the microphone would pick up the playback
      target = null;
    },
    onSeeking() { target = null; },
    /** The last sentence can run to the end of the file, before a tick sees it finish. */
    onEnded() {
      const last = shown && segments().at(-1);
      if (last && last.id !== repeated) startWait(last, false);
    },
  };
})();
