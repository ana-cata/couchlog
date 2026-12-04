// The mood quiz (core/templates/core/mood.html): the card follows the finger, and a swipe or an arrow key presses one
// of the four buttons under it (right yes, up unsure, left not now, down done). The buttons do the real work, so
// without this script the quiz still works with them. Listeners sit on the document, so a card that htmx swaps in
// works too.
//
// To make it flow: a quick flick counts as a swipe even when short, the button it will press lights up while the card
// is dragged, the answered card flies off the screen before the next one comes, and the page scrolls so the quiz sits
// in the middle of the screen (below the bar at the top) whenever a card shows.
(function () {
  // How far (in pixels) the card must move before letting go counts as a swipe.
  var SWIPE = 80;
  // A flick: shorter than SWIPE but fast (pixels per millisecond over the last moments of the drag).
  var FLICK_DISTANCE = 30;
  var FLICK_SPEED = 0.5;
  // How long the answered card takes to fly away (the same time as in couchlog.css).
  var FLY_MS = 200;
  var start = null;
  var last = null;

  function card() {
    return document.querySelector('[data-mood-card]');
  }

  function stillMotion() {
    return window.matchMedia('(prefers-reduced-motion: reduce)').matches;
  }

  function button(way) {
    return document.querySelector('.mood-answers [data-swipe="' + way + '"]');
  }

  function press(way) {
    var chosen = button(way);
    if (!chosen || chosen.disabled) return false;
    chosen.click();
    return true;
  }

  function way(dx, dy) {
    if (Math.abs(dx) >= Math.abs(dy)) return dx > 0 ? 'right' : 'left';
    return dy > 0 ? 'down' : 'up';
  }

  // The button the card would press if let go now lights up, like under the mouse.
  function lean(chosen) {
    document.querySelectorAll('.mood-answers [data-swipe]').forEach(function (each) {
      each.classList.toggle('leaning', each.getAttribute('data-swipe') === chosen);
    });
  }

  // The card flies off the screen the way it was swiped, then its button is pressed. If the button cannot be pressed
  // (an answer is already on its way), the card comes back.
  function flyAway(moving, chosen, dx, dy) {
    lean(null);
    if (moving.classList.contains('flying')) return;
    if (stillMotion()) {
      press(chosen);
      return;
    }
    var x = { right: window.innerWidth, left: -window.innerWidth }[chosen] || dx;
    var y = { down: window.innerHeight, up: -window.innerHeight }[chosen] || dy;
    moving.classList.add('flying');
    moving.style.transform = 'translate(' + x + 'px, ' + y + 'px) rotate(' + x / 20 + 'deg)';
    setTimeout(function () {
      if (!press(chosen)) {
        moving.classList.remove('flying');
        moving.style.transform = '';
      }
    }, FLY_MS);
  }

  document.addEventListener('pointerdown', function (event) {
    var moving = event.target.closest('[data-mood-card]');
    // The + in the poster's corner is a button of its own: pressing it is not a swipe.
    if (!moving || event.target.closest('button') || moving.classList.contains('flying')) return;
    start = { x: event.clientX, y: event.clientY, id: event.pointerId };
    last = [{ x: event.clientX, y: event.clientY, t: event.timeStamp }];
    moving.setPointerCapture(event.pointerId);
    moving.classList.add('moving');
  });

  document.addEventListener('pointermove', function (event) {
    var moving = card();
    if (!start || !moving || event.pointerId !== start.id) return;
    var dx = event.clientX - start.x;
    var dy = event.clientY - start.y;
    moving.style.transform = 'translate(' + dx + 'px, ' + dy + 'px) rotate(' + dx / 20 + 'deg)';
    // Only the last tenth of a second counts for the speed of a flick.
    last.push({ x: event.clientX, y: event.clientY, t: event.timeStamp });
    while (last.length > 2 && event.timeStamp - last[0].t > 100) last.shift();
    lean(Math.max(Math.abs(dx), Math.abs(dy)) >= SWIPE ? way(dx, dy) : null);
  });

  function letGo(event) {
    var moving = card();
    if (!start || event.pointerId !== start.id) return;
    var dx = event.clientX - start.x;
    var dy = event.clientY - start.y;
    var distance = Math.max(Math.abs(dx), Math.abs(dy));
    var first = last[0];
    var speed = Math.hypot(event.clientX - first.x, event.clientY - first.y) / Math.max(event.timeStamp - first.t, 1);
    start = null;
    last = null;
    if (!moving) return;
    moving.classList.remove('moving');
    var swiped = distance >= SWIPE || (distance >= FLICK_DISTANCE && speed >= FLICK_SPEED);
    if (event.type === 'pointerup' && swiped) {
      flyAway(moving, way(dx, dy), dx, dy);
    } else {
      // Not far or fast enough: the card springs back to its place.
      lean(null);
      moving.style.transform = '';
    }
  }

  document.addEventListener('pointerup', letGo);
  document.addEventListener('pointercancel', letGo);

  var KEYS = { ArrowRight: 'right', ArrowLeft: 'left', ArrowUp: 'up', ArrowDown: 'down' };

  document.addEventListener('keydown', function (event) {
    var moving = card();
    if (!moving || !KEYS[event.key] || event.repeat || event.altKey || event.ctrlKey || event.metaKey) return;
    if (event.target.closest('input, textarea, select')) return;
    // The arrows would otherwise scroll the page.
    event.preventDefault();
    flyAway(moving, KEYS[event.key], 0, 0);
  });

  // The quiz in the middle of the space below the bar at the top, so the whole card and its buttons show without
  // scrolling (the demo's line, the title and the bar would otherwise push the buttons off a phone's screen). When
  // the page is too short to scroll that far, the browser stops at its end, which still shows the whole quiz.
  function centre() {
    var quiz = document.getElementById('mood');
    if (!quiz || !card()) return;
    var bar = document.querySelector('.site-header');
    var top = bar ? bar.getBoundingClientRect().height : 0;
    var room = window.innerHeight - top;
    var box = quiz.getBoundingClientRect();
    var gap = Math.max((room - box.height) / 2, 0);
    window.scrollTo({ top: window.scrollY + box.top - top - gap, behavior: stillMotion() ? 'auto' : 'smooth' });
  }

  document.body.addEventListener('htmx:afterSettle', function (event) {
    if (event.target.id === 'mood') centre();
  });
  // A card already on the page when it loads (the quiz without htmx).
  centre();
})();
