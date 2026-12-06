(function () {
  var box = document.getElementById("slip-box");
  var fileInput = document.getElementById("slip-file");
  var status = document.getElementById("slip-status");
  var read = document.getElementById("slip-read");
  if (!box || !fileInput || !read) return;

  var plateMode = box.dataset.mode === "plate";
  var activeReqId = 0;
  var activeController = null;
  var retryTimer = null;
  var finishTimer = null;

  function setStatus(text, isError) {
    if (!status) return;
    status.textContent = text || "";
    status.classList.toggle("is-bad", Boolean(isError));
  }

  function setBusy(busy) {
    box.classList.toggle("is-loading", busy);
    box.setAttribute("aria-busy", busy ? "true" : "false");
  }

  fileInput.addEventListener("change", function () {
    var file = fileInput.files && fileInput.files[0];
    fileInput.value = "";
    if (!file) return;
    if (file.size > 12 * 1024 * 1024) {
      setStatus("ภาพต้องไม่เกิน 12 MB", true);
      return;
    }
    cancelPending();
    activeReqId += 1;
    sendSlip(file, false, activeReqId);
  });

  function cancelPending() {
    if (retryTimer) {
      clearTimeout(retryTimer);
      retryTimer = null;
    }
    if (finishTimer) {
      clearTimeout(finishTimer);
      finishTimer = null;
    }
    if (activeController) {
      try { activeController.abort(); } catch (_e) {}
      activeController = null;
    }
  }

  function sendSlip(file, again, reqId) {
    var url = box.dataset.url;
    var csrfNode = document.getElementById("slip-csrf");
    if (!url || !csrfNode || !csrfNode.value) {
      setStatus("ข้อมูลหน้าเว็บไม่ครบ กรุณารีเฟรชแล้วลองใหม่", true);
      return;
    }
    var body = new FormData();
    body.append("csrf", csrfNode.value);
    body.append(plateMode ? "plate" : "slip", file, file.name || (plateMode ? "plate.jpg" : "slip.jpg"));
    setStatus(again ? (plateMode ? "กำลังอ่านทะเบียนอีกครั้ง" : "กำลังอ่านใบส่งอีกครั้ง") : "", false);
    read.hidden = true;
    setBusy(true);
    startProgress(again);

    var controller = new AbortController();
    activeController = controller;
    var timer = setTimeout(function () { controller.abort(); }, 50000);

    fetch(url, {
      method: "POST",
      body: body,
      headers: { Accept: "application/json" },
      signal: controller.signal
    })
      .then(function (response) {
        return response.text().then(function (raw) {
          var payload = null;
          if (raw) {
            try { payload = JSON.parse(raw); } catch (_e) { payload = null; }
          }
          if (!response.ok) {
            var msg = payload && payload.message;
            if (!msg) {
              if (response.status === 413) msg = "ภาพใหญ่เกินไป กรุณาย่อขนาดหรือถ่ายใหม่";
              else if (response.status === 403) msg = "เซสชันหมดอายุ กรุณารีเฟรชหน้าแล้วลองใหม่";
              else if (response.status >= 500) msg = "เซิร์ฟเวอร์ขัดข้องชั่วคราว ลองใหม่อีกครั้ง";
              else msg = plateMode ? "อ่านทะเบียนไม่ได้" : "อ่านใบไม่ได้";
            }
            var err = new Error(msg);
            err.httpStatus = response.status;
            throw err;
          }
          if (!payload || typeof payload !== "object") {
            throw new Error(plateMode ? "รูปแบบข้อมูลทะเบียนไม่ถูกต้อง" : "รูปแบบข้อมูลใบส่งไม่ถูกต้อง");
          }
          return payload;
        });
      })
      .then(function (payload) {
        clearTimeout(timer);
        if (reqId !== activeReqId) return;
        activeController = null;
        setBusy(false);
        finishProgress(reqId);
        show(payload);
      })
      .catch(function (error) {
        clearTimeout(timer);
        if (reqId !== activeReqId) return;
        activeController = null;
        stopProgress();
        var dropped = !error || (!error.httpStatus && (error.name === "TypeError" || error.name === "AbortError" || /fetch|network|abort/i.test(error.message || "")));
        if (!again && dropped) {
          setStatus("การเชื่อมต่อขาด กำลังลองใหม่", false);
          retryTimer = setTimeout(function () {
            retryTimer = null;
            if (reqId === activeReqId) sendSlip(file, true, reqId);
          }, 2000);
          return;
        }
        setBusy(false);
        setStatus(
          dropped
            ? (plateMode ? "อ่านทะเบียนไม่สำเร็จ ลองเลือกภาพอีกครั้ง" : "อ่านใบไม่สำเร็จ ลองเลือกภาพอีกครั้ง")
            : (error.message || (plateMode ? "อ่านทะเบียนไม่ได้" : "อ่านใบไม่ได้")),
          true
        );
      });
  }

  function show(payload) {
    box.dataset.hasPhoto = "1";
    var ready = document.getElementById("slip-ready");
    if (ready) ready.hidden = true;
    var fields = payload.fields || {};
    setStatus(plateMode ? "อ่านทะเบียนแล้ว ตรวจตัวอักษรไทยแล้วกดใส่ในฟอร์ม" : "อ่านแล้ว ตรวจค่าด้านล่างแล้วกดใส่ในฟอร์ม", false);
    var html = "";
    if (payload.photo) {
      html += '<button type="button" class="slip-thumb-btn" data-photo="' + escapeText(payload.photo) + '"><img class="slip-thumb" src="' + escapeText(payload.photo) + '" alt="' + (plateMode ? "ป้ายทะเบียน" : "ใบส่งสินค้า") + '"></button>';
    }
    html += '<div class="slip-edit">';
    if (!plateMode) html += editRow("slip-do", "เลขที่ DO", fields.do_number, "เช่น A26016640");
    html += editRow("slip-plate", "ทะเบียนรถ", fields.plate, "พิมพ์ตัวอักษรไทยให้ครบ");
    if (!plateMode) html += editRow("slip-qty", "จำนวนที่จ่าย", fields.quantity, "จำนวนถัง");
    html += "</div>";
    var checks = [
      ["วันที่บนใบ", fields.doc_date_text],
      ["เลขที่ลงทะเบียน", fields.register_no],
      ["เลขอ้างอิง", fields.reference_no],
      ["รหัสสินค้า", fields.item_code],
      ["หน่วย", fields.unit],
      ["เอกสารอ้างอิง", fields.ref_document]
    ].filter(function (row) { return row[1] !== null && row[1] !== undefined && String(row[1]) !== ""; });
    if (!plateMode && checks.length) {
      html += '<dl class="slip-check">';
      checks.forEach(function (row) {
        html += "<dt>" + escapeText(row[0]) + "</dt><dd>" + escapeText(row[1]) + "</dd>";
      });
      html += "</dl>";
    }
    (payload.warnings || []).forEach(function (warning) {
      html += '<p class="slip-warn">' + escapeText(warning) + "</p>";
    });
    html += '<button type="button" class="btn" id="slip-apply">ใส่ในฟอร์ม</button>';
    read.innerHTML = html;
    read.hidden = false;

    var plateInput = document.getElementById("slip-plate");
    if (plateInput) {
      if (!/[ก-๙]/.test(plateInput.value)) plateInput.classList.add("needs-fix");
      plateInput.addEventListener("input", function () {
        plateInput.classList.toggle("needs-fix", Boolean(plateInput.value.trim()) && !/[ก-๙]/.test(plateInput.value));
      });
    }
    var applyBtn = document.getElementById("slip-apply");
    if (applyBtn) applyBtn.addEventListener("click", apply);

    if (!plateMode && fields.do_number) writeField("do_number", String(fields.do_number));
    if (fields.plate && /[ก-๙]/.test(String(fields.plate))) writeField("plate", String(fields.plate));
    if (!plateMode && fields.quantity !== null && fields.quantity !== undefined && String(fields.quantity) !== "") {
      writeField("sent_qty", String(fields.quantity));
    }
  }

  var progress = document.getElementById("slip-progress");
  var progressBar = document.getElementById("slip-progress-bar");
  var progressLabel = document.getElementById("slip-progress-label");
  var progressPct = document.getElementById("slip-progress-pct");
  var progressTimer = null;
  var progressValue = 0;

  function startProgress(again) {
    if (!progress) return;
    if (finishTimer) {
      clearTimeout(finishTimer);
      finishTimer = null;
    }
    progress.hidden = false;
    progressValue = again ? 12 : 6;
    paintProgress(again ? (plateMode ? "กำลังอ่านทะเบียนอีกครั้ง" : "กำลังอ่านใบส่งอีกครั้ง") : "รับภาพแล้ว");
    clearInterval(progressTimer);
    progressTimer = setInterval(function () {
      if (progressValue < 32) {
        progressValue += 4;
        paintProgress(plateMode ? "กำลังหาป้ายในภาพ" : "กำลังอ่านตัวเลขบนใบ");
      } else if (progressValue < 68) {
        progressValue += 2;
        paintProgress(plateMode ? "กำลังอ่านตัวอักษรไทย" : "กำลังอ่านป้ายทะเบียน");
      } else if (progressValue < 92) {
        progressValue += 0.7;
        paintProgress("กำลังจัดค่าลงฟอร์ม");
      }
    }, 350);
  }

  function paintProgress(label) {
    var shown = Math.max(0, Math.min(100, Math.round(progressValue)));
    if (progressBar) progressBar.style.width = shown + "%";
    if (progressLabel) progressLabel.textContent = label;
    if (progressPct) progressPct.textContent = shown + "%";
    var track = progressBar && progressBar.parentElement;
    if (track) track.setAttribute("aria-valuenow", String(shown));
  }

  function finishProgress(reqId) {
    clearInterval(progressTimer);
    progressTimer = null;
    progressValue = 100;
    paintProgress("อ่านเสร็จ");
    finishTimer = setTimeout(function () {
      finishTimer = null;
      if (progress && reqId === activeReqId) progress.hidden = true;
    }, 500);
  }

  function stopProgress() {
    clearInterval(progressTimer);
    progressTimer = null;
    if (progress) progress.hidden = true;
  }

  var modal = document.getElementById("photo-modal");
  var modalImg = document.getElementById("photo-modal-img");
  var modalClose = document.getElementById("photo-modal-close");
  if (modal && modalClose) {
    modalClose.addEventListener("click", function () {
      if (modal.open) modal.close();
    });
    modal.addEventListener("click", function (event) {
      if (event.target === modal && modal.open) modal.close();
    });
  }
  document.addEventListener("click", function (event) {
    var trigger = event.target.closest ? event.target.closest("[data-photo], a.js-photo") : null;
    if (!trigger || !modal || !modalImg) return;
    var src = trigger.getAttribute("data-photo") || trigger.getAttribute("href");
    if (!src) return;
    event.preventDefault();
    modalImg.src = src;
    if (modal.showModal && !modal.open) modal.showModal();
  });

  function apply() {
    var doValue = plateMode ? "" : valueOf("slip-do");
    var plateValue = valueOf("slip-plate");
    var qtyValue = plateMode ? "" : valueOf("slip-qty");
    if (!doValue && !plateValue && !qtyValue) {
      setStatus("ยังไม่มีค่าให้ใส่ในฟอร์ม", true);
      return;
    }
    if (plateValue && !/[ก-๙]/.test(plateValue)) {
      setStatus("พิมพ์ตัวอักษรไทยหน้าทะเบียนให้ครบก่อน", true);
      var plateInput = document.getElementById("slip-plate");
      if (plateInput) plateInput.focus();
      return;
    }
    if (doValue) writeField("do_number", doValue);
    if (plateValue) writeField("plate", plateValue);
    if (qtyValue) writeField("sent_qty", qtyValue);
    setStatus("ใส่ในฟอร์มแล้ว ตรวจอีกครั้งก่อนกดยืนยันยอด", false);
  }

  function editRow(id, label, value, placeholder) {
    var shown = value === null || value === undefined ? "" : String(value);
    return "<label>" + escapeText(label) +
      '<input id="' + id + '" form="slip-picker" value="' + escapeText(shown) + '" placeholder="' + escapeText(placeholder) + '" autocomplete="off"></label>';
  }

  function valueOf(id) {
    var input = document.getElementById(id);
    return input ? input.value.trim() : "";
  }

  function writeField(name, value) {
    var input = field(name);
    if (!input) return;
    input.value = value;
    input.classList.add("from-slip");
    input.dispatchEvent(new Event("input", { bubbles: true }));
    input.dispatchEvent(new Event("change", { bubbles: true }));
    if (name === "sent_qty") {
      var shown = document.getElementById("sent-read");
      var number = Number(value);
      if (shown) shown.textContent = Number.isFinite(number) ? number.toLocaleString("th-TH") : value;
    }
  }

  function field(name) {
    var forms = [];
    var job = document.getElementById("job-form");
    if (job) forms.push(job);
    document.querySelectorAll("form.step-form").forEach(function (form) { forms.push(form); });
    for (var i = 0; i < forms.length; i++) {
      var input = forms[i].querySelector('[name="' + name + '"]');
      if (input) return input;
    }
    return null;
  }

  function escapeText(value) {
    return String(value)
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;");
  }

  window.addEventListener("pagehide", function () {
    cancelPending();
    stopProgress();
  });
})();
