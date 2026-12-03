// The mood quiz (core/templates/core/mood.html): the card follows the finger, and a swipe or an arrow key presses one
// of the four buttons under it (right yes, up unsure, left not now, down done). The buttons do the real work, so
// without this script the quiz still works with them. Listeners sit on the document, so a card that htmx swaps in
// works too.
(function () {
  // How far (in pixels) the card must move before letting go counts as a swipe.
  var SWIPE = 80;
  var start = null;

  function card() {
    return document.querySelector('[data-mood-card]');
  }

  function press(way) {
    var button = document.querySelector('.mood-answers [data-swipe="' + way + '"]');
    if (button && !button.disabled) button.click();
  }

  function way(dx, dy) {
    if (Math.max(Math.abs(dx), Math.abs(dy)) < SWIPE) return null;
    if (Math.abs(dx) >= Math.abs(dy)) return dx > 0 ? 'right' : 'left';
    return dy > 0 ? 'down' : 'up';
  }

  document.addEventListener('pointerdown', function (event) {
    var moving = event.target.closest('[data-mood-card]');
    // The + in the poster's corner is a button of its own: pressing it is not a swipe.
    if (!moving || event.target.closest('button')) return;
    start = { x: event.clientX, y: event.clientY, id: event.pointerId };
    moving.setPointerCapture(event.pointerId);
    moving.classList.add('moving');
  });

  document.addEventListener('pointermove', function (event) {
    var moving = card();
    if (!start || !moving || event.pointerId !== start.id) return;
    var dx = event.clientX - start.x;
    var dy = event.clientY - start.y;
    moving.style.transform = 'translate(' + dx + 'px, ' + dy + 'px) rotate(' + dx / 20 + 'deg)';
  });

  function letGo(event) {
    var moving = card();
    if (!start || event.pointerId !== start.id) return;
    var chosen = way(event.clientX - start.x, event.clientY - start.y);
    start = null;
    if (!moving) return;
    moving.classList.remove('moving');
    if (event.type === 'pointerup' && chosen) {
      press(chosen);
    } else {
      // Not far enough: the card goes back to its place.
      moving.style.transform = '';
    }
  }

  document.addEventListener('pointerup', letGo);
  document.addEventListener('pointercancel', letGo);

  var KEYS = { ArrowRight: 'right', ArrowLeft: 'left', ArrowUp: 'up', ArrowDown: 'down' };

  document.addEventListener('keydown', function (event) {
    if (!card() || !KEYS[event.key] || event.repeat || event.altKey || event.ctrlKey || event.metaKey) return;
    if (event.target.closest('input, textarea, select')) return;
    // The arrows would otherwise scroll the page.
    event.preventDefault();
    press(KEYS[event.key]);
  });
})();
