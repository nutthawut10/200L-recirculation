(function () {
  const reduce = window.matchMedia("(prefers-reduced-motion: reduce)").matches;

  document.querySelectorAll("[data-count]").forEach(function (node) {
    const end = Number(node.dataset.count);
    if (!Number.isFinite(end)) return;
    if (reduce) {
      node.textContent = format(end);
      return;
    }
    const start = performance.now();
    const duration = 700;
    function frame(now) {
      const progress = Math.min((now - start) / duration, 1);
      const eased = 1 - Math.pow(1 - progress, 3);
      node.textContent = format(end * eased);
      if (progress < 1) requestAnimationFrame(frame);
    }
    requestAnimationFrame(frame);
  });

  function format(value) {
    const rounded = Math.round(value * 100) / 100;
    if (Math.abs(rounded - Math.round(rounded)) < 0.001) {
      return Math.round(rounded).toLocaleString("th-TH");
    }
    return rounded.toLocaleString("th-TH", { maximumFractionDigits: 2 });
  }

  const copy = document.getElementById("copy-link");
  if (copy) {
    copy.addEventListener("click", function () {
      const link = copy.dataset.link || location.href;
      const done = function () { copy.textContent = "คัดลอกลิงก์แล้ว"; };
      if (navigator.clipboard && window.isSecureContext) {
        navigator.clipboard.writeText(link).then(done).catch(function () { window.prompt("คัดลอกลิงก์นี้", link); });
      } else {
        window.prompt("คัดลอกลิงก์นี้", link);
        done();
      }
    });
  }

  const live = document.getElementById("live-balance");
  if (live) {
    const opening = live.dataset.opening === "" ? null : Number(live.dataset.opening);
    const sentInput = document.querySelector("[name=sent_qty]");
    const backInput = document.querySelector("[name=returned_qty]");
    const rejectInput = document.querySelector("[name=reject_product_qty]");
    const damagedInput = document.querySelector("[name=reject_empty_qty]");
    function refresh() {
      const sent = numberOr(sentInput, live.dataset.sent);
      const back = backInput && backInput.value !== "" ? Number(backInput.value) : null;
      const rejected = numberOr(rejectInput, live.dataset.reject || 0);
      const damaged = numberOr(damagedInput, live.dataset.damaged || 0);
      const sentNode = document.getElementById("card-sent");
      const backNode = document.getElementById("card-back");
      const rejectNode = document.getElementById("card-reject");
      const balanceNode = document.getElementById("card-balance");
      if (sentNode) sentNode.textContent = format(sent);
      if (backNode) backNode.textContent = back === null ? "—" : format(back);
      if (rejectNode) rejectNode.textContent = format(rejected);
      if (balanceNode) {
        if (opening === null || back === null) balanceNode.textContent = "—";
        else balanceNode.textContent = format(opening + sent - back - rejected - damaged);
      }
    }
    [sentInput, backInput, rejectInput, damagedInput].forEach(function (input) {
      if (input) input.addEventListener("input", refresh);
    });
  }

  function numberOr(input, fallback) {
    if (input && input.value !== "") return Number(input.value);
    return Number(fallback || 0);
  }

  const drop = document.querySelector(".drop");
  if (drop) {
    ["dragover", "dragenter"].forEach(function (name) {
      drop.addEventListener(name, function (event) {
        event.preventDefault();
        drop.classList.add("over");
      });
    });
    drop.addEventListener("dragleave", function () {
      drop.classList.remove("over");
    });
    const input = drop.querySelector("input[type=file]");
    const label = drop.querySelector("strong");
    drop.addEventListener("drop", function (event) {
      event.preventDefault();
      drop.classList.remove("over");
      if (!input || !event.dataTransfer || !event.dataTransfer.files.length) return;
      input.files = event.dataTransfer.files;
      if (label && input.files[0]) label.textContent = input.files[0].name;
    });
    if (input && label) {
      input.addEventListener("change", function () {
        if (input.files && input.files[0]) label.textContent = input.files[0].name;
      });
    }
  }

  function applyTheme(theme, persist) {
    document.documentElement.setAttribute("data-theme", theme);
    if (persist) localStorage.setItem("drum-theme", theme);
    var meta = document.querySelector('meta[name="theme-color"]');
    if (meta) meta.setAttribute("content", theme === "dark" ? "#10161c" : "#ffffff");
    document.querySelectorAll(".theme-toggle").forEach(function (button) {
      var dark = theme === "dark";
      var label = button.querySelector("span");
      var labelText = dark ? "โหมดสว่าง" : "โหมดมืด";
      if (label) label.textContent = labelText;
      else button.textContent = labelText;
      button.setAttribute("aria-label", labelText);
      button.setAttribute("aria-pressed", dark ? "true" : "false");
    });
  }
  function chartsNeedReload() {
    return document.getElementById("chart-data") || document.getElementById("yard");
  }
  applyTheme(document.documentElement.getAttribute("data-theme") || "light", false);
  document.querySelectorAll(".theme-toggle").forEach(function (button) {
    button.addEventListener("click", function () {
      var next = document.documentElement.getAttribute("data-theme") === "dark" ? "light" : "dark";
      applyTheme(next, true);
      if (chartsNeedReload()) location.reload();
    });
  });
  var scheme = window.matchMedia("(prefers-color-scheme: dark)");
  if (scheme.addEventListener) {
    scheme.addEventListener("change", function (event) {
      if (localStorage.getItem("drum-theme")) return;
      applyTheme(event.matches ? "dark" : "light", false);
      if (chartsNeedReload()) location.reload();
    });
  }

  var fold = document.querySelector(".nav-fold");
  function setNav(collapsed) {
    document.documentElement.classList.toggle("nav-collapsed", collapsed);
    localStorage.setItem("drum-nav", collapsed ? "closed" : "open");
    if (!fold) return;
    fold.setAttribute("aria-expanded", collapsed ? "false" : "true");
    fold.setAttribute("aria-label", collapsed ? "เปิดเมนู" : "ปิดเมนู");
  }
  if (fold) {
    if (document.documentElement.classList.contains("nav-collapsed")) {
      fold.setAttribute("aria-expanded", "false");
      fold.setAttribute("aria-label", "เปิดเมนู");
    }
    document.querySelectorAll(".ig-nav a").forEach(function (link) {
      var text = link.querySelector("span");
      if (text && !link.getAttribute("title")) link.setAttribute("title", text.textContent.trim());
    });
    fold.addEventListener("click", function () {
      setNav(!document.documentElement.classList.contains("nav-collapsed"));
    });
    var openSearch = document.querySelector(".nav-search-open");
    if (openSearch) {
      openSearch.addEventListener("click", function () {
        setNav(false);
        var field = document.querySelector(".ig-nav .nav-search input");
        if (field) field.focus();
      });
    }
  }

  document.querySelectorAll(".tab-more").forEach(function (box) {
    box.addEventListener("click", function (event) {
      if (event.target === box) box.removeAttribute("open");
    });
  });

  var toTop = document.querySelector(".to-top");
  if (toTop) {
    var topWait = false;
    function syncToTop() {
      var y = window.scrollY || document.documentElement.scrollTop || 0;
      var show = y > 280;
      if (show && window.matchMedia("(max-width: 860px)").matches) {
        var hit = document.elementFromPoint(window.innerWidth - 40, window.innerHeight - 102);
        if (hit && hit.closest("a, button, input, select, textarea, summary, label")) show = false;
      }
      toTop.hidden = !show;
      toTop.classList.toggle("is-on", show);
      topWait = false;
    }
    window.addEventListener("scroll", function () {
      if (topWait) return;
      topWait = true;
      requestAnimationFrame(syncToTop);
    }, { passive: true });
    toTop.addEventListener("click", function () {
      var reduce = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
      window.scrollTo({ top: 0, behavior: reduce ? "auto" : "smooth" });
    });
    syncToTop();
  }

  function pageTables() {
  document.querySelectorAll("table[data-page]").forEach(function (table) {
    if (table.dataset.paged === "1") return;
    var body = table.tBodies[0];
    if (!body) return;
    var size = Number(table.dataset.page) || 25;
    var rows = Array.prototype.slice.call(body.rows);
    if (rows.length <= size) return;
    table.dataset.paged = "1";
    var ranges = [];
    var cursor = 0;
    while (cursor < rows.length) {
      var rangeEnd = Math.min(cursor + size, rows.length);
      var guard = 0;
      while (guard < 40 && rangeEnd < rows.length) {
        var next = rangeEnd;
        for (var i = cursor; i < rangeEnd; i++) next = Math.max(next, spansPast(rows[i], i, rangeEnd));
        if (next === rangeEnd) break;
        rangeEnd = Math.min(rows.length, next);
        guard += 1;
      }
      ranges.push([cursor, rangeEnd]);
      cursor = rangeEnd;
    }
    if (ranges.length < 2) return;
    var page = 1;
    var nav = document.createElement("nav");
    nav.className = "pager js-pager";
    nav.setAttribute("aria-label", "เลื่อนหน้าตาราง");
    var wrap = table.closest(".table-wrap, .xlsx-wrap, .report-scroll") || table;
    wrap.insertAdjacentElement("afterend", nav);

    function spansPast(row, index, end) {
      var cells = row.cells;
      for (var c = 0; c < cells.length; c++) {
        var span = Number(cells[c].getAttribute("rowspan")) || 1;
        if (index + span > end) return index + span;
      }
      return end;
    }

    function render() {
      var start = ranges[page - 1][0];
      var end = ranges[page - 1][1];
      var pages = ranges.length;
      rows.forEach(function (row, index) {
        row.classList.toggle("page-off", index < start || index >= end);
      });
      nav.replaceChildren();
      var label = document.createElement("span");
      label.textContent = "แสดง " + (start + 1).toLocaleString("th-TH") + "–" + end.toLocaleString("th-TH") + " จาก " + rows.length.toLocaleString("th-TH");
      nav.appendChild(label);
      var buttons = document.createElement("div");
      function addControl(text, target, disabled, current) {
        var node;
        if (current) {
          node = document.createElement("b");
          node.textContent = text;
        } else if (disabled || target === 0) {
          node = document.createElement("span");
          node.textContent = text;
        } else {
          node = document.createElement("a");
          node.href = "#";
          node.textContent = text;
          node.addEventListener("click", function (event) {
            event.preventDefault();
            page = target;
            render();
            if (wrap.classList.contains("xlsx-wrap")) wrap.scrollTop = 0;
            else table.scrollIntoView({ block: "nearest" });
          });
        }
        buttons.appendChild(node);
      }
      addControl("ก่อนหน้า", page - 1, page <= 1, false);
      pageWindow(page, pages).forEach(function (number) {
        if (number === 0) addControl("…", 0, true, false);
        else addControl(String(number), number, false, number === page);
      });
      addControl("ถัดไป", page + 1, page >= pages, false);
      nav.appendChild(buttons);
    }

    function pageWindow(current, pages) {
      if (pages <= 7) {
        var all = [];
        for (var n = 1; n <= pages; n++) all.push(n);
        return all;
      }
      var chosen = [1, pages];
      for (var n = current - 2; n <= current + 2; n++) {
        if (n > 1 && n < pages) chosen.push(n);
      }
      chosen.sort(function (a, b) { return a - b; });
      var unique = [];
      chosen.forEach(function (n) {
        if (unique.indexOf(n) === -1) unique.push(n);
      });
      var windowed = [];
      var previous = 0;
      unique.forEach(function (n) {
        if (previous && n > previous + 1) windowed.push(0);
        windowed.push(n);
        previous = n;
      });
      return windowed;
    }

    render();
  });
  }
  function bindSheet() {
    var wrap = document.querySelector("body.sheet-page .xlsx-wrap");
    if (!wrap) return;
    var body = wrap.querySelector("tbody");
    if (!body) return;
    var rows = Array.prototype.slice.call(body.rows);
    var search = document.querySelector(".sheet-find input");
    var keys = document.querySelectorAll(".sheet-key button");
    var pos = document.querySelector(".sheet-pos");
    var active = "";
    var query = "";
    var table = wrap.querySelector("table");
    var head = body.querySelector("tr.sheet-head");
    var copy = null;
    if (head && table && table.tHead) {
      copy = document.createElement("tr");
      copy.className = "sheet-head-copy";
      copy.hidden = true;
      Array.prototype.forEach.call(head.cells, function (cell) {
        var pinned = document.createElement("th");
        pinned.className = cell.className;
        pinned.innerHTML = cell.innerHTML;
        pinned.style.cssText = cell.style.cssText;
        if (cell.colSpan > 1) pinned.colSpan = cell.colSpan;
        copy.appendChild(pinned);
      });
      table.tHead.appendChild(copy);
    }

    function pinHead() {
      if (!copy || !head) return;
      var letters = table.tHead.rows[0];
      var top = letters.getBoundingClientRect().height;
      Array.prototype.forEach.call(copy.cells, function (cell) { cell.style.top = top + "px"; });
      var line = wrap.getBoundingClientRect().top + top;
      copy.hidden = head.getBoundingClientRect().top >= line - 1;
    }

    function apply() {
      rows.forEach(function (row) {
        row.classList.remove("sheet-hit");
        var keep = row.classList.contains("sheet-head");
        var markOk = !active || keep || row.classList.contains(active);
        var textOk = !query || keep || row.textContent.toLowerCase().indexOf(query) !== -1;
        row.classList.toggle("sheet-off", !(markOk && textOk));
      });
      syncPos();
      pinHead();
    }

    function syncPos() {
      if (!pos) return;
      var edge = wrap.getBoundingClientRect().top + 42;
      var current = null;
      var shown = 0;
      rows.forEach(function (row) {
        if (row.classList.contains("sheet-off")) return;
        if (row.classList.contains("sheet-head")) return;
        shown += 1;
        if (!current && row.getBoundingClientRect().bottom > edge) current = row;
      });
      if (!shown) {
        pos.textContent = "ไม่พบแถว";
        return;
      }
      if (!current) current = rows[rows.length - 1];
      var number = (current.id || "").replace(/^r/, "");
      var text = "แถว " + Number(number).toLocaleString("th-TH") + " จาก " + rows.length.toLocaleString("th-TH");
      if (query || active) text += " · เหลือ " + shown.toLocaleString("th-TH");
      pos.textContent = text;
    }

    function reveal(row) {
      var sticky = 42;
      var delta = row.getBoundingClientRect().top - wrap.getBoundingClientRect().top - sticky;
      wrap.scrollTop += delta;
      syncPos();
    }

    keys.forEach(function (button) {
      button.addEventListener("click", function () {
        active = button.getAttribute("aria-pressed") === "true" ? "" : button.dataset.mark;
        keys.forEach(function (other) {
          other.setAttribute("aria-pressed", other.dataset.mark === active ? "true" : "false");
        });
        apply();
        wrap.scrollTop = 0;
        syncPos();
      });
    });
    if (search) {
      search.addEventListener("input", function () {
        query = search.value.trim().toLowerCase();
        apply();
      });
    }
    document.addEventListener("click", function (event) {
      var button = event.target.closest ? event.target.closest(".sheet-jump") : null;
      if (!button) return;
      active = "";
      query = "";
      if (search) search.value = "";
      keys.forEach(function (other) { other.setAttribute("aria-pressed", "false"); });
      apply();
      var row = document.getElementById("r" + button.dataset.row);
      if (!row) {
        if (pos) pos.textContent = "ไม่พบแถวนี้ในตาราง";
        return;
      }
      row.classList.add("sheet-hit");
      reveal(row);
    });
    wrap.addEventListener("scroll", function () {
      if (wrap.dataset.posWait === "1") return;
      wrap.dataset.posWait = "1";
      requestAnimationFrame(function () {
        wrap.dataset.posWait = "";
        syncPos();
        pinHead();
      });
    }, { passive: true });
    syncPos();
    pinHead();
    var marked = (location.hash || "").match(/^#r(\d+)$/);
    if (marked) {
      var target = document.getElementById("r" + marked[1]);
      if (target) {
        target.classList.add("sheet-hit");
        reveal(target);
      }
    }
  }

  pageTables();
  bindSheet();
  bindBranchPicks();
  bindFlowPlayer();

  function bindFlowPlayer() {
    const player = document.getElementById("flow-player");
    if (!player) return;
    const stops = Array.from(player.querySelectorAll("[data-flow-step]"));
    const scenes = Array.from(player.querySelectorAll("[data-scene]"));
    const mapNodes = Array.from(document.querySelectorAll("[data-map-step]"));
    const fill = document.getElementById("flow-rail-fill");
    const playBtn = player.querySelector("[data-flow-play]");
    const prevBtn = player.querySelector("[data-flow-prev]");
    const nextBtn = player.querySelector("[data-flow-next]");
    let current = 1;
    let playing = true;
    let timer = null;

    function show(step) {
      current = ((step - 1 + stops.length) % stops.length) + 1;
      player.dataset.step = String(current);
      stops.forEach(function (btn, idx) {
        const num = idx + 1;
        const on = num === current;
        btn.classList.toggle("on", on);
        btn.classList.toggle("done", num < current);
        btn.setAttribute("aria-selected", on ? "true" : "false");
      });
      scenes.forEach(function (scene) {
        scene.classList.toggle("on", Number(scene.dataset.scene) === current);
      });
      mapNodes.forEach(function (node) {
        node.classList.toggle("active-flow", Number(node.getAttribute("data-map-step")) === current);
      });
      if (fill && stops.length > 1) {
        fill.style.width = (((current - 1) / (stops.length - 1)) * 100).toFixed(1) + "%";
      }
    }

    function restart() {
      if (timer) clearInterval(timer);
      if (playing) {
        timer = setInterval(function () { show(current + 1); }, 4200);
      }
    }

    stops.forEach(function (btn) {
      btn.addEventListener("click", function () {
        show(Number(btn.getAttribute("data-flow-step")) || 1);
        restart();
      });
    });
    mapNodes.forEach(function (node) {
      node.addEventListener("click", function () {
        show(Number(node.getAttribute("data-map-step")) || 1);
        restart();
      });
    });
    if (prevBtn) {
      prevBtn.addEventListener("click", function () {
        show(current - 1);
        restart();
      });
    }
    if (nextBtn) {
      nextBtn.addEventListener("click", function () {
        show(current + 1);
        restart();
      });
    }
    if (playBtn) {
      playBtn.addEventListener("click", function () {
        playing = !playing;
        playBtn.setAttribute("aria-pressed", playing ? "true" : "false");
        playBtn.classList.toggle("primary", playing);
        playBtn.textContent = playing ? "กำลังเล่นอัตโนมัติ" : "หยุดชั่วคราว (กดเพื่อเล่น)";
        restart();
      });
    }
    show(1);
    restart();
  }

  function bindBranchPicks() {
    document.querySelectorAll(".branch-pick").forEach(function (pick) {
      const input = pick.querySelector("input");
      const menu = pick.querySelector(".branch-menu");
      if (!input || !menu) return;
      let names = [];
      let ids = [];
      try { names = JSON.parse(pick.dataset.branches || "[]"); } catch (error) { names = []; }
      try { ids = JSON.parse(pick.dataset.ids || "[]"); } catch (error) { ids = []; }
      const go = pick.dataset.mode === "go";
      let activeIndex = -1;

      function choose(index) {
        const button = menu.querySelectorAll("button")[index];
        if (!button) return;
        const name = button.dataset.name || "";
        const id = button.dataset.id || "";
        if (go && button.dataset.add === "1") {
          const form = pick.closest("form");
          const hidden = form && form.querySelector("input[name=name]");
          if (hidden) {
            hidden.value = name;
            form.submit();
          }
          return;
        }
        if (go && id) {
          location.href = (pick.dataset.base || location.pathname) + "?branch=" + encodeURIComponent(id);
          return;
        }
        if (go && button.dataset.all === "1") {
          location.href = pick.dataset.base || location.pathname;
          return;
        }
        input.value = name;
        input.dispatchEvent(new Event("input", { bubbles: true }));
        menu.hidden = true;
      }

      function render() {
        const query = input.value.trim();
        const folded = query.toLowerCase();
        menu.innerHTML = "";
        activeIndex = -1;
        if (go) {
          const item = document.createElement("li");
          const button = document.createElement("button");
          button.type = "button";
          button.dataset.all = "1";
          button.textContent = "ทุกสาขา";
          item.appendChild(button);
          menu.appendChild(item);
        }
        names.forEach(function (name, index) {
          if (folded && name.toLowerCase().indexOf(folded) === -1) return;
          const item = document.createElement("li");
          const button = document.createElement("button");
          button.type = "button";
          button.dataset.name = name;
          if (ids[index] != null) button.dataset.id = String(ids[index]);
          button.textContent = name;
          item.appendChild(button);
          menu.appendChild(item);
        });
        const exact = names.some(function (name) { return name.trim().toLowerCase() === folded; });
        if (query && !exact && pick.dataset.readonly !== "1") {
          const item = document.createElement("li");
          const button = document.createElement("button");
          button.type = "button";
          button.dataset.add = "1";
          button.dataset.name = query;
          button.textContent = "เพิ่มสาขา " + query;
          item.appendChild(button);
          menu.appendChild(item);
        }
        menu.hidden = menu.children.length === 0;
      }

      menu.addEventListener("click", function (event) {
        const button = event.target.closest("button");
        if (!button || !menu.contains(button)) return;
        const buttons = Array.from(menu.querySelectorAll("button"));
        choose(buttons.indexOf(button));
      });
      input.addEventListener("input", render);
      input.addEventListener("focus", render);
      input.addEventListener("keydown", function (event) {
        const buttons = Array.from(menu.querySelectorAll("button"));
        if (event.key === "ArrowDown" && buttons.length) {
          event.preventDefault();
          menu.hidden = false;
          activeIndex = Math.min(buttons.length - 1, activeIndex + 1);
        } else if (event.key === "ArrowUp" && buttons.length) {
          event.preventDefault();
          activeIndex = Math.max(0, activeIndex - 1);
        } else if (event.key === "Enter") {
          if (go || !menu.hidden) event.preventDefault();
          if (menu.hidden || !buttons.length) return;
          if (activeIndex >= 0) choose(activeIndex);
          else {
            const addAt = buttons.findIndex(function (button) { return button.dataset.add === "1"; });
            choose(addAt >= 0 ? addAt : 0);
          }
          return;
        } else if (event.key === "Escape") {
          menu.hidden = true;
          return;
        } else {
          return;
        }
        buttons.forEach(function (button, index) { button.classList.toggle("on", index === activeIndex); });
        if (buttons[activeIndex]) buttons[activeIndex].scrollIntoView({ block: "nearest" });
      });
      document.addEventListener("click", function (event) {
        if (!pick.contains(event.target)) menu.hidden = true;
      });
    });
  }

  if (document.body.classList.contains("layout-job") && window.matchMedia("(max-width: 860px)").matches) {
    document.querySelectorAll("#job-form, .visit-form").forEach(function (form) {
      form.addEventListener("focusin", function (event) {
        if (event.target.closest(".field-actions")) return;
        document.body.classList.add("job-typing");
      });
      form.addEventListener("focusout", function () {
        setTimeout(function () {
          var active = document.activeElement;
          if (!form.contains(active) || (active && active.closest(".field-actions"))) {
            document.body.classList.remove("job-typing");
          }
        }, 80);
      });
    });
  }

  const active = document.querySelector(".nav-links a.active");
  if (active && active.parentElement) {
    const bar = active.parentElement;
    const shift = active.offsetLeft - (bar.clientWidth - active.offsetWidth) / 2;
    bar.scrollLeft = Math.max(0, shift);
  }

  document.addEventListener("keydown", function (event) {
    if (event.key !== "/" || event.ctrlKey || event.metaKey || event.altKey) return;
    const tag = event.target && event.target.tagName ? event.target.tagName.toLowerCase() : "";
    if (tag === "input" || tag === "textarea" || tag === "select" || (event.target && event.target.isContentEditable)) return;
    const target = document.querySelector(
      ".today-find input[type=search], .yard-find input[type=search], #stock-filter input[type=search], .filter-bar input[type=search], #aging-search, .member-find, .audit-bar input[type=search], .ig-nav .nav-search input[type=search]"
    );
    if (!target) return;
    event.preventDefault();
    if (target.closest(".ig-nav") && document.documentElement.classList.contains("nav-collapsed")) {
      document.documentElement.classList.remove("nav-collapsed");
      localStorage.setItem("drum-nav", "open");
    }
    target.focus();
    if (target.select) target.select();
  });

  document.querySelectorAll("form.attach").forEach(function (form) {
    form.addEventListener("submit", function (event) {
      var input = form.querySelector('input[type="file"]');
      var note = form.parentElement && form.parentElement.querySelector(".attach-note");
      if (!input || !input.files || !input.files.length) return;
      var keep = [];
      var problems = [];
      var total = 0;
      Array.prototype.forEach.call(input.files, function (file) {
        var name = file.name || "";
        if (!/\.(jpe?g|png|webp|heic|heif|mp4|webm|mov)$/i.test(name)) {
          problems.push(name + " ไม่ใช่ชนิดที่รองรับ");
          return;
        }
        if (file.size > 25 * 1024 * 1024) {
          problems.push(name + " ใหญ่เกิน 25 MB");
          return;
        }
        total += file.size;
        keep.push(file);
      });
      if (keep.length > 12) {
        keep.slice(12).forEach(function (file) {
          problems.push(file.name + " เกิน 12 ไฟล์");
        });
        keep = keep.slice(0, 12);
      }
      while (keep.length && total > 80 * 1024 * 1024) {
        var dropped = keep.pop();
        total -= dropped.size;
        problems.push(dropped.name + " ทำให้รวมเกิน 80 MB");
      }
      if (!keep.length) {
        event.preventDefault();
        if (note) {
          note.classList.add("is-bad");
          note.textContent = problems[0] || "เลือกไฟล์ JPG, PNG, WEBP, MP4, WEBM หรือ MOV";
        }
        return;
      }
      if (problems.length && window.DataTransfer) {
        var bag = new DataTransfer();
        keep.forEach(function (file) { bag.items.add(file); });
        input.files = bag.files;
      }
    });
  });

  var mediaModal = document.getElementById("media-modal");
  var mediaImg = document.getElementById("media-modal-img");
  var mediaVideo = document.getElementById("media-modal-video");
  var mediaClose = document.getElementById("media-modal-close");
  function stopMedia() {
    if (mediaVideo) {
      mediaVideo.pause();
      mediaVideo.removeAttribute("src");
      mediaVideo.load();
    }
  }
  if (mediaModal && mediaClose) {
    mediaClose.addEventListener("click", function () { mediaModal.close(); });
    mediaModal.addEventListener("close", stopMedia);
    mediaModal.addEventListener("click", function (event) {
      if (event.target === mediaModal) mediaModal.close();
    });
  }
  document.addEventListener("click", function (event) {
    var trigger = event.target.closest(".js-photo, .js-video");
    if (!trigger || !mediaModal || trigger.closest(".slip-box")) return;
    var src = trigger.getAttribute("data-src");
    if (!src) return;
    event.preventDefault();
    var isVideo = trigger.classList.contains("js-video");
    if (isVideo && mediaVideo) {
      if (mediaImg) {
        mediaImg.hidden = true;
        mediaImg.removeAttribute("src");
      }
      mediaVideo.hidden = false;
      mediaVideo.src = src;
      var play = mediaVideo.play();
      if (play && play.catch) play.catch(function () {});
    } else if (mediaImg) {
      stopMedia();
      if (mediaVideo) mediaVideo.hidden = true;
      mediaImg.hidden = false;
      mediaImg.src = src;
    }
    if (mediaModal.showModal) mediaModal.showModal();
  });
})();
