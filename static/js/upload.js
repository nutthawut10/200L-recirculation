(function () {
  var form = document.getElementById("upload-form");
  if (!form || !window.FormData || !window.XMLHttpRequest) return;

  var box = document.getElementById("upload-progress");
  var nameNode = document.getElementById("upload-name");
  var pctNode = document.getElementById("upload-pct");
  var bar = document.getElementById("upload-bar");
  var track = document.getElementById("upload-track");
  var label = document.getElementById("upload-label");
  var submit = document.getElementById("upload-submit");
  var fileInput = form.querySelector('input[type="file"]');
  var percent = 0;
  var clock = 0;
  var started = 0;

  form.addEventListener("submit", function (event) {
    if (!fileInput || !fileInput.files || !fileInput.files[0]) return;
    event.preventDefault();
    var file = fileInput.files[0];
    var body = new FormData(form);
    body.append("progress", "1");
    var xhr = new XMLHttpRequest();
    var cursor = 0;
    percent = 0;
    begin(file.name);
    xhr.open("POST", form.action);
    xhr.setRequestHeader("Accept", "application/x-ndjson");
    xhr.upload.onprogress = function (progress) {
      if (!progress.lengthComputable || !progress.total) {
        setLabel("กำลังส่งไฟล์");
        return;
      }
      var ratio = progress.loaded / progress.total;
      setPercent(ratio * 30);
      setLabel("กำลังส่งไฟล์ " + size(progress.loaded) + " จาก " + size(progress.total));
      mark("send");
    };
    xhr.onprogress = function () {
      consume(xhr.responseText);
    };
    xhr.onload = function () {
      consume(xhr.responseText, true);
      if (box.classList.contains("is-error") || box.dataset.done === "1") return;
      if (xhr.status === 413) {
        fail("ไฟล์ใหญ่เกิน 40 MB");
        return;
      }
      if (xhr.status >= 200 && xhr.status < 300) {
        fail("เซิร์ฟเวอร์ตอบกลับไม่ครบ");
      } else {
        fail("นำเข้าไม่สำเร็จ");
      }
    };
    xhr.onerror = function () {
      fail("ส่งไฟล์ไม่สำเร็จ");
    };
    xhr.send(body);

    function consume(text, flush) {
      var chunk = text.slice(cursor);
      var end = flush ? chunk.length : chunk.lastIndexOf("\n");
      if (end < 0) return;
      var lines = chunk.slice(0, end).split("\n");
      cursor += end + (flush ? 0 : 1);
      lines.forEach(function (line) {
        if (!line.trim()) return;
        var event;
        try {
          event = JSON.parse(line);
        } catch (error) {
          return;
        }
        apply(event);
      });
    }
  });

  function begin(filename) {
    box.hidden = false;
    box.classList.remove("is-error");
    box.dataset.done = "";
    nameNode.textContent = filename;
    setPercent(0);
    setLabel("กำลังส่งไฟล์");
    mark("send");
    submit.disabled = true;
    fileInput.disabled = true;
    started = performance.now();
    clearInterval(clock);
    clock = setInterval(function () {
      if (box.classList.contains("is-error") || box.dataset.done === "1") return;
      var seconds = Math.max(1, Math.round((performance.now() - started) / 1000));
      track.setAttribute("aria-valuetext", label.textContent + " · " + seconds + " วินาที");
    }, 500);
  }

  function apply(event) {
    if (!event || !event.step) return;
    if (event.step === "error") {
      fail(event.message || "อ่านไฟล์ไม่ได้");
      return;
    }
    if (event.step === "done") {
      setPercent(100);
      setLabel("บันทึกแล้ว " + Number(event.rows || 0).toLocaleString("th-TH") + " แถว · ถัง " + Number(event.drums || 0).toLocaleString("th-TH") + " เที่ยว");
      mark("done");
      box.dataset.done = "1";
      clearInterval(clock);
      if (event.redirect) {
        window.setTimeout(function () { window.location.href = event.redirect; }, 450);
      }
      return;
    }
    var next = serverPercent(event);
    if (next != null) setPercent(next);
    setLabel(detail(event));
    mark(event.step);
  }

  function serverPercent(event) {
    if (event.step === "read") {
      var sheets = Number(event.sheets) || 0;
      if (!sheets) return 32;
      var rowFrac = event.total ? Number(event.done) / Number(event.total) : 0;
      var frac = ((Number(event.sheet) || 1) - 1 + rowFrac) / sheets;
      return 32 + 23 * Math.max(0, Math.min(1, frac));
    }
    var span = { rows: [55, 78], tickets: [78, 94], store: [94, 97], commit: [97, 99] }[event.step];
    if (!span) return null;
    var frac = event.total ? Number(event.done) / Number(event.total) : 0;
    return span[0] + (span[1] - span[0]) * Math.max(0, Math.min(1, frac));
  }

  function detail(event) {
    var text = event.label || "กำลังนำเข้า";
    if (event.total) {
      text += " " + Number(event.done || 0).toLocaleString("th-TH") + " จาก " + Number(event.total).toLocaleString("th-TH");
    }
    if (event.sheets > 1 && event.step === "read") {
      text += " · ชีต " + event.sheet + "/" + event.sheets;
    }
    return text;
  }

  function mark(step) {
    var order = ["send", "read", "rows", "tickets"];
    var current = step === "done" ? order.length : order.indexOf(step === "store" || step === "commit" ? "tickets" : step);
    box.querySelectorAll(".up-steps li").forEach(function (item, index) {
      item.classList.toggle("is-done", current > index || step === "done");
      item.classList.toggle("is-now", current === index && step !== "done");
    });
  }

  function setPercent(value) {
    percent = Math.max(percent, Math.min(100, value));
    var shown = Math.round(percent);
    pctNode.textContent = shown + "%";
    bar.style.width = shown + "%";
    track.setAttribute("aria-valuenow", String(shown));
  }

  function setLabel(text) {
    label.textContent = text;
    track.setAttribute("aria-valuetext", text);
  }

  function fail(message) {
    box.hidden = false;
    box.classList.add("is-error");
    clearInterval(clock);
    setLabel(message);
    submit.disabled = false;
    fileInput.disabled = false;
  }

  function size(bytes) {
    var value = Number(bytes) || 0;
    if (value < 1024) return value + " B";
    if (value < 1048576) return Math.round(value / 1024) + " KB";
    return (value / 1048576).toFixed(1) + " MB";
  }
})();
