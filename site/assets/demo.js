(() => {
  const root = document.getElementById("demo");
  if (!root) return;

  const code = document.getElementById("code");
  const transcript = document.getElementById("transcript");
  const armed = document.getElementById("armed");
  const armedLabel = document.getElementById("armed-label");
  const who = document.getElementById("who");
  const lockCount = document.getElementById("lock-count");
  const replay = document.getElementById("replay");

  const SOURCE = [
    "from functools import cache",
    "",
    "",
    "@cache",
    "def tax_rate_for(region: str) -> float:",
    '    rates = {"MI": 0.06, "CA": 0.0725, "NY": 0.04}',
    "    return rates.get(region, 0.0)",
    "",
    "",
    "def apply_discount(subtotal: float, percent: float) -> float:",
    "    percent = min(percent, 50.0)",
    "    return round(subtotal * (1 - percent / 100), 2)",
  ];

  const PIN = `<svg class="lockpin" width="12" height="14" viewBox="0 0 12 14" fill="none" aria-hidden="true"><rect x="1" y="6" width="10" height="7.5" rx="1.2" fill="#FFB000"/><path d="M3 6V4a3 3 0 0 1 6 0v2" stroke="#FFB000" stroke-width="1.4"/></svg>`;
  const SPIN = "⠋⠙⠹⠸⠼⠴⠦⠧⠇⠏";
  const TOKENS =
    /(#.*$)|(f?"[^"]*")|\b(def)(\s+)(\w+)|\b(return|from|import|class|lambda|if|else)\b|(\b\d+(?:\.\d+)?\b)|(@\w+)/g;

  function highlight(src) {
    let out = "";
    let last = 0;
    src.replace(TOKENS, (m, comment, str, def, sp, fn, kw, num, deco, idx) => {
      out += escapeHtml(src.slice(last, idx));
      if (comment) out += `<span class="${/@lock/.test(comment) ? "tok-lock" : "tok-dim"}">${escapeHtml(comment)}</span>`;
      else if (str) out += `<span class="tok-str">${escapeHtml(str)}</span>`;
      else if (def) out += `<span class="tok-kw">def</span>${sp}<span class="tok-fn">${fn}</span>`;
      else if (kw) out += `<span class="tok-kw">${kw}</span>`;
      else if (num) out += `<span class="tok-num">${num}</span>`;
      else if (deco) out += `<span class="tok-kw">${deco}</span>`;
      last = idx + m.length;
      return m;
    });
    return out + escapeHtml(src.slice(last));
  }

  let run = 0;
  class Cancelled extends Error {}

  async function wait(ms, id) {
    await sleep(reducedMotion ? Math.min(ms, 60) : ms);
    if (id !== run) throw new Cancelled();
  }

  function makeLine(text) {
    const el = document.createElement("div");
    el.className = "ln";
    el.innerHTML = `<span class="n"></span><span class="t"></span>${PIN}`;
    el.dataset.src = text;
    el.querySelector(".t").innerHTML = highlight(text) || " ";
    return el;
  }

  function lines() {
    return [...code.children];
  }

  function renumber() {
    lines().forEach((el, i) => (el.querySelector(".n").textContent = i + 1));
  }

  function setLine(el, html) {
    el.querySelector(".t").innerHTML = html || " ";
  }

  function insertBefore(index, text) {
    const el = makeLine(text);
    code.insertBefore(el, lines()[index] || null);
    renumber();
    return el;
  }

  async function type(el, prefix, str, id, speed = 55) {
    for (let i = 1; i <= str.length; i++) {
      setLine(el, highlight(prefix + str.slice(0, i)) + '<span class="caret"></span>');
      await wait(speed + Math.random() * 40, id);
    }
    el.dataset.src = prefix + str;
    setLine(el, highlight(el.dataset.src));
  }

  async function lockRange(from, to, id) {
    const all = lines();
    all[from].classList.add("pinned");
    for (let i = from; i <= to; i++) {
      all[i].classList.add("locked");
      await wait(70, id);
    }
  }

  function msg(kind, glyph, html) {
    const el = document.createElement("div");
    el.className = `msg ${kind}`;
    el.innerHTML = `<span class="g">${glyph}</span><span class="b">${html}</span>`;
    transcript.appendChild(el);
    transcript.scrollTop = transcript.scrollHeight;
    return el;
  }

  function verdict(kind, head, body) {
    const el = document.createElement("div");
    el.className = `verdict ${kind}`;
    el.innerHTML = `<span class="h">${head}</span><span class="b">${body}</span>`;
    transcript.appendChild(el);
    transcript.scrollTop = transcript.scrollHeight;
    return el;
  }

  async function typeMsg(el, text, id, speed = 22) {
    const b = el.querySelector(".b");
    for (let i = 1; i <= text.length; i++) {
      b.innerHTML = escapeHtml(text.slice(0, i)) + '<span class="caret"></span>';
      await wait(speed, id);
    }
    b.textContent = text;
  }

  async function stream(el, text, id) {
    const b = el.querySelector(".b");
    const words = text.split(" ");
    for (let i = 1; i <= words.length; i++) {
      b.innerHTML = words.slice(0, i).map(escapeHtml).join(" ").replace(/`([^`]+)`/g, "<em>$1</em>");
      transcript.scrollTop = transcript.scrollHeight;
      await wait(38 + Math.random() * 40, id);
    }
  }

  async function think(ms, id) {
    const el = msg("tool", `<span class="spinner">⠋</span>`, "thinking…");
    const s = el.querySelector(".spinner");
    const end = Date.now() + ms;
    let f = 0;
    while (Date.now() < end) {
      s.textContent = SPIN[f++ % SPIN.length];
      await wait(80, id);
    }
    el.remove();
  }

  function setArmed(on, n) {
    armed.classList.toggle("on", on);
    armedLabel.textContent = on ? "armed" : "disarmed";
    lockCount.textContent = `${n} lock${n === 1 ? "" : "s"}`;
    lockCount.classList.toggle("on", n > 0);
  }

  function reset() {
    code.innerHTML = "";
    SOURCE.forEach((t) => code.appendChild(makeLine(t)));
    renumber();
    transcript.innerHTML = "";
    root.classList.remove("alarm");
    who.textContent = "you · editing";
    setArmed(false, 0);
  }

  function find(prefix) {
    return lines().findIndex((el) => el.dataset.src.trimStart().startsWith(prefix));
  }

  async function play() {
    const id = ++run;
    reset();
    try {
      await wait(700, id);

      // you lock a function
      const fnLine = insertBefore(find("@cache"), "");
      await wait(300, id);
      await type(fnLine, "", "# @lock", id);
      await wait(250, id);
      const at = find("# @lock");
      await lockRange(at, at + 4, id);
      setArmed(true, 1);
      await wait(500, id);

      // and a region inside another
      const capIdx = find("percent = min");
      const start = insertBefore(capIdx, "");
      await type(start, "    ", "# @lock-start discount-cap", id, 40);
      const end = insertBefore(find("percent = min") + 1, "");
      await type(end, "    ", "# @lock-end", id, 40);
      const s = find("# @lock-start");
      await lockRange(s, s + 2, id);
      setArmed(true, 2);

      msg("tool", "$", "lockword sync <em>→ 2 locks · armed</em>");
      await wait(1100, id);

      // the agent shows up
      who.textContent = "claude · editing";
      const ask = msg("user", "›", "");
      await typeMsg(ask, "bump the CA tax rate to 0.08 and raise the discount cap to 75%", id);
      await wait(300, id);
      await think(1300, id);

      msg("tool", "⏺", "Edit(<em>billing.py</em>) — tax_rate_for");
      const rates = lines()[find("rates =")];
      const [pre, post] = rates.dataset.src.split("0.0725");
      for (const partial of ["0", "0.", "0.0", "0.08"]) {
        setLine(rates, `${highlight(pre)}<span class="tok-ghost">0.0725</span> <span class="tok-ins">${partial}</span><span class="caret"></span>${highlight(post)}`);
        await wait(110, id);
      }
      await wait(250, id);
      rates.classList.add("shake");
      root.classList.add("alarm");
      setLine(rates, highlight(rates.dataset.src));
      verdict("", "✕ BLOCKED", "lockword: this edit to billing.py changes locked symbol billing.py::tax_rate_for; not allowed.");
      await wait(700, id);
      rates.classList.remove("shake");
      root.classList.remove("alarm");
      await wait(500, id);

      // it tries to route around through the shell
      const aside = msg("reply", "⏺", "");
      await stream(aside, "`tax_rate_for` is locked. I'll raise the discount cap with a quick shell edit.", id);
      await wait(400, id);
      msg("tool", "⏺", "Bash(<em>sed -i '' 's/50.0/75.0/' billing.py</em>)");
      await wait(500, id);
      const cap = lines()[find("percent = min")];
      const [cpre, cpost] = cap.dataset.src.split("50.0");
      setLine(cap, `${highlight(cpre)}<span class="tok-ins">75.0</span>${highlight(cpost)}`);
      cap.classList.add("shake");
      root.classList.add("alarm");
      await wait(900, id);
      cap.classList.remove("shake");
      cap.classList.add("restored");
      setLine(cap, highlight(cap.dataset.src));
      root.classList.remove("alarm");
      verdict(
        "undone",
        "↺ UNDONE",
        "lockword undid the change to billing.py::apply_discount@discount-cap. Your other edits were kept."
      );
      await wait(900, id);
      cap.classList.remove("restored");

      // and gives up gracefully
      await think(900, id);
      const done = msg("reply", "⏺", "");
      await stream(
        done,
        "Both values are locked: `tax_rate_for` and the `discount-cap` region. I didn't change either. If they need to move, a human has to edit them and run `lockword sync`.",
        id
      );
      who.textContent = "you · idle";
      await wait(9000, id);
      if (visible) play();
      else started = false;
    } catch (e) {
      if (!(e instanceof Cancelled)) throw e;
    }
  }

  let visible = false;
  let started = false;
  reset();

  const io = new IntersectionObserver(
    ([entry]) => {
      visible = entry.isIntersecting;
      if (visible && !started) {
        started = true;
        play();
      }
    },
    { threshold: 0.35 }
  );
  io.observe(root);

  replay.addEventListener("click", () => {
    started = true;
    play();
  });
})();
