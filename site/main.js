/* Larkin site — typewriter, scroll reveals, counters, diagnostic tabs. */
(function () {
  "use strict";
  const reduce = window.matchMedia("(prefers-reduced-motion: reduce)").matches;

  // Typewriter tagline.
  const tw = document.getElementById("typewriter");
  const lines = [
    "一门语言，两个编译器，一个基准。",
    "Python 写基准，C++ 出机器码。",
    "从源码到裸机内核，不经过链接器。",
    "语言能做什么，操作系统就能做什么。"
  ];
  if (tw) {
    if (reduce) tw.textContent = lines[0];
    else {
      let li = 0, ci = 0, deleting = false;
      function tick() {
        const line = lines[li];
        tw.textContent = line.slice(0, ci);
        if (!deleting && ci < line.length) { ci++; setTimeout(tick, 75); }
        else if (!deleting) { deleting = true; setTimeout(tick, 1800); }
        else if (ci > 0) { ci--; setTimeout(tick, 32); }
        else { deleting = false; li = (li + 1) % lines.length; setTimeout(tick, 300); }
      }
      tick();
    }
  }

  // Scroll reveals.
  const reveals = Array.from(document.querySelectorAll(".reveal"));
  if (reduce || !("IntersectionObserver" in window)) {
    reveals.forEach(el => el.classList.add("shown"));
  } else {
    const io = new IntersectionObserver((entries) => {
      entries.forEach(e => {
        if (e.isIntersecting) { e.target.classList.add("shown"); io.unobserve(e.target); }
      });
    }, { threshold: 0.12 });
    reveals.forEach(el => io.observe(el));
  }

  // Animated counters (re-run when scrolled into view).
  const counters = Array.from(document.querySelectorAll(".counter"));
  function bump(el) {
    const to = Number(el.dataset.to || 0);
    const from = Number(el.textContent) || 0;
    if (reduce || from === to) { el.textContent = String(to); return; }
    const start = performance.now(), dur = 900;
    function frame(t) {
      const k = Math.min(1, (t - start) / dur);
      const e = 1 - Math.pow(1 - k, 3);
      el.textContent = String(Math.round(from + (to - from) * e));
      if (k < 1) requestAnimationFrame(frame);
    }
    requestAnimationFrame(frame);
  }
  if ("IntersectionObserver" in window && !reduce) {
    const co = new IntersectionObserver(es => es.forEach(e => {
      if (e.isIntersecting) { bump(e.target); co.unobserve(e.target); }
    }), { threshold: 0.6 });
    counters.forEach(c => co.observe(c));
  } else counters.forEach(bump);

  // Diagnostic tabs — the same five shapes the compiler emits.
  const samples = {
    err:
      '<span class="e">error</span><span class="e">[E0001]</span>: Unexpected character `§`\n' +
      '  <span class="c">--&gt;</span> demo.lk:2:1\n' +
      '  <span class="c">|</span>\n' +
      '2 | <span class="hl">§</span>\n' +
      '  | <span class="e">^</span>\n' +
      '  <span class="c">= explanation:</span>\n' +
      '    The lexer found a character that cannot begin any Larkin token.\n' +
      '  <span class="c">= help:</span>\n' +
      '    Remove the stray character, or put it inside a string literal.\n' +
      '  <span class="c">= note:</span> <span class="n">defined here (demo.lk:1:1)</span>\n' +
      '<span class="e">aborting due to 1 error(s)</span>',
    warn:
      '<span class="w">warning</span><span class="w">[W0001]</span>: Unused variable `unused`\n' +
      '  <span class="c">--&gt;</span> main.lk:3:5\n' +
      '3 |     <span class="hl">let unused = 1</span>\n' +
      '  |     <span class="w">^^^^^^^^^^^^^^</span>\n' +
      '  <span class="c">= explanation:</span>\n' +
      '    The binding is never read after it is created.\n' +
      '  <span class="c">= note:</span> <span class="n">prefix with an underscore to silence</span>\n' +
      '<span class="w">1 warning(s)</span>',
    panic:
      '<span class="e">error</span><span class="e">[R0006]</span>: Panic: unreachable: no module\n' +
      '  <span class="c">= explanation:</span>\n' +
      '    The program called `panic` with a message, deliberately aborting.\n' +
      '  <span class="c">= help:</span>\n' +
      '    Handle the error instead of panicking.\n' +
      '  <span class="c">stack trace:</span>\n' +
      '  <span class="n">0  main::main at main.lk:2:5</span>\n' +
      '<span class="n">exit status 1</span>',
    zh:
      '<span class="e">error</span><span class="e">[E0001]</span>: 无法识别的字符 `§`\n' +
      '  <span class="c">--&gt;</span> demo.lk:2:1\n' +
      '2 | <span class="hl">§</span>\n' +
      '  | <span class="e">^</span>\n' +
      '  <span class="c">= explanation:</span>\n' +
      '    词法分析器遇到了一个不能作为任何 Larkin 标记开头的字符。\n' +
      '  <span class="c">= help:</span>\n' +
      '    删除多余字符，或把它放进字符串字面量。\n' +
      '<span class="e">因 1 个错误而中止</span>'
  };
  const code = document.getElementById("diag-code");
  const tabs = Array.from(document.querySelectorAll(".tab"));
  tabs.forEach(t => t.addEventListener("click", () => {
    tabs.forEach(x => x.classList.remove("active"));
    t.classList.add("active");
    if (!code) return;
    code.innerHTML = samples[t.dataset.tab] || samples.err;
    code.style.animation = "none";
    void code.offsetWidth;
    code.style.animation = "";
  }));
  if (code) code.innerHTML = samples.err;
})();
