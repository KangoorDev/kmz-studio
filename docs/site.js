'use strict';
const one = selector => document.querySelector(selector);
const screens = [...document.querySelectorAll('.screen')];
const buttons = [...document.querySelectorAll('[data-show]')];
function showScreen(current) {
  buttons.forEach((button, index) => {
    const active = current === index;
    button.setAttribute('aria-expanded', String(active));
    document.getElementById(button.getAttribute('aria-controls')).hidden = !active;
    screens[index].hidden = !active;
  });
}
buttons.forEach((button, index) => button.addEventListener('click', () => showScreen(index)));
showScreen(0);
document.querySelectorAll('.fallback').forEach(link => link.hidden = true);

const zoom = one('dialog');
if (zoom.showModal) {
  screens.forEach(link => link.addEventListener('click', event => {
    if (event.ctrlKey || event.metaKey || event.shiftKey) return;
    event.preventDefault();
    const image = zoom.querySelector('img');
    image.src = link.href;
    image.alt = link.querySelector('img').alt;
    zoom.showModal();
  }));
  zoom.addEventListener('click', () => zoom.close());
}

// Follow the ordered points from Examples/Example.gpx, including the return leg.
const route = one('#route');
const marker = one('#dot');
const play = one('.play');
const slider = one('.controls input');
const total = Number(slider.max);
const lengthPx = route.getTotalLength();
const format = new Intl.NumberFormat(document.documentElement.lang, {
  minimumFractionDigits: 2, maximumFractionDigits: 2
});
let animation = null;
let start;
function draw(meters) {
  const offset = lengthPx * meters / total;
  const point = route.getPointAtLength(offset);
  marker.setAttribute('transform', 'translate(' + point.x + ' ' + point.y + ')');
  route.setAttribute('stroke-dasharray', offset + ' 9999');
  slider.value = Math.round(meters);
  one('output').value = format.format(meters / 1000) + ' / ' + format.format(total / 1000) + ' km';
}
function playing(on) {
  play.setAttribute('aria-label', on ? play.dataset.pause : play.dataset.play);
  play.querySelector('path').setAttribute('d', on ? 'M5 3h5v18H5zM14 3h5v18h-5z' : 'M5 2l16 10L5 22Z');
}
function pause() {
  cancelAnimationFrame(animation);
  animation = null;
  playing(false);
}
function tick(time) {
  const meters = Math.min(total, Math.max(0, time - start) * total / 16000);
  draw(meters);
  if (meters >= total) pause();
  else animation = requestAnimationFrame(tick);
}
play.addEventListener('click', () => {
  if (animation !== null) return pause();
  if (Number(slider.value) >= total) draw(0);
  start = performance.now() - 16000 * Number(slider.value) / total;
  playing(true);
  animation = requestAnimationFrame(tick);
});
slider.addEventListener('input', () => {
  pause();
  draw(Number(slider.value));
});
document.addEventListener('visibilitychange', () => { if (document.hidden) pause(); });
one('.controls').hidden = false;
draw(0);
