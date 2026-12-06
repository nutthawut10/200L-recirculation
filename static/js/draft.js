(function () {
  var timers = new WeakMap();

  document.querySelectorAll("form[data-draft]").forEach(function (form) {
    var key = "drum-draft:" + form.dataset.draft;
    restore(form, key);
    form.addEventListener("input", function () {
      clearTimeout(timers.get(form));
      timers.set(form, setTimeout(function () { write(form, key); }, 120));
    });
    form.addEventListener("change", function () {
      clearTimeout(timers.get(form));
      write(form, key);
    });
    form.addEventListener("submit", function (event) {
      if (event.defaultPrevented) return;
      clearTimeout(timers.get(form));
      clear(key);
    });
  });

  function fields(form) {
    return form.querySelectorAll("input[name], textarea[name], select[name]");
  }

  function clear(key) {
    try { sessionStorage.removeItem(key); } catch (_e) {}
  }

  function write(form, key) {
    var data = {};
    var checks = {};
    fields(form).forEach(function (input) {
      if (!input.name || input.type === "hidden" || input.type === "file" || input.name === "csrf") return;
      if (input.type === "checkbox") {
        if (!checks[input.name]) checks[input.name] = [];
        if (input.checked) checks[input.name].push(input.value);
        return;
      }
      if (input.type === "radio") {
        if (input.checked) data[input.name] = input.value;
        return;
      }
      data[input.name] = input.value;
    });
    Object.keys(checks).forEach(function (name) {
      data[name] = { __check: checks[name] };
    });
    try {
      sessionStorage.setItem(key, JSON.stringify(data));
    } catch (_e) {}
  }

  function restore(form, key) {
    var raw = "";
    try {
      raw = sessionStorage.getItem(key) || "";
    } catch (_e) {
      return;
    }
    if (!raw) return;
    var data;
    try {
      data = JSON.parse(raw);
    } catch (_e) {
      clear(key);
      return;
    }
    if (!data || typeof data !== "object") return;
    fields(form).forEach(function (input) {
      if (!Object.prototype.hasOwnProperty.call(data, input.name)) return;
      if (input.type === "hidden" || input.type === "file" || input.name === "csrf") return;
      var saved = data[input.name];
      if (input.type === "checkbox") {
        var list = saved && Array.isArray(saved.__check) ? saved.__check : [];
        var checked = list.indexOf(input.value) !== -1;
        if (input.checked !== checked) {
          input.checked = checked;
          input.dispatchEvent(new Event("change", { bubbles: true }));
        }
        return;
      }
      if (input.type === "radio") {
        var match = String(input.value) === String(saved);
        if (input.checked !== match) {
          input.checked = match;
          if (match) input.dispatchEvent(new Event("change", { bubbles: true }));
        }
        return;
      }
      if (saved === null || saved === undefined || typeof saved === "object") return;
      if (String(input.value) === String(saved)) return;
      input.value = String(saved);
      input.dispatchEvent(new Event("input", { bubbles: true }));
    });
    var sent = form.querySelector("[name=sent_qty]");
    var shown = document.getElementById("sent-read");
    if (sent && shown && data.sent_qty !== undefined && data.sent_qty !== "") {
      var number = Number(data.sent_qty);
      if (Number.isFinite(number)) shown.textContent = number.toLocaleString("th-TH");
    }
  }
})();
