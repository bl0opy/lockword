const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const reducedMotion = matchMedia("(prefers-reduced-motion: reduce)").matches;

function escapeHtml(s) {
  return s.replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;");
}

function initReveal() {
  const els = document.querySelectorAll(".reveal:not(.in)");
  if (reducedMotion || !("IntersectionObserver" in window)) {
    els.forEach((el) => el.classList.add("in"));
    return;
  }
  const io = new IntersectionObserver(
    (entries) => {
      entries.forEach((e) => {
        if (!e.isIntersecting) return;
        e.target.classList.add("in");
        io.unobserve(e.target);
      });
    },
    { rootMargin: "0px 0px -8% 0px" }
  );
  els.forEach((el) => io.observe(el));
}

const GLYPHS = "!<>-_\\/[]{}=+*^?#@$%01";

// Each character swaps exactly once, left to right, and fades in: no flicker, nothing near 3 Hz.
const REVEAL_STEP_MS = 140;
const REVEAL_COOLDOWN_MS = 6000;

async function scramble(el) {
  if (el.dataset.busy) return;
  el.dataset.busy = "1";
  const chars = [...el.dataset.text];
  el.innerHTML = chars
    .map((ch) => (ch === " " ? " " : `<span class="glitch">${escapeHtml(GLYPHS[(Math.random() * GLYPHS.length) | 0])}</span>`))
    .join("");
  const spans = [...el.querySelectorAll(".glitch")];
  const letters = chars.filter((ch) => ch !== " ");
  for (let i = 0; i < spans.length; i++) {
    await sleep(REVEAL_STEP_MS);
    spans[i].textContent = letters[i];
    spans[i].className = "settle";
  }
  await sleep(600);
  el.textContent = el.dataset.text;
  setTimeout(() => delete el.dataset.busy, REVEAL_COOLDOWN_MS);
}

function initScramble() {
  if (reducedMotion) return;
  document.querySelectorAll(".scramble").forEach((el) => {
    setTimeout(() => scramble(el), 500);
    el.addEventListener("mouseenter", () => scramble(el));
  });
}

initReveal();
initScramble();
