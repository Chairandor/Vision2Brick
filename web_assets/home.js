// Each square in the lettering is one stud. Group neighboring squares into
// plates so each arriving piece has its own seams, highlights and motion.
const glyphs = {
  V: ['##....##','##....##','##....##','##....##','##....##','.##..##.','.##..##.','..####..','...##...'],
  i: ['##','##','..','##','##','##','##','##','##'],
  s: ['.#####','##....','#####.','.#####','....##','#####.'],
  o: ['.####.','######','##..##','##..##','######','.####.'],
  n: ['#####.','######','##..##','##..##','##..##','##..##'],
  2: ['.#####.','#######','##...##','....###','...###.','..###..','.###...','#######','#######'],
  B: ['######.','#######','##...##','##...##','######.','##...##','##...##','#######','######.'],
  r: ['##.##','#####','###..','##...','##...','##...'],
  c: ['.####','#####','##...','##...','#####','.####'],
  k: ['##....','##....','##....','##..##','##.##.','####..','####..','##.##.','##..##'],
};

const canvas = document.querySelector('#logo');
const ctx = canvas.getContext('2d');
const title = document.querySelector('h1');
const main = document.querySelector('main');
const skip = document.querySelector('#skip');
const colors = getComputedStyle(document.documentElement);
const pieces = [];
let columns = 0;
const word = title.textContent.trim();
let dot;
for (const [index, letter] of [...word].entries()) {
  const rows = glyphs[letter].map(row => row.split(''));
  const color = letter === '2' ? 'yellow' : index < word.indexOf('2') ? 'green' : 'red';
  for (let y = 0; y < rows.length; y++) {
    for (let x = 0; x < rows[y].length; x++) {
      if (rows[y][x] !== '#') continue;
      let w = 1;
      while (w < 4 && rows[y][x + w] === '#') w++;
      const h = rows[y + 1]?.slice(x, x + w).every(cell => cell === '#') ? 2 : 1;
      for (let j = 0; j < h; j++) rows[y + j].fill('.', x, x + w);
      const top = y + 9 - rows.length;
      const piece = {x: columns + x, y: top, w, h, color};
      if (letter === 'i' && top === 0) dot = piece;
      pieces.push(piece);
    }
  }
  columns += rows[0].length + 1;
}
columns--;
for (const p of pieces) {
  const start = p.x / columns;
  p.delay = p === dot ? 1250 : 760 * start + (9 - p.y) * 23 + Math.random() * 120;
  p.angle = p === dot ? -Math.PI / 2 : (Math.random() - .5) * 2.1 + (p.y < 5 ? -1 : 1) * Math.PI / 2;
  p.spin = p === dot ? 0 : (Math.random() - .5) * 5;
}
pieces.sort((a, b) => b.y - a.y || b.x - a.x);

// Draw the plastic once per size and color. Reuse the sprites throughout the animation.
const sprites = new Map();
function brick(w, h, color) {
  const key = [w, h, color].join('-');
  if (sprites.has(key)) return sprites.get(key);
  const tile = document.createElement('canvas');
  tile.width = (w + 1) * 56;
  tile.height = (h + 1) * 56;
  const pen = tile.getContext('2d');
  pen.scale(56, 56);
  pen.translate(.25, .25);
  const plastic = colors.getPropertyValue('--' + color).trim();

  function rect(x, y, fill) {
    pen.fillStyle = fill;
    pen.beginPath();
    pen.roundRect(x, y, w - .025, h - .025, .095);
    pen.fill();
  }
  for (let z = 8; z >= 0; z--) {
    rect(z * .018, z * .04, plastic);
    if (z) rect(z * .018, z * .04, 'rgba(24,19,8,.32)');
  }
  const bevel = pen.createLinearGradient(0, 0, 0, h);
  bevel.addColorStop(0, '#ffffffaa');
  bevel.addColorStop(.05, '#ffffff24');
  bevel.addColorStop(.89, '#ffffff00');
  bevel.addColorStop(1, '#23140033');
  rect(0, 0, bevel);

  function circle(x, y, fill) {
    pen.beginPath();
    pen.arc(x, y, .305, 0, 2 * Math.PI);
    pen.fillStyle = fill;
    pen.fill();
  }
  const shine = pen.createLinearGradient(0, -.32, .08, .31);
  shine.addColorStop(0, '#ffffffcc');
  shine.addColorStop(.17, '#ffffff28');
  shine.addColorStop(.84, '#ffffff05');
  shine.addColorStop(1, '#28150026');
  for (let x = .47; x < w; x++) {
    for (let y = .42; y < h; y++) {
      pen.save();
      pen.translate(x, y);
      pen.shadowColor = '#23160080';
      pen.shadowBlur = 5;
      pen.shadowOffsetY = 5;
      circle(.045, .115, plastic);
      pen.shadowColor = 'transparent';
      circle(.045, .115, '#20110050');
      circle(0, 0, plastic);
      circle(0, 0, shine);
      pen.restore();
    }
  }
  sprites.set(key, tile);
  return tile;
}

function place(w, h, color, x, y, scale, turn) {
  ctx.save();
  ctx.translate(x, y);
  ctx.rotate(turn);
  ctx.scale(scale, scale);
  ctx.drawImage(brick(w, h, color), -w / 2 - .25, -h / 2 - .25, w + 1, h + 1);
  ctx.restore();
}

const clamp = t => Math.min(1, Math.max(0, t));
const smooth = t => t * t * (3 - 2 * t);
let width, height, targetY, unit;
function draw(ms) {
  ctx.clearRect(0, 0, width, height);
  // The final dot snaps into place before the word moves up to reveal the menu.
  const settle = smooth(clamp((ms - 2100) / 530));
  const impact = Math.sin(Math.PI * clamp((ms - 1650) / 200));
  const scale = unit * (1 + .13 * (1 - settle) + .018 * impact);
  const center = height / 2 + (targetY - height / 2) * settle;
  if (settle > 0) {
    const size = Math.min(width * .029, height * .048, 48);
    const edge = Math.min(width * .09, 128);
    ctx.save();
    ctx.globalAlpha = settle;
    ctx.shadowColor = '#4c35193b';
    ctx.shadowBlur = 20;
    ctx.shadowOffsetY = 13;
    place(4, 2, 'yellow', edge, .1 * height, size, -.39);
    place(2, 2, 'green', width - edge, .12 * height, size, .37);
    place(2, 2, 'blue', edge, .88 * height, size, -.28);
    place(3, 2, 'red', width - edge, .91 * height, size, .39);
    ctx.restore();
  }
  for (const p of pieces) {
    const t = clamp((ms - p.delay) / 510);
    if (!t) continue;
    const flight = (1 - t) ** 3;
    const distance = flight * Math.hypot(width, height) * .72;
    const bounce = t > .78 ? Math.sin((t - .78) * Math.PI / .22) : 0;
    const x = (width - columns * scale) / 2 + (p.x + p.w / 2) * scale;
    const y = center + (p.y + p.h / 2 - 4.5) * scale;
    place(p.w, p.h, p.color, x + distance * Math.cos(p.angle),
          y + distance * Math.sin(p.angle) - bounce * scale * .18,
          scale * (1 + flight * .55), p.spin * flight);
  }
}

let start = null;
let frame;
function resize() {
  const bounds = main.getBoundingClientRect();
  const heading = title.getBoundingClientRect();
  width = bounds.width;
  height = bounds.height;
  targetY = heading.top - bounds.top + heading.height / 2;
  unit = heading.width / columns;
  const ratio = Math.min(devicePixelRatio, 2);
  canvas.width = Math.round(width * ratio);
  canvas.height = Math.round(height * ratio);
  ctx.setTransform(ratio, 0, 0, ratio, 0, 0);
  if (start === null) draw(Infinity);
}

function finish(animate) {
  cancelAnimationFrame(frame);
  start = null;
  main.classList.remove('assembling');
  main.classList.toggle('arriving', animate);
  skip.hidden = true;
  draw(Infinity);
}

function tick(now) {
  const ms = now - start;
  if (ms >= 2630) return finish(true);
  draw(ms);
  frame = requestAnimationFrame(tick);
}

function play() {
  start = performance.now();
  main.classList.remove('arriving');
  main.classList.add('assembling');
  skip.hidden = false;
  frame = requestAnimationFrame(tick);
}

// Inside the workbench, show the completed wordmark without replaying the intro.
function drawWorkbench() {
  const scale = canvas.width / (columns + .5);
  for (const p of pieces) {
    place(p.w, p.h, p.color, (p.x + p.w / 2 + .1) * scale,
          (p.y + p.h / 2 + .4) * scale, scale, 0);
  }
  const stack = document.createElement('canvas');
  stack.width = 444;
  stack.height = 324;
  const pen = stack.getContext('2d');
  pen.shadowColor = '#47391940';
  pen.shadowBlur = 20;
  pen.shadowOffsetY = 14;
  for (const [x, y, w, color, tilt] of [
    [246, 219, 4, 'green', .14], [123, 156, 2, 'yellow', -.25], [267, 89, 3, 'red', .14],
  ]) {
    pen.save();
    pen.translate(x, y);
    pen.rotate(tilt);
    pen.drawImage(brick(w, 2, color), -(w / 2 + .25) * 62, -78, (w + 1) * 62, 186);
    pen.restore();
  }
  document.documentElement.style.setProperty('--stack', 'url(' + stack.toDataURL() + ')');
  for (const color of ['green', 'blue', 'yellow', 'red', 'teal']) {
    const icon = brick(2, 1, color);
    document.documentElement.style.setProperty('--brick-' + color, 'url(' + icon.toDataURL() + ')');
  }
}

if (ctx && ctx.roundRect && !skip) {
  drawWorkbench();
} else if (!skip) {
  canvas.replaceWith(word);
} else if (ctx && ctx.roundRect) {
  title.style.color = 'transparent';
  title.style.fontSize = '0';
  document.querySelectorAll('.choice').forEach((link, i) => link.style.animationDelay = i * 55 + 'ms');
  skip.addEventListener('click', () => finish(false));
  window.addEventListener('keydown', event => {
    if (start !== null && event.key === 'Escape') finish(false);
  });
  if (!matchMedia('(prefers-reduced-motion: reduce)').matches) play();
  resize();
  new ResizeObserver(resize).observe(main);
}
