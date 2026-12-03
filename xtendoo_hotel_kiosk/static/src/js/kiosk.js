(function () {
    "use strict";
    var IDLE_MS = 120000;
    var idle;
    function resetIdle() {
        clearTimeout(idle);
        idle = setTimeout(function () { window.location.href = "/sorteo"; }, IDLE_MS);
    }
    ["touchstart", "click", "keydown", "input"].forEach(function (e) {
        document.addEventListener(e, resetIdle, true);
    });
    resetIdle();

    var form = document.querySelector(".hk-wizard");
    if (!form) { return; }
    var steps = form.querySelectorAll(".hk-step");
    var dots = form.querySelectorAll(".hk-steps i");
    var prev = form.querySelector(".hk-prev");
    var next = form.querySelector(".hk-next");
    var submit = form.querySelector(".hk-submit");
    var msg = form.querySelector(".hk-msg");
    var last = steps.length - 1;
    var current = 0;

    function show(n) {
        current = n;
        steps.forEach(function (s, k) { s.classList.toggle("on", k === n); });
        dots.forEach(function (d, k) { d.classList.toggle("on", k <= n); });
        prev.hidden = n === 0;
        next.hidden = n === last;
        submit.hidden = n !== last;
        msg.hidden = true;
        var first = steps[n].querySelector("input:not([type=checkbox]), select");
        if (first && n !== last) { first.focus(); }
    }

    function validate() {
        var ok = true;
        var text = "";
        steps[current].querySelectorAll("[required]").forEach(function (inp) {
            var bad;
            if (inp.type === "checkbox") {
                bad = !inp.checked;
                if (bad) { text = "Debes aceptar las bases y la política de privacidad para participar."; }
            } else if (inp.type === "email") {
                bad = !/^\S+@\S+\.\S+$/.test(inp.value.trim());
                if (bad) { text = "Escribe un correo electrónico válido."; }
            } else {
                bad = !inp.value.trim();
                if (bad && !text) { text = "Completa los campos marcados con *."; }
            }
            inp.classList.toggle("hk-invalid", bad);
            if (bad) { ok = false; }
        });
        msg.textContent = text;
        msg.hidden = ok;
        return ok;
    }

    next.addEventListener("click", function () { if (validate()) { show(current + 1); } });
    prev.addEventListener("click", function () { show(current - 1); });
    form.addEventListener("input", function (e) { e.target.classList.remove("hk-invalid"); });
    form.addEventListener("keydown", function (e) {
        if (e.key === "Enter" && e.target.type !== "checkbox") {
            e.preventDefault();
            if (current < last) { next.click(); }
        }
    });
    form.addEventListener("submit", function (e) { if (!validate()) { e.preventDefault(); } });
    show(parseInt(form.dataset.start || "0", 10));
})();
