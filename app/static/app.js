// Small helpers. Every page also works without this file.
(function () {
  // Close an open header menu when the person clicks elsewhere or presses Escape.
  var drops = document.querySelectorAll('details.drop');
  document.addEventListener('click', function (e) { drops.forEach(function (d) { if (!d.contains(e.target)) d.open = false; }); });
  document.addEventListener('keydown', function (e) {
    if (e.key === 'Escape') drops.forEach(function (d) { if (d.open) { d.open = false; d.querySelector('summary').focus(); } });
  });

  // Count a study minute while a learning page is open and visible.
  if (document.querySelector('[data-study]')) {
    setInterval(function () {
      if (document.visibilityState === 'visible') fetch('/study/minute', { method: 'POST' }).catch(function () {});
    }, 60000);
  }

  // Price simulator: earnings = (price - cost) x sales.
  var sim = document.getElementById('sim');
  if (sim) {
    var rupees = function (n) {
      return (n < 0 ? '-' : '') + '₹' + Math.abs(n).toLocaleString('en-IN', { maximumFractionDigits: 2 });
    };
    var show = function () {
      var v = {};
      ['price', 'cost', 'sales'].forEach(function (k) {
        v[k] = Number(document.getElementById('sim-' + k).value);
        document.getElementById('sim-' + k + '-out').textContent = k === 'sales' ? v[k] : rupees(v[k]);
      });
      document.getElementById('sim-total').textContent = rupees((v.price - v.cost) * v.sales);
      document.getElementById('sim-loss').hidden = v.price >= v.cost;
    };
    sim.hidden = false;
    sim.addEventListener('input', show);
    show();
  }
  // Print buttons (certificate, portfolio).
  document.querySelectorAll('[data-print]').forEach(function (b) {
    b.addEventListener('click', function () { window.print(); });
  });

  // Read the lesson aloud with the browser's own speech, where it has one.
  var speak = document.getElementById('speak');
  if (speak && 'speechSynthesis' in window) {
    var on = false;
    var stop = function () { window.speechSynthesis.cancel(); on = false; speak.textContent = speak.dataset.start; };
    speak.hidden = false;
    speak.addEventListener('click', function () {
      if (on) { stop(); return; }
      var u = new SpeechSynthesisUtterance(document.getElementById('lecture').innerText);
      u.lang = speak.dataset.lang; u.rate = 0.95; u.onend = stop;
      window.speechSynthesis.speak(u); on = true; speak.textContent = speak.dataset.stop;
    });
    window.addEventListener('pagehide', stop);
  }
})();
