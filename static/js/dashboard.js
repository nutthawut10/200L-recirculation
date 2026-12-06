(function () {
  const holder = document.getElementById("chart-data");
  if (!holder || !window.Chart) return;
  const data = JSON.parse(holder.textContent);
  const dark = document.documentElement.getAttribute("data-theme") === "dark";
  const ink = dark ? "#e6edf3" : "#16324a";
  const muted = dark ? "#9aafc2" : "#5c7388";
  const grid = dark ? "rgba(232, 240, 248, 0.08)" : "rgba(18,72,130,.08)";
  Chart.defaults.font.family = '"IBM Plex Sans Thai", Tahoma, sans-serif';
  Chart.defaults.color = muted;
  Chart.defaults.animation.duration = window.matchMedia("(prefers-reduced-motion: reduce)").matches ? 0 : 700;
  if (window.ChartDataLabels) Chart.register(window.ChartDataLabels);

  const stackTotal = {
    id: "stackTotal",
    afterDatasetsDraw: function (chart) {
      if (chart.options.indexAxis !== "y") return;
      const ctx = chart.ctx;
      chart.data.labels.forEach(function (_label, index) {
        let sum = 0;
        let edge = null;
        chart.data.datasets.forEach(function (set, setIndex) {
          const meta = chart.getDatasetMeta(setIndex);
          if (meta.hidden) return;
          const value = Number(set.data[index]) || 0;
          if (!value) return;
          sum += value;
          edge = meta.data[index];
        });
        if (!edge || !sum) return;
        const pos = edge.getProps(["x", "y", "base"], true);
        ctx.save();
        ctx.fillStyle = ink;
        ctx.font = "600 12px " + Chart.defaults.font.family;
        ctx.textAlign = "left";
        ctx.textBaseline = "middle";
        ctx.fillText(sum.toLocaleString("th-TH"), Math.max(pos.x, pos.base) + 6, pos.y);
        ctx.restore();
      });
    },
  };

  const boxes = {
    trend: document.getElementById("chart-trend"),
    location: document.getElementById("chart-location"),
    bars: document.getElementById("chart-bars"),
    provinces: document.getElementById("chart-provinces"),
    families: document.getElementById("chart-families"),
    steps: document.getElementById("chart-steps"),
  };

  if (boxes.steps && data.steps && data.steps.some(function (row) { return row.here || row.qty; })) {
    new Chart(boxes.steps, {
      type: "bar",
      data: {
        labels: data.steps.map(function (row) { return row.label; }),
        datasets: [
          { label: "เที่ยวที่อยู่ขั้นนี้", data: data.steps.map(function (row) { return row.here; }), backgroundColor: "#1f4f86", borderRadius: 2 },
        ],
      },
      options: chartOptions({
        onClick: function (_evt, elements) {
          if (!elements.length) return;
          const step = data.steps[elements[0].index].step;
          const url = new URL(window.location.href);
          url.pathname = "/tickets";
          url.searchParams.set("step", step);
          url.searchParams.delete("page");
          window.location.href = url.pathname + "?" + url.searchParams.toString();
        },
      }),
    });
  }

  if (boxes.trend && data.trend.length) {
    new Chart(boxes.trend, {
      type: "bar",
      data: {
        labels: data.trend.map(function (row) { return row.date.slice(5); }),
        datasets: [
          { label: "ส่ง", data: data.trend.map(function (row) { return row.sent; }), backgroundColor: "#1f4f86", borderRadius: 2 },
          { label: "รับคืน", data: data.trend.map(function (row) { return row.returned; }), backgroundColor: "#1d6b45", borderRadius: 2 },
        ],
      },
      options: chartOptions({
        onClick: function (_evt, elements) {
          if (!elements.length) return;
          const day = data.trend[elements[0].index].date;
          go({ date_from: day, date_to: day });
        },
      }),
    });
  }

  const place = data.location || {};
  const locationValues = [place.still_out || 0, place.waiting || 0, place.returned || 0, place.full_reject || 0];
  if (boxes.location && locationValues.some(function (value) { return value > 0; })) {
    new Chart(boxes.location, {
      type: "doughnut",
      plugins: [{
        id: "centerNumber",
        afterDatasetsDraw: function (chart) {
          const meta = chart.getDatasetMeta(0);
          if (!meta || !meta.data.length) return;
          const arc = meta.data[0];
          const series = chart.data.datasets[0];
          const total = series && series.data ? series.data.reduce(function (sum, value, index) {
            if (!chart.getDataVisibility(index)) return sum;
            return sum + (Number(value) || 0);
          }, 0) : 0;
          const size = Math.max(18, Math.min(32, Math.round((arc.innerRadius || 48) * 0.5)));
          const ctx = chart.ctx;
          ctx.save();
          ctx.textAlign = "center";
          ctx.textBaseline = "middle";
          ctx.fillStyle = ink;
          ctx.font = "600 " + size + "px " + Chart.defaults.font.family;
          ctx.fillText(total.toLocaleString("th-TH"), arc.x, arc.y);
          ctx.restore();
        },
      }],
      data: {
        labels: ["อยู่ที่ลูกค้า", "รอกรอก", "รับกลับคลัง", "ตีคืนเต็มถัง"],
        datasets: [{
          data: locationValues,
          backgroundColor: ["#1f4f86", "#8eabc8", "#1d6b45", "#c4892a"],
          borderWidth: 0,
        }],
      },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        cutout: "68%",
        onHover: function (event, elements) {
          const canvas = event.native && event.native.target;
          if (canvas) canvas.style.cursor = elements.length ? "pointer" : "default";
        },
        onClick: function (_evt, elements) {
          if (!elements.length) return;
          go({ spot: ["still_out", "waiting", "returned", "reject"][elements[0].index] });
        },
        plugins: {
          legend: {
            position: "bottom",
            onClick: function (_event, item) {
              go({ spot: ["still_out", "waiting", "returned", "reject"][item.index] });
            },
            labels: {
              boxWidth: 10,
              usePointStyle: true,
              generateLabels: function (chart) {
                const set = chart.data.datasets[0] || { data: [], backgroundColor: [] };
                return chart.data.labels.map(function (label, index) {
                  const value = Number(set.data[index]) || 0;
                  return {
                    text: label + " " + value.toLocaleString("th-TH"),
                    fillStyle: set.backgroundColor[index],
                    strokeStyle: set.backgroundColor[index],
                    hidden: !chart.getDataVisibility(index),
                    index: index,
                    datasetIndex: 0,
                  };
                });
              },
            },
          },
          datalabels: {
            anchor: "center",
            align: "center",
            clamp: true,
            clip: false,
            color: function (ctx) {
              const colors = ctx.dataset && ctx.dataset.backgroundColor;
              const fill = colors && colors[ctx.dataIndex];
              return fill === "#8eabc8" ? ink : "#fff";
            },
            font: { size: 12, weight: "600" },
            display: function (ctx) {
              const series = ctx.dataset && ctx.dataset.data;
              if (!series) return false;
              const value = Number(series[ctx.dataIndex]) || 0;
              const total = series.reduce(function (sum, item) { return sum + (Number(item) || 0); }, 0);
              return value > 0 && total > 0 && value / total >= 0.07;
            },
            formatter: function (value, ctx) {
              const series = ctx.dataset && ctx.dataset.data;
              const n = Number(value) || 0;
              const total = series ? series.reduce(function (sum, item) { return sum + (Number(item) || 0); }, 0) : 0;
              const text = n.toLocaleString("th-TH");
              const name = ctx.chart && ctx.chart.data && ctx.chart.data.labels ? ctx.chart.data.labels[ctx.dataIndex] : "";
              if (name && total && n / total >= 0.16) return name + "\n" + text;
              return text;
            },
          },
        },
      },
    });
  }

  if (boxes.bars && data.bars.length) {
    new Chart(boxes.bars, {
      type: "bar",
      data: {
        labels: data.bars.map(function (row) { return short(row.name); }),
        datasets: dispositionSets(data.bars),
      },
      plugins: [stackTotal],
      options: stackOptions(function (evt, elements, chart) {
        const read = readHit(evt, elements, chart);
        if (!read.hit) return;
        const item = data.bars[read.hit.index];
        if (data.mode === "orders") {
          window.location.href = "/tickets/" + item.id;
          return;
        }
        const changes = { bp: item.bp };
        const spot = read.exact ? ["returned", "still_out", "waiting"][read.hit.datasetIndex] : "";
        if (spot) changes.spot = spot;
        go(changes);
      }, data.bars),
    });
  }

  if (boxes.provinces && data.provinces.length) {
    new Chart(boxes.provinces, {
      type: "bar",
      data: {
        labels: data.provinces.map(function (row) { return row.name; }),
        datasets: dispositionSets(data.provinces),
      },
      plugins: [stackTotal],
      options: stackOptions(function (evt, elements, chart) {
        const read = readHit(evt, elements, chart);
        if (!read.hit) return;
        const changes = { province: data.provinces[read.hit.index].name };
        const spot = read.exact ? ["returned", "still_out", "waiting"][read.hit.datasetIndex] : "";
        if (spot) changes.spot = spot;
        go(changes);
      }, data.provinces),
    });
  }

  if (boxes.families && data.families.length) {
    new Chart(boxes.families, {
      type: "bar",
      data: {
        labels: data.families.map(function (row) { return short(row.name); }),
        datasets: dispositionSets(data.families),
      },
      plugins: [stackTotal],
      options: stackOptions(function (evt, elements, chart) {
        const read = readHit(evt, elements, chart);
        if (!read.hit) return;
        const changes = { family: data.families[read.hit.index].name };
        const spot = read.exact ? ["returned", "still_out", "waiting"][read.hit.datasetIndex] : "";
        if (spot) changes.spot = spot;
        go(changes);
      }, data.families),
    });
  }

  function short(value) {
    const text = value || "";
    return text.length > 22 ? text.slice(0, 20) + "…" : text;
  }

  function readHit(evt, elements, chart) {
    if (chart && evt) {
      const exact = chart.getElementsAtEventForMode(evt, "nearest", { intersect: true }, false);
      if (exact.length) return { hit: exact[0], exact: true };
    }
    if (elements && elements.length) return { hit: elements[0], exact: false };
    return { hit: null, exact: false };
  }

  function go(changes) {
    const url = new URL(window.location.href);
    const same = Object.keys(changes).every(function (key) {
      return url.searchParams.get(key) === String(changes[key]);
    });
    Object.keys(changes).forEach(function (key) {
      if (same) url.searchParams.delete(key);
      else url.searchParams.set(key, changes[key]);
    });
    url.searchParams.delete("page");
    const query = url.searchParams.toString();
    window.location.href = url.pathname + (query ? "?" + query : "") + "#drill";
  }

  function dispositionSets(rows) {
    return [
      { label: "รับคืน", data: rows.map(function (row) { return Math.max(0, Number(row.returned) || 0); }), backgroundColor: "#1d6b45", borderRadius: 2, stack: "drums" },
      { label: "อยู่ที่ลูกค้า", data: rows.map(function (row) { return Math.max(0, Number(row.still_out) || 0); }), backgroundColor: "#1f4f86", borderRadius: 2, stack: "drums" },
      { label: "รอกรอก", data: rows.map(function (row) { return Math.max(0, Number(row.waiting) || 0); }), backgroundColor: "#8eabc8", borderRadius: 2, stack: "drums" },
    ];
  }

  function stackOptions(onClick, rows) {
    return chartOptions({
      indexAxis: "y",
      onClick: onClick,
      plugins: {
        datalabels: {
          anchor: "center",
          align: "center",
          clamp: true,
          clip: true,
          color: function (ctx) {
            return ctx.dataset.backgroundColor === "#8eabc8" ? "#16324a" : "#fff";
          },
          font: { size: 11, weight: "600" },
          display: function (ctx) {
            const series = ctx.dataset && ctx.dataset.data;
            const value = series ? Number(series[ctx.dataIndex]) || 0 : 0;
            if (!value || !ctx.chart || !ctx.chart.data) return false;
            const shared = ctx.chart.data.datasets.some(function (set, index) {
              return index !== ctx.datasetIndex && set && (Number(set.data[ctx.dataIndex]) || 0) > 0;
            });
            return shared ? "auto" : false;
          },
          formatter: function (value) {
            const n = Number(value) || 0;
            return n ? n.toLocaleString("th-TH") : "";
          },
        },
        tooltip: {
          callbacks: {
            title: function (items) {
              if (!items.length || !rows) return "";
              return rows[items[0].dataIndex].name || "";
            },
          },
        },
      },
      scales: {
        x: { stacked: true },
        y: { stacked: true, grid: { display: false } },
      },
    });
  }

  function chartOptions(extra) {
    extra = extra || {};
    const horizontal = extra.indexAxis === "y";
    const plugins = Object.assign({
      legend: { position: "bottom", labels: { boxWidth: 10, usePointStyle: true } },
      datalabels: {
        anchor: "end",
        align: horizontal ? "end" : "top",
        offset: 2,
        clamp: true,
        clip: false,
        color: ink,
        font: { size: 12, weight: "600" },
        formatter: function (value) {
          const n = Number(value) || 0;
          if (!n) return "";
          return n.toLocaleString("th-TH");
        },
      },
    }, extra.plugins || {});
    const scales = {
      x: Object.assign({ beginAtZero: true, grid: { display: false }, ticks: { color: muted } }, (extra.scales && extra.scales.x) || {}),
      y: Object.assign({ beginAtZero: true, grid: { color: grid }, ticks: { color: ink, precision: 0 } }, (extra.scales && extra.scales.y) || {}),
    };
    const merged = Object.assign({
      responsive: true,
      maintainAspectRatio: false,
      layout: { padding: horizontal ? { right: 42 } : { top: 22 } },
      interaction: { mode: horizontal ? "nearest" : "index", intersect: false, axis: horizontal ? "y" : "x" },
      onHover: function (event, elements) {
        const canvas = event.native && event.native.target;
        if (canvas) canvas.style.cursor = elements.length ? "pointer" : "default";
      },
    }, extra);
    merged.plugins = plugins;
    merged.scales = scales;
    return merged;
  }
})();
