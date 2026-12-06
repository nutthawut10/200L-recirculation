const PAGE = 24;
let pointAt = function () {};
let selectSlot = function () {};
let currentHot = -1;
let currentPinned = -1;
let currentSort = "all";
let currentFilterKey = "";
let rosterState = null;

const stage = document.getElementById("yard");
const holder = document.getElementById("chart-data");
const canvas = document.getElementById("yard-canvas");

if (stage && holder && canvas) {
  const reduced = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  let payload = null;
  try {
    payload = JSON.parse(holder.textContent);
  } catch (_e) {
    payload = null;
  }
  const mode = payload && payload.mode;
  const baseRoster = payload
    ? (payload.roster || payload.bars || []).filter(function (row) { return partQty(row) > 0; })
    : [];

  if (!baseRoster.length || !hasWebGL()) {
    showFallback();
  } else {
    import("https://cdn.jsdelivr.net/npm/three@0.170.0/build/three.module.js")
      .then(function (THREE) {
        initYard(THREE, baseRoster, payload.roster_tail, mode, reduced);
      })
      .catch(showFallback);
  }
}

function hasWebGL() {
  try {
    const probe = document.createElement("canvas");
    return !!(probe.getContext("webgl2") || probe.getContext("webgl"));
  } catch (_e) {
    return false;
  }
}

function showFallback() {
  if (!stage) return;
  const note = stage.querySelector(".yard-fallback");
  if (note) note.hidden = false;
  if (canvas) canvas.hidden = true;
}

function num(value) {
  return Math.max(0, Number(value) || 0);
}

function partQty(row) {
  return num(row.returned) + num(row.still_out) + num(row.waiting);
}

function metricFor(row, sortKey) {
  if (sortKey === "waiting") return num(row.waiting);
  if (sortKey === "still_out") return num(row.still_out);
  if (sortKey === "returned") return num(row.returned);
  return partQty(row);
}

function qty(value) {
  return num(value).toLocaleString("th-TH");
}

function sortRoster(roster, sortKey) {
  const copy = roster.slice();
  copy.sort(function (a, b) {
    if (sortKey === "waiting") {
      return (num(b.waiting) - num(a.waiting)) || (partQty(b) - partQty(a));
    }
    if (sortKey === "still_out") {
      return (num(b.still_out) - num(a.still_out)) || (partQty(b) - partQty(a));
    }
    if (sortKey === "returned") {
      return (num(b.returned) - num(a.returned)) || (partQty(b) - partQty(a));
    }
    return ((num(b.still_out) + num(b.waiting)) - (num(a.still_out) + num(a.waiting))) || (partQty(b) - partQty(a));
  });
  return copy;
}

function planScene(roster, tail, mode) {
  const extra = tail && (num(tail.returned) + num(tail.still_out) + num(tail.waiting)) > 0 ? tail : null;
  const total = roster.length + (extra ? num(extra.count) : 0);
  if (total <= 8 && !extra) return { rows: roster.slice(), featured: roster.length, rest: false };
  const keep = Math.min(7, roster.length);
  const bucket = { returned: 0, still_out: 0, waiting: 0, sent: 0, trips: 0, open_trips: 0 };
  roster.slice(keep).forEach(function (row) { addQty(bucket, row); });
  if (extra) addQty(bucket, extra);
  const restCount = roster.length - keep + (extra ? num(extra.count) : 0);
  const rows = roster.slice(0, keep);
  if (restCount > 0 && partQty(bucket) > 0) {
    rows.push({
      name: "อื่นๆ " + qty(restCount) + (mode === "orders" ? " เที่ยว" : " ราย"),
      rest: true,
      restCount: restCount,
      returned: bucket.returned,
      still_out: bucket.still_out,
      waiting: bucket.waiting,
      sent: bucket.sent,
      trips: bucket.trips,
      open_trips: bucket.open_trips,
    });
  }
  return { rows: rows, featured: keep, rest: rows.length > keep };
}

function addQty(bucket, row) {
  bucket.returned += num(row.returned);
  bucket.still_out += num(row.still_out);
  bucket.waiting += num(row.waiting);
  bucket.sent += num(row.sent);
  bucket.trips += num(row.trips || 1);
  bucket.open_trips += num(row.open_trips);
}

function slotFor(index, plan) {
  if (index < plan.featured) return index;
  return plan.rest ? plan.featured : -1;
}

function openRow(row, mode) {
  if (!row) return;
  if (row.rest) {
    const find = document.getElementById("yard-find");
    const box = document.getElementById("yard-names");
    if (box) box.scrollIntoView({ behavior: "smooth", block: "nearest" });
    if (find) find.focus();
    return;
  }
  if (mode === "orders") {
    location.href = "/tickets/" + encodeURIComponent(row.id);
    return;
  }
  const url = new URL(location.href);
  url.searchParams.set("bp", row.bp);
  url.searchParams.delete("page");
  location.href = url.pathname + "?" + url.searchParams.toString();
}

function initYard(THREE, baseRoster, tail, mode, reduced) {
  let night = document.documentElement.getAttribute("data-theme") === "dark";
  const DRUM_H = 0.48;
  const DRUM_GAP = 0.03;
  const MAX_VISUAL = 8;
  const gap = 2.15;
  const colors = {
    returned: 0x1d6b45,
    still_out: 0x1f4f86,
    waiting: 0x3f7eb8,
  };

  let roster = sortRoster(baseRoster, currentSort);
  let plan = planScene(roster, tail, mode);

  const sums = { returned: 0, still_out: 0, waiting: 0 };
  plan.rows.forEach(function (row) {
    sums.returned += num(row.returned);
    sums.still_out += num(row.still_out);
    sums.waiting += num(row.waiting);
  });
  stage.querySelectorAll("[data-yard]").forEach(function (node) {
    node.textContent = qty(sums[node.getAttribute("data-yard")]);
  });

  const labels = document.getElementById("yard-labels");
  const tip = document.getElementById("yard-tip");
  const hud = document.getElementById("yard-hud");
  const tourBtn = document.getElementById("yard-tour");
  const explodeBtn = document.getElementById("yard-explode");
  const resetBtn = document.getElementById("yard-reset");

  const renderer = new THREE.WebGLRenderer({ canvas: canvas, antialias: true, alpha: true });
  renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 2));
  renderer.outputColorSpace = THREE.SRGBColorSpace;
  renderer.toneMapping = THREE.ACESFilmicToneMapping;
  renderer.toneMappingExposure = 1.1;

  const scene = new THREE.Scene();
  const camera = new THREE.PerspectiveCamera(34, 1, 0.1, 90);
  scene.add(new THREE.HemisphereLight(0xf8fbfe, 0xc5d3e2, 1.3));
  const sun = new THREE.DirectionalLight(0xffffff, 1.75);
  sun.position.set(7, 15, 9);
  scene.add(sun);
  const rim = new THREE.DirectionalLight(0xd7e6f6, 0.75);
  rim.position.set(-8, 6, -5);
  scene.add(rim);

  /* Shared geometries & textures (kept alive across rebuilds) */
  const bodyGeo = new THREE.CylinderGeometry(0.41, 0.425, DRUM_H, 32);
  const ribGeo = new THREE.TorusGeometry(0.422, 0.014, 10, 32);
  ribGeo.rotateX(Math.PI / 2);
  const lidGeo = new THREE.CylinderGeometry(0.405, 0.405, 0.05, 32);
  const bungGeo = new THREE.CylinderGeometry(0.065, 0.065, 0.022, 16);
  const plinthGeo = new THREE.CylinderGeometry(0.64, 0.72, 0.075, 32);
  const ringGeo = new THREE.RingGeometry(0.68, 0.78, 40);
  ringGeo.rotateX(-Math.PI / 2);
  const shadeGeo = new THREE.PlaneGeometry(1.75, 1.75);
  const shadowTex = shadowTexture(THREE);
  const shadeMat = new THREE.MeshBasicMaterial({ map: shadowTex, transparent: true, depthWrite: false });
  const bungMat = new THREE.MeshStandardMaterial({ color: 0x16324a, roughness: 0.4, metalness: 0.5 });
  const wraps = {
    returned: drumWrap(THREE, colors.returned),
    still_out: drumWrap(THREE, colors.still_out),
    waiting: drumWrap(THREE, colors.waiting),
  };

  const sharedGeos = new Set([bodyGeo, ribGeo, lidGeo, bungGeo, plinthGeo, ringGeo, shadeGeo]);
  const sharedMats = new Set([shadeMat, bungMat]);

  const root = new THREE.Group();
  scene.add(root);

  let columns = [];
  let stacks = [];
  let meshes = [];
  let labelNodes = [];
  let plinthMats = [];
  let floorMesh = null;
  let outerRing = null;

  const tallest = MAX_VISUAL * (DRUM_H + DRUM_GAP);
  let defaultRadius = 14;
  let radius = 14;
  let targetRadius = 14;
  let yaw = 0.06;
  let targetYaw = 0.06;
  let polar = 1.04;
  let targetPolar = 1.04;
  const look = new THREE.Vector3(0, 1.2, 0);
  const targetLook = new THREE.Vector3(0, 1.2, 0);

  let tourOn = !reduced;
  let exploded = false;
  let tourIndex = 0;
  let lastTourSwitch = performance.now();
  let started = performance.now();

  const raycaster = new THREE.Raycaster();
  const pointer = new THREE.Vector2();
  let hot = -1;
  let pinned = -1;
  let dragging = false;
  let moved = 0;
  let lastX = 0;
  let lastY = 0;
  let rafId = 0;
  let stageVisible = true;
  let disposed = false;

  function disposeRoot() {
    const matsToDispose = new Set();
    const geosToDispose = new Set();
    const texToDispose = new Set();
    root.traverse(function (obj) {
      if (obj.geometry && !sharedGeos.has(obj.geometry)) geosToDispose.add(obj.geometry);
      if (obj.material) {
        const list = Array.isArray(obj.material) ? obj.material : [obj.material];
        list.forEach(function (mat) {
          if (!sharedMats.has(mat)) {
            matsToDispose.add(mat);
            if (mat.map && mat.map !== shadowTex && mat.map !== wraps.returned && mat.map !== wraps.still_out && mat.map !== wraps.waiting) {
              texToDispose.add(mat.map);
            }
          }
        });
      }
    });
    while (root.children.length) root.remove(root.children[0]);
    geosToDispose.forEach(function (g) { g.dispose(); });
    matsToDispose.forEach(function (m) { m.dispose(); });
    texToDispose.forEach(function (t) { t.dispose(); });
    plinthMats = [];
    floorMesh = null;
    outerRing = null;
  }

  function buildColumns() {
    disposeRoot();
    if (labels) labels.replaceChildren();
    columns = [];
    stacks = [];
    meshes = [];
    labelNodes = [];

    const rows = plan.rows;
    const max = Math.max(1, Math.max.apply(null, rows.map(function (r) { return Math.max(1, metricFor(r, currentSort)); })));
    const mid = (rows.length - 1) / 2;

    rows.forEach(function (row, index) {
      const parts = visualParts(row, max, MAX_VISUAL, currentSort);
      const column = new THREE.Group();
      const along = index - mid;
      column.position.x = along * gap;
      column.position.z = -Math.pow(mid ? along / mid : 0, 2) * 0.78;
      column.userData = { index: index, baseX: column.position.x, baseZ: column.position.z };

      const stack = new THREE.Group();
      stack.scale.y = reduced ? 1 : 0.001;
      column.add(stack);

      let y = 0.09 + DRUM_H / 2;
      const drumItems = [];
      parts.forEach(function (part, partIdx) {
        if (!part.visual) return;
        const bodyMat = drumMaterial(THREE, colors[part.key], wraps[part.key]);
        const ribMat = new THREE.MeshStandardMaterial({ color: colors[part.key], roughness: 0.3, metalness: 0.45 });
        const lidMat = new THREE.MeshPhysicalMaterial({
          color: colors[part.key],
          roughness: 0.26,
          metalness: 0.36,
          clearcoat: 0.72,
          clearcoatRoughness: 0.18,
        });
        lidMat.color.lerp(new THREE.Color(0xffffff), 0.38);
        lidMat.emissive = new THREE.Color(colors[part.key]);
        lidMat.emissiveIntensity = 0;

        for (let n = 0; n < part.visual; n += 1) {
          const drum = makeDrum(THREE, bodyGeo, ribGeo, lidGeo, bungGeo, bodyMat, ribMat, lidMat, bungMat, part.key);
          const baseY = y;
          drum.position.y = baseY;
          drum.rotation.y = (index * 0.55 + n * 0.4) % (Math.PI * 2);
          drum.userData = {
            partKey: part.key,
            partIdx: partIdx,
            baseY: baseY,
            explodeY: baseY + partIdx * 0.36 + n * 0.05,
          };
          drum.traverse(function (obj) {
            if (obj.isMesh) {
              obj.userData.col = index;
              obj.userData.partKey = part.key;
            }
          });
          stack.add(drum);
          meshes.push(drum);
          drumItems.push(drum);
          y += DRUM_H + DRUM_GAP;
        }
      });
      stack.userData.drums = drumItems;

      const plinthMat = new THREE.MeshStandardMaterial({
        color: night ? 0x24303c : 0xf7fafc,
        roughness: 0.65,
        metalness: 0.08,
      });
      plinthMats.push(plinthMat);
      const plinth = new THREE.Mesh(plinthGeo, plinthMat);
      plinth.position.y = 0.038;
      plinth.userData.col = index;
      meshes.push(plinth);
      column.add(plinth);

      const hasPending = num(row.waiting) > 0 || num(row.still_out) > 0;
      const haloColor = num(row.waiting) > 0 ? 0xd97706 : (num(row.still_out) > 0 ? 0x2563eb : 0x1d6b45);
      const haloMat = new THREE.MeshBasicMaterial({
        color: haloColor,
        transparent: true,
        opacity: hasPending ? 0.28 : 0.12,
        side: THREE.DoubleSide,
      });
      const halo = new THREE.Mesh(ringGeo, haloMat);
      halo.position.y = 0.016;
      column.add(halo);
      column.userData.halo = halo;
      column.userData.hasPending = hasPending;

      const shade = new THREE.Mesh(shadeGeo, shadeMat);
      shade.rotation.x = -Math.PI / 2;
      shade.position.y = 0.01;
      column.add(shade);

      root.add(column);
      columns.push(column);
      stacks.push(stack);

      if (labels) {
        const count = document.createElement("button");
        count.type = "button";
        count.className = "yard-count" + (num(row.waiting) > 0 ? " is-wait" : (num(row.still_out) > 0 ? " is-out" : " is-ok"));
        const shownNum = metricFor(row, currentSort);
        const shortName = (row.name || "").replace(/^(บจก\.|บมจ\.|หจก\.)\s*/, "").slice(0, 14);
        count.innerHTML =
          "<b>" + qty(shownNum) + "</b>" +
          "<small>" + escapeHtml(row.rest ? row.name : shortName) + "</small>";
        count.addEventListener("click", function (ev) {
          ev.stopPropagation();
          pinColumn(index);
        });
        count.addEventListener("dblclick", function (ev) {
          ev.stopPropagation();
          openRow(row, mode);
        });
        labels.appendChild(count);

        labelNodes.push({
          count: count,
          stack: stack,
          baseTop: Math.max(DRUM_H, y - DRUM_GAP - DRUM_H / 2),
          nudge: -18,
        });
      }
    });

    const span = Math.max(4.4, (rows.length - 1) * gap * 0.58 + 2.6);
    floorMesh = new THREE.Mesh(
      new THREE.CircleGeometry(span, 64),
      new THREE.MeshStandardMaterial({ map: floorTexture(THREE, night), roughness: 0.95, metalness: 0.02 })
    );
    floorMesh.rotation.x = -Math.PI / 2;
    root.add(floorMesh);

    outerRing = new THREE.Mesh(
      new THREE.RingGeometry(span * 0.965, span, 64),
      new THREE.MeshBasicMaterial({ color: night ? 0x314152 : 0xd5e1ee, side: THREE.DoubleSide })
    );
    outerRing.rotation.x = -Math.PI / 2;
    outerRing.position.y = 0.004;
    root.add(outerRing);

    started = performance.now();
    resize();
    applyKeyFilter();
  }

  function applyTheme() {
    const nextNight = document.documentElement.getAttribute("data-theme") === "dark";
    if (nextNight === night) return;
    night = nextNight;
    plinthMats.forEach(function (mat) {
      mat.color.setHex(night ? 0x24303c : 0xf7fafc);
    });
    if (floorMesh && floorMesh.material) {
      const oldMap = floorMesh.material.map;
      floorMesh.material.map = floorTexture(THREE, night);
      floorMesh.material.needsUpdate = true;
      if (oldMap) oldMap.dispose();
    }
    if (outerRing && outerRing.material) {
      outerRing.material.color.setHex(night ? 0x314152 : 0xd5e1ee);
    }
    if (!rafId && !disposed) renderer.render(scene, camera);
  }

  window.addEventListener("drum:theme", applyTheme);
  if (window.MutationObserver) {
    new MutationObserver(applyTheme).observe(document.documentElement, {
      attributes: true,
      attributeFilter: ["data-theme"],
    });
  }

  function resize() {
    if (disposed) return;
    const width = stage.clientWidth || 640;
    const height = stage.clientHeight || 440;
    renderer.setSize(width, height, false);
    camera.aspect = width / Math.max(height, 1);
    camera.updateProjectionMatrix();
    const rows = plan.rows;
    const spanX = Math.max(2.8, (rows.length - 1) * gap + 2.6);
    const spanY = Math.max(2.4, tallest + 1.5);
    const vFov = (camera.fov * Math.PI) / 180;
    const hFov = 2 * Math.atan(Math.tan(vFov / 2) * Math.max(camera.aspect, 0.7));
    const distW = (spanX / 2) / (0.88 * Math.tan(hFov / 2));
    const distH = (spanY / 2) / (0.68 * Math.tan(vFov / 2));
    defaultRadius = Math.max(distW, distH);
    if (pinned < 0) {
      targetRadius = defaultRadius;
      targetLook.set(0, spanY * 0.32, 0);
    }
  }

  function paintColumn(index, active) {
    const column = columns[index];
    if (!column) return;
    column.traverse(function (obj) {
      if (!obj.userData || !obj.userData.glow || !obj.material || !obj.material.emissive) return;
      obj.material.emissiveIntensity = active ? 0.28 : 0;
    });
    if (labelNodes[index]) {
      labelNodes[index].count.classList.toggle("is-hot", active);
    }
  }

  function syncHighlights() {
    columns.forEach(function (_col, idx) {
      paintColumn(idx, idx === hot || idx === pinned);
    });
    markButtons(pinned >= 0 ? pinned : hot);
  }

  function setHot(index, showTip) {
    if (index !== hot) {
      hot = index;
      currentHot = index;
      syncHighlights();
    }
    if (!showTip || hot < 0 || pinned === hot) {
      if (tip) tip.hidden = true;
    }
  }

  function focusCameraOn(index) {
    const col = columns[index];
    if (!col) return;
    const stackH = labelNodes[index] ? labelNodes[index].baseTop : 1.5;
    targetLook.set(col.position.x * 0.65, Math.max(1.1, stackH * 0.55), col.position.z * 0.5);
    targetYaw = Math.atan2(col.position.x * 0.35, defaultRadius * 0.85);
    targetPolar = 0.98;
    targetRadius = Math.max(7.5, defaultRadius * 0.78);
  }

  function resetCamera() {
    pinned = -1;
    currentPinned = -1;
    if (hud) hud.hidden = true;
    const spanY = Math.max(2.4, tallest + 1.5);
    targetLook.set(0, spanY * 0.32, 0);
    targetYaw = 0.06;
    targetPolar = 1.04;
    targetRadius = defaultRadius;
    syncHighlights();
  }

  function pinColumn(index, fromTour) {
    if (index < 0 || index >= plan.rows.length) {
      resetCamera();
      return;
    }
    if (!fromTour) {
      setTour(false);
    }
    pinned = index;
    currentPinned = index;
    if (tip) tip.hidden = true;
    focusCameraOn(index);
    syncHighlights();
    renderHud(plan.rows[index], index);
  }

  function renderHud(row, index) {
    if (!hud || !row) return;
    const total = partQty(row);
    const pRet = total ? Math.round((num(row.returned) / total) * 100) : 0;
    const pOut = total ? Math.round((num(row.still_out) / total) * 100) : 0;
    const pWait = Math.max(0, 100 - pRet - pOut);

    let sub = "";
    if (row.rest) {
      sub = "รวมรายการลำดับถัดไปทั้งหมด";
    } else if (mode === "orders") {
      sub = [row.ticket_no, row.date_text, row.step_label].filter(Boolean).join(" · ");
    } else {
      sub = [
        row.bp && row.bp !== "unknown" ? "BP " + row.bp : "",
        row.province || "",
        row.trips ? row.trips + " เที่ยว" : "",
      ].filter(Boolean).join(" · ");
    }

    let actionsHtml = "";
    if (row.rest) {
      actionsHtml = '<button type="button" class="btn slim" data-hud-act="find">ค้นหารายการในกลุ่มนี้</button>';
    } else if (mode === "orders") {
      actionsHtml = '<a class="btn slim" href="/tickets/' + encodeURIComponent(row.id) + '">เปิดตั๋วงาน</a>';
    } else {
      const bpParam = encodeURIComponent(row.bp || "");
      actionsHtml =
        '<button type="button" class="btn slim" data-hud-act="drill">ดูกองถังรายเที่ยว</button>' +
        (row.bp && row.bp !== "unknown"
          ? '<a class="btn ghost slim" href="/stock/' + bpParam + '">เปิดการ์ดถัง</a>' +
            '<a class="btn ghost slim" href="/tickets?bp=' + bpParam + '">ดูตั๋ว (' + qty(row.trips || 0) + ")</a>"
          : "");
    }

    hud.innerHTML =
      '<div class="yard-hud-head">' +
        "<div>" +
          '<span class="yard-hud-rank">อันดับ #' + (index + 1) + "</span>" +
          "<h3>" + escapeHtml(row.name || "ไม่ระบุ") + "</h3>" +
          (sub ? "<p>" + escapeHtml(sub) + "</p>" : "") +
        "</div>" +
        '<button type="button" class="yard-hud-close" aria-label="ปิดรายละเอียด">✕</button>' +
      "</div>" +
      '<div class="yard-hud-bar" aria-hidden="true">' +
        '<i style="width:' + pRet + '%;background:#1d6b45"></i>' +
        '<i style="width:' + pOut + '%;background:#1f4f86"></i>' +
        '<i style="width:' + pWait + '%;background:#3f7eb8"></i>' +
      "</div>" +
      '<div class="yard-hud-metrics">' +
        "<div><span>ส่งรวม</span><b>" + qty(total) + "</b></div>" +
        '<div><span>รับคืน</span><b style="color:#1d6b45">' + qty(row.returned) + "</b><small>" + pRet + "%</small></div>" +
        '<div><span>อยู่ที่ลูกค้า</span><b style="color:#1f4f86">' + qty(row.still_out) + "</b><small>" + pOut + "%</small></div>" +
        '<div><span>รอกรอก</span><b style="color:#3f7eb8">' + qty(row.waiting) + "</b><small>" + pWait + "%</small></div>" +
      "</div>" +
      '<div class="yard-hud-actions">' + actionsHtml + "</div>";

    hud.hidden = false;
    const closeBtn = hud.querySelector(".yard-hud-close");
    if (closeBtn) {
      closeBtn.addEventListener("click", function () {
        setTour(false);
        resetCamera();
      });
    }
    const drillBtn = hud.querySelector('[data-hud-act="drill"]');
    if (drillBtn) {
      drillBtn.addEventListener("click", function () { openRow(row, mode); });
    }
    const findBtn = hud.querySelector('[data-hud-act="find"]');
    if (findBtn) {
      findBtn.addEventListener("click", function () { openRow(row, mode); });
    }
  }

  function setTour(on) {
    tourOn = Boolean(on);
    if (tourBtn) {
      tourBtn.classList.toggle("on", tourOn);
      tourBtn.textContent = tourOn ? "กำลังทัวร์" : "เล่นทัวร์";
    }
    if (tourOn) {
      lastTourSwitch = performance.now();
    }
  }

  function applyKeyFilter() {
    columns.forEach(function (col) {
      col.traverse(function (obj) {
        if (!obj.isMesh || !obj.userData.partKey || !obj.material) return;
        const match = !currentFilterKey || obj.userData.partKey === currentFilterKey;
        obj.material.transparent = !match;
        obj.material.opacity = match ? 1 : 0.18;
      });
    });
    document.querySelectorAll("#yard-key li[data-key]").forEach(function (li) {
      const k = li.getAttribute("data-key");
      const active = currentFilterKey === k;
      li.classList.toggle("is-on", active);
      li.classList.toggle("is-dim", Boolean(currentFilterKey && !active));
      li.setAttribute("aria-pressed", active ? "true" : "false");
    });
  }

  pointAt = function (index) {
    setHot(index, false);
  };
  selectSlot = function (index, row) {
    if (index >= 0 && index < plan.rows.length) {
      pinColumn(index, false);
    } else if (row) {
      openRow(row, mode);
    }
  };

  function pickAt(clientX, clientY) {
    const rect = canvas.getBoundingClientRect();
    if (!rect.width || !rect.height) return { col: -1, rect: rect };
    pointer.x = ((clientX - rect.left) / rect.width) * 2 - 1;
    pointer.y = -((clientY - rect.top) / rect.height) * 2 + 1;
    raycaster.setFromCamera(pointer, camera);
    const hits = raycaster.intersectObjects(meshes, true);
    const col = hits.length && hits[0].object.userData.col !== undefined ? hits[0].object.userData.col : -1;
    return { col: col, rect: rect };
  }

  function hover(event) {
    const hit = pickAt(event.clientX, event.clientY);
    setHot(hit.col, true);
    if (hot < 0 || hot === pinned || !tip) return;
    const row = plan.rows[hot];
    if (!row) return;
    tip.hidden = false;
    tip.innerHTML =
      "<strong>" + escapeHtml(row.name || "") + "</strong>" +
      "<span>รับคืน " + qty(row.returned) + " · อยู่ที่ลูกค้า " + qty(row.still_out) + " · รอกรอก " + qty(row.waiting) + "</span>" +
      "<small style='display:block;color:var(--blue);margin-top:2px;font-weight:600'>คลิกเพื่อดูการ์ด · ดับเบิลคลิกเพื่อเปิด</small>";
    const left = Math.min(event.clientX - hit.rect.left + 14, hit.rect.width - 220);
    const top = Math.min(event.clientY - hit.rect.top + 14, hit.rect.height - 84);
    tip.style.left = Math.max(8, left) + "px";
    tip.style.top = Math.max(8, top) + "px";
  }

  canvas.addEventListener("pointerdown", function (event) {
    setTour(false);
    dragging = true;
    moved = 0;
    lastX = event.clientX;
    lastY = event.clientY;
    stage.classList.add("is-drag");
    try { canvas.setPointerCapture(event.pointerId); } catch (_e) {}
  });

  canvas.addEventListener("pointermove", function (event) {
    if (dragging) {
      const dx = event.clientX - lastX;
      const dy = event.clientY - lastY;
      moved += Math.abs(dx) + Math.abs(dy);
      targetYaw -= dx * 0.008;
      targetPolar = Math.min(1.36, Math.max(0.52, targetPolar + dy * 0.005));
      lastX = event.clientX;
      lastY = event.clientY;
      return;
    }
    if (event.pointerType !== "touch") hover(event);
  });

  canvas.addEventListener("pointerup", function (event) {
    dragging = false;
    stage.classList.remove("is-drag");
    if (moved < 6) {
      const tapped = event.pointerType === "touch" ? pickAt(event.clientX, event.clientY).col : hot;
      if (tapped >= 0) {
        if (pinned === tapped) {
          openRow(plan.rows[tapped], mode);
        } else {
          pinColumn(tapped, false);
        }
      } else if (pinned >= 0) {
        resetCamera();
      }
    }
    if (event.pointerType !== "touch") hover(event);
  });

  canvas.addEventListener("pointercancel", function () {
    dragging = false;
    stage.classList.remove("is-drag");
    setHot(-1, false);
  });

  canvas.addEventListener("pointerleave", function () {
    dragging = false;
    stage.classList.remove("is-drag");
    setHot(-1, false);
  });

  canvas.addEventListener("wheel", function (event) {
    event.preventDefault();
    setTour(false);
    targetRadius = Math.min(24, Math.max(6.2, targetRadius + event.deltaY * 0.01));
  }, { passive: false });

  canvas.addEventListener("webglcontextlost", function (event) {
    event.preventDefault();
    stopLoop();
    showFallback();
  });

  document.querySelectorAll("[data-yard-mode]").forEach(function (btn) {
    btn.addEventListener("click", function () {
      const nextMode = btn.getAttribute("data-yard-mode") || "all";
      if (nextMode === currentSort) return;
      currentSort = nextMode;
      document.querySelectorAll("[data-yard-mode]").forEach(function (b) {
        b.classList.toggle("on", b.getAttribute("data-yard-mode") === currentSort);
      });
      if (nextMode in { waiting: 1, still_out: 1, returned: 1 }) {
        currentFilterKey = nextMode;
      } else {
        currentFilterKey = "";
      }
      pinned = -1;
      currentPinned = -1;
      if (hud) hud.hidden = true;
      roster = sortRoster(baseRoster, currentSort);
      plan = planScene(roster, tail, mode);
      buildColumns();
      bindRoster(roster, plan, mode);
    });
  });

  document.querySelectorAll("#yard-key li[data-key]").forEach(function (li) {
    function toggleKey() {
      const k = li.getAttribute("data-key") || "";
      currentFilterKey = currentFilterKey === k ? "" : k;
      applyKeyFilter();
    }
    li.addEventListener("click", toggleKey);
    li.addEventListener("keydown", function (event) {
      if (event.key === "Enter" || event.key === " ") {
        event.preventDefault();
        toggleKey();
      }
    });
  });

  if (tourBtn) {
    tourBtn.addEventListener("click", function () {
      setTour(!tourOn);
      if (tourOn && plan.rows.length) {
        tourIndex = (pinned >= 0 ? pinned : 0) % plan.rows.length;
        pinColumn(tourIndex, true);
      }
    });
  }

  if (explodeBtn) {
    explodeBtn.addEventListener("click", function () {
      exploded = !exploded;
      explodeBtn.classList.toggle("on", exploded);
      explodeBtn.textContent = exploded ? "รวมชั้น" : "แยกชั้น";
    });
  }

  if (resetBtn) {
    resetBtn.addEventListener("click", function () {
      setTour(false);
      exploded = false;
      if (explodeBtn) {
        explodeBtn.classList.remove("on");
        explodeBtn.textContent = "แยกชั้น";
      }
      currentFilterKey = "";
      applyKeyFilter();
      resetCamera();
    });
  }

  const crownPoint = new THREE.Vector3();
  const resizeObserver = new ResizeObserver(resize);
  resizeObserver.observe(stage);

  buildColumns();
  bindRoster(roster, plan, mode);
  setTour(tourOn);

  function shouldRun() {
    return !disposed && stageVisible && !document.hidden;
  }

  function startLoop() {
    if (!rafId && shouldRun()) {
      lastTourSwitch = performance.now();
      rafId = requestAnimationFrame(frame);
    }
  }

  function stopLoop() {
    if (rafId) {
      cancelAnimationFrame(rafId);
      rafId = 0;
    }
  }

  if (window.IntersectionObserver) {
    new IntersectionObserver(function (entries) {
      stageVisible = entries.some(function (entry) { return entry.isIntersecting; });
      if (stageVisible) startLoop();
      else stopLoop();
    }, { threshold: 0.02 }).observe(stage);
  }

  document.addEventListener("visibilitychange", function () {
    if (document.hidden) stopLoop();
    else startLoop();
  });

  window.addEventListener("pagehide", function () {
    disposed = true;
    stopLoop();
    resizeObserver.disconnect();
    disposeRoot();
    sharedGeos.forEach(function (g) { g.dispose(); });
    sharedMats.forEach(function (m) { m.dispose(); });
    shadowTex.dispose();
    Object.keys(wraps).forEach(function (k) { wraps[k].dispose(); });
    renderer.dispose();
  });

  function frame(now) {
    rafId = 0;
    if (!shouldRun()) return;

    if (tourOn && !dragging && plan.rows.length) {
      if (pinned < 0) {
        targetYaw = 0.06 + Math.sin(now * 0.00042) * 0.22;
      }
      if (now - lastTourSwitch > 4200) {
        lastTourSwitch = now;
        tourIndex = (tourIndex + 1) % plan.rows.length;
        pinColumn(tourIndex, true);
      }
    }

    yaw += (targetYaw - yaw) * 0.1;
    polar += (targetPolar - polar) * 0.1;
    radius += (targetRadius - radius) * 0.1;
    look.lerp(targetLook, 0.1);

    camera.position.set(
      look.x + Math.sin(polar) * Math.sin(yaw) * radius,
      Math.cos(polar) * radius,
      look.z + Math.sin(polar) * Math.cos(yaw) * radius
    );
    camera.lookAt(look);

    columns.forEach(function (column, index) {
      const delay = index * 65;
      const u = reduced ? 1 : Math.min(1, Math.max(0, (now - started - delay) / 620));
      const eased = 1 - Math.pow(1 - u, 3);
      const isFocus = index === hot || index === pinned;
      const lift = isFocus ? 0.16 : 0;
      const stack = stacks[index];
      stack.scale.y += (Math.max(eased, 0.001) - stack.scale.y) * 0.18;
      column.position.y += (lift - column.position.y) * 0.16;

      const drums = stack.userData.drums || [];
      let maxDrumY = DRUM_H;
      drums.forEach(function (drum) {
        const goalY = exploded ? drum.userData.explodeY : drum.userData.baseY;
        drum.position.y += (goalY - drum.position.y) * 0.16;
        if (isFocus && !reduced) {
          drum.rotation.y += 0.008;
        }
        if (drum.position.y > maxDrumY) maxDrumY = drum.position.y;
      });
      if (labelNodes[index]) {
        labelNodes[index].top = maxDrumY + DRUM_H * 0.45;
      }

      const halo = column.userData.halo;
      if (halo) {
        const pulse = column.userData.hasPending ? 1 + Math.sin(now * 0.004 + index) * 0.08 : 1;
        halo.scale.set(pulse, pulse, 1);
        halo.material.opacity = isFocus ? 0.65 : (column.userData.hasPending ? 0.28 + Math.sin(now * 0.004 + index) * 0.1 : 0.12);
      }
    });

    renderer.render(scene, camera);

    const width = stage.clientWidth;
    const height = stage.clientHeight;
    labelNodes.forEach(function (node) {
      crownPoint.set(0, node.top || node.baseTop, 0);
      node.stack.localToWorld(crownPoint);
      const crown = crownPoint.clone().project(camera);
      const visible = crown.z < 1;
      placeLabel(node.count, crown, width, height, node.nudge, visible);
      node.count.style.zIndex = String(Math.round((1 - crown.z) * 100));
    });

    rafId = requestAnimationFrame(frame);
  }
  startLoop();
}

function markButtons(index) {
  const nameRow = document.getElementById("yard-names");
  if (!nameRow) return;
  nameRow.querySelectorAll("button[data-slot]").forEach(function (button) {
    button.classList.toggle(
      "is-hot",
      index >= 0 && button.getAttribute("data-own") === "1" && Number(button.getAttribute("data-slot")) === index
    );
  });
}

function bindRoster(roster, plan, mode) {
  const nameRow = document.getElementById("yard-names");
  const find = document.getElementById("yard-find");
  const meta = document.getElementById("yard-roster-meta");
  if (!nameRow) return;
  const unit = mode === "orders" ? "เที่ยว" : "บริษัท";
  const total = plan.rest ? plan.featured + plan.rows[plan.featured].restCount : roster.length;

  rosterState = {
    roster: roster,
    plan: plan,
    mode: mode,
    unit: unit,
    total: total,
    query: find ? find.value : "",
    shown: PAGE,
  };

  function matches() {
    const text = (rosterState.query || "").trim().toLowerCase();
    if (!text) return rosterState.roster.map(function (row, index) { return { row: row, index: index }; });
    return rosterState.roster.reduce(function (found, row, index) {
      const hay = ((row.name || "") + " " + (row.bp || "") + " " + (row.province || "")).toLowerCase();
      if (hay.indexOf(text) >= 0) found.push({ row: row, index: index });
      return found;
    }, []);
  }

  function draw() {
    if (!rosterState) return;
    const found = matches();
    const slice = found.slice(0, rosterState.shown);
    nameRow.replaceChildren();
    slice.forEach(function (item) {
      const chip = document.createElement("button");
      chip.type = "button";
      const slot = slotFor(item.index, rosterState.plan);
      chip.setAttribute("data-slot", String(slot));
      if (item.index < rosterState.plan.featured) chip.setAttribute("data-own", "1");
      const mark = document.createElement("i");
      if (num(item.row.waiting) > 0) mark.style.background = "#3f7eb8";
      else if (num(item.row.still_out) > 0) mark.style.background = "#1f4f86";
      else mark.style.background = "#1d6b45";
      const label = document.createElement("span");
      label.textContent = item.row.name || "ไม่ระบุ";
      const badge = document.createElement("b");
      badge.textContent = qty(metricFor(item.row, currentSort));
      chip.append(mark, label, badge);
      chip.addEventListener("mouseenter", function () { pointAt(slot); });
      chip.addEventListener("mouseleave", function () { pointAt(-1); });
      chip.addEventListener("click", function () {
        if (item.index < rosterState.plan.featured) {
          selectSlot(slot, item.row);
        } else {
          openRow(item.row, rosterState.mode);
        }
      });
      chip.addEventListener("dblclick", function () { openRow(item.row, rosterState.mode); });
      nameRow.appendChild(chip);
    });
    if (!slice.length) {
      const empty = document.createElement("p");
      empty.className = "empty";
      empty.textContent = rosterState.mode === "orders" ? "ไม่พบเที่ยว" : "ไม่พบบริษัท";
      nameRow.appendChild(empty);
    } else if (slice.length < found.length) {
      const more = document.createElement("button");
      more.type = "button";
      more.className = "yard-more";
      more.textContent = "แสดงเพิ่ม " + qty(Math.min(PAGE, found.length - slice.length)) + " " + rosterState.unit;
      more.addEventListener("click", function () {
        rosterState.shown += PAGE;
        draw();
      });
      nameRow.appendChild(more);
    }
    if (meta) {
      if (rosterState.plan.rest) {
        meta.textContent = "แสดงบนแท่น 3D " + qty(rosterState.plan.featured) + " อันดับแรก จาก " + qty(rosterState.total) + " " + rosterState.unit + " (คลิกชื่อด้านล่างเพื่อเลือกดูหรือดับเบิลคลิกเพื่อเปิด)";
      } else {
        meta.textContent = "ทั้งหมด " + qty(rosterState.total) + " " + rosterState.unit + " (คลิกเพื่อดูสรุป · ดับเบิลคลิกเพื่อเจาะข้อมูล)";
      }
    }
    markButtons(currentPinned >= 0 ? currentPinned : currentHot);
  }

  rosterState.draw = draw;

  if (find && !find.dataset.bound) {
    find.dataset.bound = "1";
    find.addEventListener("input", function () {
      if (!rosterState) return;
      rosterState.query = find.value;
      rosterState.shown = PAGE;
      if (rosterState.draw) rosterState.draw();
    });
  }
  draw();
}

function placeLabel(node, projected, width, height, offset, visible) {
  node.style.opacity = visible ? "1" : "0";
  node.style.left = (projected.x * 0.5 + 0.5) * width + "px";
  node.style.top = (-projected.y * 0.5 + 0.5) * height + offset + "px";
}

function visualParts(row, max, slotsMax, sortKey) {
  const keys = ["returned", "still_out", "waiting"];
  const qtyParts = keys.map(function (key) { return num(row[key]); });
  const total = qtyParts.reduce(function (sum, value) { return sum + value; }, 0);
  const ref = sortKey && sortKey !== "all" ? Math.max(1, metricFor(row, sortKey)) : total;
  const slots = Math.max(1, Math.round((ref / Math.max(1, max)) * slotsMax));
  const raw = qtyParts.map(function (value) { return total ? (value / total) * slots : 0; });
  const base = raw.map(function (value) { return Math.floor(value); });
  let left = slots - base.reduce(function (sum, value) { return sum + value; }, 0);
  const order = raw.map(function (value, index) { return [value - Math.floor(value), index]; })
    .filter(function (item) { return qtyParts[item[1]] > 0; });
  order.sort(function (a, b) { return b[0] - a[0]; });
  if (order.length) {
    for (let n = 0; n < left; n += 1) base[order[n % order.length][1]] += 1;
  }
  return keys.map(function (key, index) {
    return { key: key, visual: qtyParts[index] > 0 ? base[index] : 0 };
  });
}

function drumMaterial(THREE, color, map) {
  return new THREE.MeshPhysicalMaterial({
    color: 0xffffff,
    map: map,
    roughness: 0.34,
    metalness: 0.25,
    clearcoat: 0.5,
    clearcoatRoughness: 0.24,
    emissive: color,
    emissiveIntensity: 0,
  });
}

function makeDrum(THREE, bodyGeo, ribGeo, lidGeo, bungGeo, bodyMat, ribMat, lidMat, bungMat, partKey) {
  const group = new THREE.Group();
  const body = new THREE.Mesh(bodyGeo, bodyMat);
  body.userData.glow = true;
  body.userData.partKey = partKey;

  const ribTop = new THREE.Mesh(ribGeo, ribMat);
  ribTop.position.y = 0.085;
  ribTop.userData.partKey = partKey;
  const ribBot = new THREE.Mesh(ribGeo, ribMat);
  ribBot.position.y = -0.085;
  ribBot.userData.partKey = partKey;

  const lid = new THREE.Mesh(lidGeo, lidMat);
  lid.position.y = 0.225;
  lid.userData.glow = true;
  lid.userData.partKey = partKey;

  const bung = new THREE.Mesh(bungGeo, bungMat);
  bung.position.y = 0.258;
  bung.position.x = 0.16;
  bung.userData.partKey = partKey;

  group.add(body, ribTop, ribBot, lid, bung);
  return group;
}

function drumWrap(THREE, hex) {
  const board = document.createElement("canvas");
  board.width = 256;
  board.height = 256;
  const ctx = board.getContext("2d");
  const base = new THREE.Color(hex);
  function tone(mix, target) {
    const next = base.clone().lerp(new THREE.Color(target), mix);
    return "#" + next.getHexString();
  }
  const wash = ctx.createLinearGradient(0, 0, 256, 0);
  wash.addColorStop(0, tone(0.45, 0x102033));
  wash.addColorStop(0.22, tone(0.08, 0xffffff));
  wash.addColorStop(0.4, tone(0.55, 0xffffff));
  wash.addColorStop(0.52, tone(0.12, 0xffffff));
  wash.addColorStop(1, tone(0.5, 0x102033));
  ctx.fillStyle = wash;
  ctx.fillRect(0, 0, 256, 256);
  ctx.fillStyle = "rgba(14, 32, 48, 0.72)";
  ctx.fillRect(0, 46, 256, 16);
  ctx.fillRect(0, 194, 256, 16);
  ctx.fillStyle = "rgba(255, 255, 255, 0.42)";
  ctx.fillRect(0, 46, 256, 3);
  ctx.fillRect(0, 194, 256, 3);
  const texture = new THREE.CanvasTexture(board);
  texture.colorSpace = THREE.SRGBColorSpace;
  texture.anisotropy = 8;
  return texture;
}

function floorTexture(THREE, dark) {
  const board = document.createElement("canvas");
  board.width = 512;
  board.height = 512;
  const ctx = board.getContext("2d");
  ctx.fillStyle = dark ? "#1a232d" : "#f4f7fb";
  ctx.fillRect(0, 0, 512, 512);
  ctx.strokeStyle = dark ? "rgba(142, 184, 232, 0.14)" : "rgba(31, 79, 134, 0.065)";
  ctx.lineWidth = 1;
  for (let line = 32; line < 512; line += 32) {
    ctx.beginPath();
    ctx.moveTo(line, 0);
    ctx.lineTo(line, 512);
    ctx.stroke();
    ctx.beginPath();
    ctx.moveTo(0, line);
    ctx.lineTo(512, line);
    ctx.stroke();
  }
  const fade = ctx.createRadialGradient(256, 256, 90, 256, 256, 255);
  fade.addColorStop(0, "rgba(255,255,255,0)");
  fade.addColorStop(1, dark ? "rgba(16, 22, 28, 0.92)" : "rgba(214, 226, 236, 0.92)");
  ctx.fillStyle = fade;
  ctx.fillRect(0, 0, 512, 512);
  const texture = new THREE.CanvasTexture(board);
  texture.colorSpace = THREE.SRGBColorSpace;
  return texture;
}

function shadowTexture(THREE) {
  const board = document.createElement("canvas");
  board.width = 128;
  board.height = 128;
  const ctx = board.getContext("2d");
  const paint = ctx.createRadialGradient(64, 64, 8, 64, 64, 60);
  paint.addColorStop(0, "rgba(22, 50, 74, 0.3)");
  paint.addColorStop(1, "rgba(22, 50, 74, 0)");
  ctx.fillStyle = paint;
  ctx.fillRect(0, 0, 128, 128);
  const texture = new THREE.CanvasTexture(board);
  texture.colorSpace = THREE.SRGBColorSpace;
  return texture;
}

function escapeHtml(str) {
  return String(str || "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}
