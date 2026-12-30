// The lines CodePeek returned for each question: [file, first, last]
const HITS = {
  cancel: [[0, 150, 160]],
  callers: [[0, 657, 657], [0, 693, 693]],
  tests: [[1, 1496, 1501], [1, 1503, 1523], [1, 1525, 1535]],
};
const NAMES = ["schedule/__init__.py, 945 lines", "test_schedule.py, 1,599 lines"];
const files = FILM.map((text) => text.split("\n"));
const canvas = document.getElementById("film");
const ctx = canvas.getContext("2d");
const sideBySide = matchMedia("(min-width: 70rem)");
const still = matchMedia("(prefers-reduced-motion: reduce)");
let answer = "cancel";
let frame;

// Choose the column count that keeps the shrunken text close to its real proportions.
function layout(width, height) {
  const top = 34, pad = 14, gap = 7;
  let best;
  for (let rows = 60; rows < 700; rows += 4) {
    const counts = files.map((lines) => Math.ceil(lines.length / rows));
    const column = (width - pad * 2 + gap) / (counts[0] + counts[1]);
    const line = (height - top - pad) / rows;
    const error = Math.abs(Math.log((column - gap) / 92 / (line * 0.45)));
    if (column > gap * 2 && (!best || error < best.error)) best = { error, rows, column, line, counts };
  }
  const place = (file, number) => {
    const index = number - 1 + (file ? best.counts[0] * best.rows : 0);
    return [pad + Math.floor(index / best.rows) * best.column, top + (index % best.rows) * best.line];
  };
  return { ...best, place, char: (best.column - gap) / 92, pad };
}

function drawLine(film, file, number, color) {
  let [x, y] = film.place(file, number);
  ctx.fillStyle = color;
  const runs = files[file][number - 1];
  for (let i = 0; i < runs.length; i += 2) {
    x += parseInt(runs[i], 36) * film.char;
    const word = parseInt(runs[i + 1], 36) * film.char;
    ctx.fillRect(x, y + film.line * 0.2, word, film.line * 0.6);
    x += word;
  }
}

function draw(progress) {
  const { clientWidth: width, clientHeight: height } = canvas;
  const scale = devicePixelRatio || 1;
  canvas.width = width * scale;
  canvas.height = height * scale;
  ctx.scale(scale, scale);
  ctx.fillStyle = "#1d2a78";
  ctx.fillRect(0, 0, width, height);
  const film = layout(width, height);

  ctx.fillStyle = "#fff";
  ctx.font = "600 13px Archivo, sans-serif";
  if (width > 500) NAMES.forEach((name, file) => ctx.fillText(name, film.place(file, 1)[0] + (file ? 0 : 14), 22));
  files.forEach((lines, file) => lines.forEach((_, i) => drawLine(film, file, i + 1, "#8e9be0")));

  const span = film.char * 92;
  for (const [file, first, last] of HITS[answer]) {
    const [x, y] = film.place(file, first);
    const tall = Math.max(3, (last - first + 1) * film.line);
    // The beam from the lit lines to the reader
    ctx.fillStyle = `rgba(255, 255, 255, ${0.2 / HITS[answer].length + 0.04})`;
    ctx.beginPath();
    if (sideBySide.matches) {
      const end = x + span + (width - x - span) * progress;
      ctx.moveTo(x + span, y);
      ctx.lineTo(end, y * (1 - progress));
      ctx.lineTo(end, y + tall + (height - y - tall) * progress);
      ctx.lineTo(x + span, y + tall);
    } else {
      const end = y + tall + (height - y - tall) * progress;
      ctx.moveTo(x, y + tall);
      ctx.lineTo(x * (1 - progress), end);
      ctx.lineTo(x + span + (width - x - span) * progress, end);
      ctx.lineTo(x + span, y + tall);
    }
    ctx.fill();
    ctx.fillStyle = "#fff";
    ctx.fillRect(x - 2, y, span + 4, tall);
    for (let n = first; n <= last; n++) drawLine(film, file, n, "#1d2a78");
  }
  // One grease-pencil ring around everything that was found
  const spots = HITS[answer].flatMap(([file, first, last]) => [film.place(file, first), film.place(file, last)]);
  const left = Math.min(...spots.map(([x]) => x)), right = Math.max(...spots.map(([x]) => x)) + span;
  const low = Math.min(...spots.map(([, y]) => y)), high = Math.max(...spots.map(([, y]) => y)) + film.line;
  ctx.strokeStyle = "#ff5a45";
  ctx.lineWidth = 2.5;
  ctx.lineCap = "round";
  ctx.beginPath();
  ctx.ellipse((left + right) / 2, (low + high) / 2, (right - left) / 2 + 13, (high - low) / 2 + 12, -0.04, -2.2, -2.2 + 6.5 * progress);
  ctx.stroke();
}

function show(animate) {
  cancelAnimationFrame(frame);
  if (!animate || still.matches) return draw(1);
  const start = performance.now();
  const step = (now) => {
    const t = Math.min(1, Math.max(0, now - start) / 500);
    draw(1 - (1 - t) ** 3);
    if (t < 1) frame = requestAnimationFrame(step);
  };
  frame = requestAnimationFrame(step);
}

document.querySelector(".questions").addEventListener("click", (event) => {
  const button = event.target.closest("button");
  if (!button) return;
  answer = button.dataset.answer;
  for (const other of document.querySelectorAll(".questions button")) other.setAttribute("aria-pressed", other === button);
  for (const article of document.querySelectorAll(".reader article")) article.hidden = article.id !== answer;
  show(true);
});
new ResizeObserver(() => show(false)).observe(canvas);
document.fonts.ready.then(() => show(false));
