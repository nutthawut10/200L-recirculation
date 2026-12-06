(function () {
  document.querySelectorAll("form[data-draft]").forEach(function (form) {
    var key = "drum-draft:" + form.dataset.draft;
    restore(form, key);
    form.addEventListener("input", function () { write(form, key); });
    form.addEventListener("change", function () { write(form, key); });
  });

  function fields(form) {
    return form.querySelectorAll("input[name], textarea[name], select[name]");
  }

  function write(form, key) {
    var data = {};
    fields(form).forEach(function (input) {
      if (!input.name || input.type === "hidden" || input.type === "file" || input.name === "csrf") return;
      if ((input.type === "checkbox" || input.type === "radio") && !input.checked) return;
      data[input.name] = input.value;
    });
    try {
      sessionStorage.setItem(key, JSON.stringify(data));
    } catch (error) {}
  }

  function restore(form, key) {
    var raw = "";
    try {
      raw = sessionStorage.getItem(key) || "";
    } catch (error) {
      return;
    }
    if (!raw) return;
    var data;
    try {
      data = JSON.parse(raw);
    } catch (error) {
      return;
    }
    fields(form).forEach(function (input) {
      if (!Object.prototype.hasOwnProperty.call(data, input.name)) return;
      if (input.type === "hidden" || input.type === "file") return;
      if (String(input.value) === String(data[input.name])) return;
      input.value = data[input.name];
      input.dispatchEvent(new Event("input", { bubbles: true }));
    });
    var sent = form.querySelector("[name=sent_qty]");
    var shown = document.getElementById("sent-read");
    if (sent && shown && data.sent_qty !== undefined && data.sent_qty !== "") {
      var number = Number(data.sent_qty);
      if (!isNaN(number)) shown.textContent = number.toLocaleString("th-TH");
    }
  }
})();
