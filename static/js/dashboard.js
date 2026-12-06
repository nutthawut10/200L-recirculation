(function () {
  var holder = document.getElementById("chart-data");
  if (!holder || !window.Chart) return;
  var data;
  try {
    data = JSON.parse(holder.textContent);
  } catch (_e) {
    return;
  }
  if (!data || typeof data !== "object") return;

  var FONT = '-apple-system, BlinkMacSystemFont, "SF Pro Text", "IBM Plex Sans Thai", Tahoma, sans-serif';
  var reduced = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  var charts = [];

  function palette() {
    var dark = document.documentElement.getAttribute("data-theme") === "dark";
    return dark
      ? {
          dark: true,
          ink: "#F2F2F7",
          muted: "#98989D",
          grid: "rgba(235, 235, 245, 0.10)",
          blue: "#0A84FF",
          green: "#30D158",
          sky: "#64D2FF",
          amber: "#FF9F0A",
          skyInk: "#0B1929",
          tipBg: "rgba(44, 44, 46, 0.96)",
          tipTitle: "#F2F2F7",
          tipBody: "#E5E5EA",
          tipBorder: "rgba(255, 255, 255, 0.14)",
        }
      : {
          dark: false,
          ink: "#1C1C1E",
          muted: "#6E6E73",
          grid: "rgba(60, 60, 67, 0.09)",
          blue: "#007AFF",
          green: "#248A3D",
          sky: "#5AC8FA",
          amber: "#FF9500",
          skyInk: "#102A43",
          tipBg: "rgba(28, 28, 30, 0.92)",
          tipTitle: "#FFFFFF",
          tipBody: "#F2F2F7",
          tipBorder: "rgba(255, 255, 255, 0.10)",
        };
  }

  var theme = palette();
  Chart.defaults.font.family = FONT;
  Chart.defaults.color = theme.muted;
  Chart.defaults.animation.duration = reduced ? 0 : 520;
  if (window.ChartDataLabels) Chart.register(window.ChartDataLabels);

  var stackTotal = {
    id: "stackTotal",
    afterDatasetsDraw: function (chart) {
      if (chart.options.indexAxis !== "y") return;
      var ctx = chart.ctx;
      var labels = chart.data.labels || [];
      labels.forEach(function (_label, index) {
        var sum = 0;
        var edge = null;
        chart.data.datasets.forEach(function (set, setIndex) {
          var meta = chart.getDatasetMeta(setIndex);
          if (meta.hidden) return;
          var value = Number(set.data[index]) || 0;
          if (!value) return;
          sum += value;
          edge = meta.data[index];
        });
        if (!edge || !sum) return;
        var pos = edge.getProps(["x", "y", "base"], true);
        ctx.save();
        ctx.fillStyle = theme.ink;
        ctx.font = "600 12px " + FONT;
        ctx.textAlign = "left";
        ctx.textBaseline = "middle";
        ctx.fillText(sum.toLocaleString("th-TH"), Math.max(pos.x, pos.base) + 6, pos.y);
        ctx.restore();
      });
    },
  };

  var boxes = {
    trend: document.getElementById("chart-trend"),
    location: document.getElementById("chart-location"),
    bars: document.getElementById("chart-bars"),
    provinces: document.getElementById("chart-provinces"),
    families: document.getElementById("chart-families"),
    steps: document.getElementById("chart-steps"),
  };

  function register(chart, recolor) {
    charts.push({ instance: chart, recolor: recolor });
    return chart;
  }

  var stepsRows = Array.isArray(data.steps) ? data.steps : [];
  if (boxes.steps && stepsRows.some(function (row) { return row.here || row.qty; })) {
    register(
      new Chart(boxes.steps, {
        type: "bar",
        data: {
          labels: stepsRows.map(function (row) { return row.label; }),
          datasets: [
            {
              label: "เที่ยวที่อยู่ขั้นนี้",
              data: stepsRows.map(function (row) { return row.here; }),
              backgroundColor: theme.blue,
              borderRadius: 6,
              borderSkipped: false,
              maxBarThickness: 36,
            },
          ],
        },
        options: chartOptions({
          onClick: function (_evt, elements) {
            if (!elements.length) return;
            var row = stepsRows[elements[0].index];
            if (!row) return;
            var url = new URL(window.location.href);
            url.pathname = "/tickets";
            url.searchParams.set("step", row.step);
            url.searchParams.delete("page");
            window.location.href = url.pathname + "?" + url.searchParams.toString();
          },
        }),
      }),
      function (c) { c.data.datasets[0].backgroundColor = theme.blue; }
    );
  }

  var trendRows = Array.isArray(data.trend) ? data.trend : [];
  if (boxes.trend && trendRows.length) {
    register(
      new Chart(boxes.trend, {
        type: "bar",
        data: {
          labels: trendRows.map(function (row) { return String(row.date || "").slice(5); }),
          datasets: [
            { label: "ส่ง", data: trendRows.map(function (row) { return row.sent; }), backgroundColor: theme.blue, borderRadius: 6, borderSkipped: false, maxBarThickness: 28 },
            { label: "รับคืน", data: trendRows.map(function (row) { return row.returned; }), backgroundColor: theme.green, borderRadius: 6, borderSkipped: false, maxBarThickness: 28 },
          ],
        },
        options: chartOptions({
          onClick: function (_evt, elements) {
            if (!elements.length) return;
            var row = trendRows[elements[0].index];
            if (!row || !row.date) return;
            go({ date_from: row.date, date_to: row.date });
          },
        }),
      }),
      function (c) {
        c.data.datasets[0].backgroundColor = theme.blue;
        c.data.datasets[1].backgroundColor = theme.green;
      }
    );
  }

  var place = data.location || {};
  var locationValues = [place.still_out || 0, place.waiting || 0, place.returned || 0, place.full_reject || 0];
  var locationSpots = ["still_out", "waiting", "returned", "reject"];
  if (boxes.location && locationValues.some(function (value) { return value > 0; })) {
    register(
      new Chart(boxes.location, {
        type: "doughnut",
        plugins: [{
          id: "centerNumber",
          afterDatasetsDraw: function (chart) {
            var meta = chart.getDatasetMeta(0);
            if (!meta || !meta.data.length) return;
            var arc = meta.data[0];
            var series = chart.data.datasets[0];
            var total = series && series.data ? series.data.reduce(function (sum, value, index) {
              if (!chart.getDataVisibility(index)) return sum;
              return sum + (Number(value) || 0);
            }, 0) : 0;
            var inner = arc.innerRadius || 48;
            var size = Math.max(18, Math.min(30, Math.round(inner * 0.48)));
            var ctx = chart.ctx;
            ctx.save();
            ctx.textAlign = "center";
            ctx.textBaseline = "middle";
            ctx.fillStyle = theme.ink;
            ctx.font = "700 " + size + "px " + FONT;
            var showSub = inner >= 44;
            ctx.fillText(total.toLocaleString("th-TH"), arc.x, showSub ? arc.y - 7 : arc.y);
            if (showSub) {
              ctx.fillStyle = theme.muted;
              ctx.font = "500 11px " + FONT;
              ctx.fillText("ถังรวม", arc.x, arc.y + Math.round(size * 0.56));
            }
            ctx.restore();
          },
        }],
        data: {
          labels: ["อยู่ที่ลูกค้า", "รอกรอก", "รับกลับคลัง", "ตีคืนเต็มถัง"],
          datasets: [{
            data: locationValues,
            backgroundColor: [theme.blue, theme.sky, theme.green, theme.amber],
            borderWidth: 0,
            hoverOffset: 6,
            borderRadius: 4,
          }],
        },
        options: {
          responsive: true,
          maintainAspectRatio: false,
          cutout: "68%",
          onHover: function (event, elements) {
            var canvas = event.native && event.native.target;
            if (canvas) canvas.style.cursor = elements.length ? "pointer" : "default";
          },
          onClick: function (_evt, elements) {
            if (!elements.length) return;
            var spot = locationSpots[elements[0].index];
            if (spot) go({ spot: spot });
          },
          plugins: {
            tooltip: tooltipStyle(),
            legend: {
              position: "bottom",
              onClick: function (_event, item) {
                var spot = locationSpots[item.index];
                if (spot) go({ spot: spot });
              },
              labels: {
                boxWidth: 10,
                padding: 14,
                usePointStyle: true,
                pointStyle: "circle",
                color: theme.ink,
                generateLabels: function (chart) {
                  var set = chart.data.datasets[0] || { data: [], backgroundColor: [] };
                  return chart.data.labels.map(function (label, index) {
                    var value = Number(set.data[index]) || 0;
                    return {
                      text: label + " " + value.toLocaleString("th-TH"),
                      fillStyle: set.backgroundColor[index],
                      strokeStyle: set.backgroundColor[index],
                      fontColor: theme.ink,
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
                return ctx.dataIndex === 1 ? theme.skyInk : "#FFFFFF";
              },
              font: { size: 12, weight: "600" },
              display: function (ctx) {
                var series = ctx.dataset && ctx.dataset.data;
                if (!series) return false;
                var value = Number(series[ctx.dataIndex]) || 0;
                var total = series.reduce(function (sum, item) { return sum + (Number(item) || 0); }, 0);
                return value > 0 && total > 0 && value / total >= 0.07;
              },
              formatter: function (value, ctx) {
                var series = ctx.dataset && ctx.dataset.data;
                var n = Number(value) || 0;
                var total = series ? series.reduce(function (sum, item) { return sum + (Number(item) || 0); }, 0) : 0;
                var text = n.toLocaleString("th-TH");
                var name = ctx.chart && ctx.chart.data && ctx.chart.data.labels ? ctx.chart.data.labels[ctx.dataIndex] : "";
                if (name && total && n / total >= 0.16) return name + "\n" + text;
                return text;
              },
            },
          },
        },
      }),
      function (c) {
        c.data.datasets[0].backgroundColor = [theme.blue, theme.sky, theme.green, theme.amber];
      }
    );
  }

  var barRows = Array.isArray(data.bars) ? data.bars : [];
  if (boxes.bars && barRows.length) {
    register(
      new Chart(boxes.bars, {
        type: "bar",
        data: {
          labels: barRows.map(function (row) { return short(row.name); }),
          datasets: dispositionSets(barRows),
        },
        plugins: [stackTotal],
        options: stackOptions(function (evt, elements, chart) {
          var read = readHit(evt, elements, chart);
          if (!read.hit) return;
          var item = barRows[read.hit.index];
          if (!item) return;
          if (data.mode === "orders") {
            window.location.href = "/tickets/" + encodeURIComponent(item.id);
            return;
          }
          var changes = { bp: item.bp };
          var spot = read.exact ? ["returned", "still_out", "waiting"][read.hit.datasetIndex] : "";
          if (spot) changes.spot = spot;
          go(changes);
        }, barRows),
      }),
      recolorDisposition
    );
  }

  var provinceRows = Array.isArray(data.provinces) ? data.provinces : [];
  if (boxes.provinces && provinceRows.length) {
    register(
      new Chart(boxes.provinces, {
        type: "bar",
        data: {
          labels: provinceRows.map(function (row) { return row.name; }),
          datasets: dispositionSets(provinceRows),
        },
        plugins: [stackTotal],
        options: stackOptions(function (evt, elements, chart) {
          var read = readHit(evt, elements, chart);
          if (!read.hit) return;
          var item = provinceRows[read.hit.index];
          if (!item) return;
          var changes = { province: item.name };
          var spot = read.exact ? ["returned", "still_out", "waiting"][read.hit.datasetIndex] : "";
          if (spot) changes.spot = spot;
          go(changes);
        }, provinceRows),
      }),
      recolorDisposition
    );
  }

  var familyRows = Array.isArray(data.families) ? data.families : [];
  if (boxes.families && familyRows.length) {
    register(
      new Chart(boxes.families, {
        type: "bar",
        data: {
          labels: familyRows.map(function (row) { return short(row.name); }),
          datasets: dispositionSets(familyRows),
        },
        plugins: [stackTotal],
        options: stackOptions(function (evt, elements, chart) {
          var read = readHit(evt, elements, chart);
          if (!read.hit) return;
          var item = familyRows[read.hit.index];
          if (!item) return;
          var changes = { family: item.name };
          var spot = read.exact ? ["returned", "still_out", "waiting"][read.hit.datasetIndex] : "";
          if (spot) changes.spot = spot;
          go(changes);
        }, familyRows),
      }),
      recolorDisposition
    );
  }

  function recolorDisposition(chart) {
    if (chart.data.datasets[0]) chart.data.datasets[0].backgroundColor = theme.green;
    if (chart.data.datasets[1]) chart.data.datasets[1].backgroundColor = theme.blue;
    if (chart.data.datasets[2]) chart.data.datasets[2].backgroundColor = theme.sky;
  }

  function applyThemeToCharts() {
    theme = palette();
    Chart.defaults.color = theme.muted;
    charts.forEach(function (entry) {
      var c = entry.instance;
      if (entry.recolor) entry.recolor(c);
      if (c.options.scales) {
        if (c.options.scales.x) {
          if (c.options.scales.x.ticks) c.options.scales.x.ticks.color = theme.muted;
          if (c.options.scales.x.grid && c.options.scales.x.grid.display !== false) c.options.scales.x.grid.color = theme.grid;
        }
        if (c.options.scales.y) {
          if (c.options.scales.y.ticks) c.options.scales.y.ticks.color = theme.ink;
          if (c.options.scales.y.grid && c.options.scales.y.grid.display !== false) c.options.scales.y.grid.color = theme.grid;
        }
      }
      if (c.options.plugins) {
        if (c.options.plugins.legend && c.options.plugins.legend.labels) {
          c.options.plugins.legend.labels.color = theme.ink;
        }
        if (c.options.plugins.tooltip) {
          c.options.plugins.tooltip.backgroundColor = theme.tipBg;
          c.options.plugins.tooltip.titleColor = theme.tipTitle;
          c.options.plugins.tooltip.bodyColor = theme.tipBody;
          c.options.plugins.tooltip.borderColor = theme.tipBorder;
        }
        if (c.options.plugins.datalabels && typeof c.options.plugins.datalabels.color !== "function") {
          c.options.plugins.datalabels.color = theme.ink;
        }
      }
      c.update("none");
    });
  }

  window.addEventListener("drum:theme", applyThemeToCharts);
  if (window.MutationObserver) {
    new MutationObserver(function () {
      var nowDark = document.documentElement.getAttribute("data-theme") === "dark";
      if (nowDark !== theme.dark) applyThemeToCharts();
    }).observe(document.documentElement, { attributes: true, attributeFilter: ["data-theme"] });
  }

  function short(value) {
    var text = value || "";
    return text.length > 22 ? text.slice(0, 20) + "…" : text;
  }

  function readHit(evt, elements, chart) {
    if (chart && evt) {
      var exact = chart.getElementsAtEventForMode(evt, "nearest", { intersect: true }, false);
      if (exact.length) return { hit: exact[0], exact: true };
    }
    if (elements && elements.length) return { hit: elements[0], exact: false };
    return { hit: null, exact: false };
  }

  function go(changes) {
    var url = new URL(window.location.href);
    var same = Object.keys(changes).every(function (key) {
      return url.searchParams.get(key) === String(changes[key]);
    });
    Object.keys(changes).forEach(function (key) {
      if (same) url.searchParams.delete(key);
      else url.searchParams.set(key, changes[key]);
    });
    url.searchParams.delete("page");
    var query = url.searchParams.toString();
    window.location.href = url.pathname + (query ? "?" + query : "") + "#drill";
  }

  function dispositionSets(rows) {
    return [
      { label: "รับคืน", data: rows.map(function (row) { return Math.max(0, Number(row.returned) || 0); }), backgroundColor: theme.green, borderRadius: 4, maxBarThickness: 26, stack: "drums" },
      { label: "อยู่ที่ลูกค้า", data: rows.map(function (row) { return Math.max(0, Number(row.still_out) || 0); }), backgroundColor: theme.blue, borderRadius: 4, maxBarThickness: 26, stack: "drums" },
      { label: "รอกรอก", data: rows.map(function (row) { return Math.max(0, Number(row.waiting) || 0); }), backgroundColor: theme.sky, borderRadius: 4, maxBarThickness: 26, stack: "drums" },
    ];
  }

  function tooltipStyle(extra) {
    return Object.assign({
      backgroundColor: theme.tipBg,
      titleColor: theme.tipTitle,
      bodyColor: theme.tipBody,
      borderColor: theme.tipBorder,
      borderWidth: 1,
      cornerRadius: 10,
      padding: 10,
      boxPadding: 5,
      usePointStyle: true,
      titleFont: { family: FONT, size: 13, weight: "600" },
      bodyFont: { family: FONT, size: 12, weight: "500" },
      callbacks: {
        label: function (ctx) {
          var val = Number(ctx.parsed && (typeof ctx.parsed === "object" ? (ctx.chart.options.indexAxis === "y" ? ctx.parsed.x : ctx.parsed.y) : ctx.parsed)) || 0;
          return " " + (ctx.dataset.label || ctx.label || "") + ": " + val.toLocaleString("th-TH");
        },
      },
    }, extra || {});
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
            return ctx.datasetIndex === 2 ? theme.skyInk : "#FFFFFF";
          },
          font: { size: 11, weight: "600" },
          display: function (ctx) {
            var series = ctx.dataset && ctx.dataset.data;
            var value = series ? Number(series[ctx.dataIndex]) || 0 : 0;
            if (!value || !ctx.chart || !ctx.chart.data) return false;
            var shared = ctx.chart.data.datasets.some(function (set, index) {
              return index !== ctx.datasetIndex && set && (Number(set.data[ctx.dataIndex]) || 0) > 0;
            });
            return shared ? "auto" : false;
          },
          formatter: function (value) {
            var n = Number(value) || 0;
            return n ? n.toLocaleString("th-TH") : "";
          },
        },
        tooltip: tooltipStyle({
          callbacks: {
            title: function (items) {
              if (!items.length || !rows || !rows[items[0].dataIndex]) return "";
              return rows[items[0].dataIndex].name || "";
            },
            label: function (ctx) {
              var val = Number(ctx.parsed && ctx.parsed.x) || 0;
              return " " + ctx.dataset.label + ": " + val.toLocaleString("th-TH") + " ถัง";
            },
          },
        }),
      },
      scales: {
        x: { stacked: true, grid: { color: theme.grid }, border: { display: false } },
        y: { stacked: true, grid: { display: false }, border: { display: false } },
      },
    });
  }

  function chartOptions(extra) {
    extra = extra || {};
    var horizontal = extra.indexAxis === "y";
    var plugins = Object.assign({
      tooltip: tooltipStyle(),
      legend: {
        position: "bottom",
        labels: { boxWidth: 10, padding: 14, usePointStyle: true, pointStyle: "circle", color: theme.ink },
      },
      datalabels: {
        anchor: "end",
        align: horizontal ? "end" : "top",
        offset: 2,
        clamp: true,
        clip: false,
        color: theme.ink,
        font: { size: 12, weight: "600" },
        formatter: function (value) {
          var n = Number(value) || 0;
          return n ? n.toLocaleString("th-TH") : "";
        },
      },
    }, extra.plugins || {});
    var scales = {
      x: Object.assign({ beginAtZero: true, border: { display: false }, grid: { display: false }, ticks: { color: theme.muted } }, (extra.scales && extra.scales.x) || {}),
      y: Object.assign({ beginAtZero: true, border: { display: false }, grid: { color: theme.grid }, ticks: { color: theme.ink, precision: 0 } }, (extra.scales && extra.scales.y) || {}),
    };
    var merged = Object.assign({
      responsive: true,
      maintainAspectRatio: false,
      layout: { padding: horizontal ? { right: 44 } : { top: 24 } },
      interaction: { mode: horizontal ? "nearest" : "index", intersect: false, axis: horizontal ? "y" : "x" },
      onHover: function (event, elements) {
        var canvas = event.native && event.native.target;
        if (canvas) canvas.style.cursor = elements.length ? "pointer" : "default";
      },
    }, extra);
    merged.plugins = plugins;
    merged.scales = scales;
    return merged;
  }
})();
