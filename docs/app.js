(function () {
  "use strict";

  const DATA = window.ENERGIA_DATA;
  if (!DATA) return;

  const COLORS = {
    navy: "#0f2942",
    blue: "#1d63b8",
    teal: "#0d9488",
    amber: "#d97706",
    coral: "#dc2626",
    slate600: "#475569",
    slate500: "#64748b",
    slate200: "#e2e8f0",
  };

  Chart.defaults.font.family = "'Inter', -apple-system, BlinkMacSystemFont, sans-serif";
  Chart.defaults.color = "#475569";

  // State
  const state = {
    dayType: "All",
    week: "All",
    showForecast: true,
    selectedDate: "2026-07-22",
    curveMode: "both",
    eveShift: 30,
    lateShift: 60,
    flatRate: 0.28,
    touNight: 0.16,
    nbBoost: 0.09,
    vatPct: 9.0,
  };

  const charts = {};

  function fmtEur(v) {
    return "€" + Number(v).toLocaleString("en-IE", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
  }

  function fmtShortDate(iso) {
    const d = new Date(iso + "T00:00:00");
    return d.toLocaleDateString("en-GB", { day: "2-digit", month: "short" });
  }

  // Reference line plugin drawn BEFORE datasets so hover tooltips always sit on top
  const referenceLinePlugin = {
    id: "referenceLinePlugin",
    beforeDatasetsDraw(chart) {
      const cfg = chart.options.plugins.referenceLines;
      if (!cfg || !cfg.lines) return;
      const { ctx, chartArea, scales } = chart;
      if (!chartArea) return;
      ctx.save();
      cfg.lines.forEach((line) => {
        if (line.axis === "y" && scales.y) {
          const yPos = scales.y.getPixelForValue(line.value);
          if (yPos < chartArea.top || yPos > chartArea.bottom) return;
          ctx.beginPath();
          ctx.setLineDash(line.dash || [5, 4]);
          ctx.strokeStyle = line.color || COLORS.slate500;
          ctx.lineWidth = line.width || 1.2;
          ctx.moveTo(chartArea.left, yPos);
          ctx.lineTo(chartArea.right, yPos);
          ctx.stroke();
          if (line.label) {
            ctx.setLineDash([]);
            ctx.font = "600 10px 'JetBrains Mono', monospace";
            const textW = ctx.measureText(line.label).width;
            const padX = 5;
            const boxX = chartArea.left + 8;
            const boxY = yPos - 15;
            ctx.fillStyle = "rgba(255, 255, 255, 0.92)";
            ctx.fillRect(boxX - padX, boxY, textW + padX * 2, 14);
            ctx.fillStyle = line.color || COLORS.slate600;
            ctx.textAlign = "left";
            ctx.fillText(line.label, boxX, yPos - 4);
          }
        } else if (line.axis === "x" && scales.x) {
          const xPos = scales.x.getPixelForValue(line.value);
          if (xPos < chartArea.left || xPos > chartArea.right) return;
          ctx.beginPath();
          ctx.setLineDash(line.dash || [5, 4]);
          ctx.strokeStyle = line.color || COLORS.navy;
          ctx.lineWidth = line.width || 1.3;
          ctx.moveTo(xPos, chartArea.top);
          ctx.lineTo(xPos, chartArea.bottom);
          ctx.stroke();
        }
      });
      ctx.restore();
    },
  };

  // Shaded vertical band plugin drawn BEFORE datasets
  const shadedBandsPlugin = {
    id: "shadedBandsPlugin",
    beforeDatasetsDraw(chart) {
      const cfg = chart.options.plugins.shadedBands;
      if (!cfg || !cfg.bands) return;
      const { ctx, chartArea, scales } = chart;
      if (!chartArea || !scales.x) return;
      ctx.save();
      cfg.bands.forEach((b) => {
        const x1 = scales.x.getPixelForValue(b.from);
        const x2 = scales.x.getPixelForValue(b.to);
        const left = Math.max(chartArea.left, Math.min(x1, x2));
        const right = Math.min(chartArea.right, Math.max(x1, x2));
        if (right <= left) return;
        ctx.fillStyle = b.color;
        ctx.fillRect(left, chartArea.top, right - left, chartArea.bottom - chartArea.top);
      });
      ctx.restore();
    },
  };

  Chart.register(referenceLinePlugin, shadedBandsPlugin);

  // =========================================================================
  // TAB SWITCHING
  // =========================================================================
  document.querySelectorAll(".tab-btn").forEach((btn) => {
    btn.addEventListener("click", () => {
      const target = btn.dataset.tab;
      document.querySelectorAll(".tab-btn").forEach((b) => {
        b.classList.toggle("active", b === btn);
        b.setAttribute("aria-selected", b === btn ? "true" : "false");
      });
      document.querySelectorAll(".tab-panel").forEach((p) => {
        p.classList.toggle("active", p.id === "tab-" + target);
      });
      Object.values(charts).forEach((ch) => ch && ch.resize());
    });
  });

  // =========================================================================
  // TAB 1: DAILY USAGE, ANOMALIES & DAY INSPECTOR
  // =========================================================================
  function getFilteredDaily() {
    return DATA.daily.filter((d) => {
      if (state.dayType !== "All" && d.day_type !== state.dayType) return false;
      if (state.week !== "All" && d.week_label !== state.week) return false;
      return true;
    });
  }

  function updateTab1KPIs(filtered) {
    const n = filtered.length;
    const sumKwh = filtered.reduce((acc, r) => acc + r.total_kwh, 0);
    // Compute exact unrounded period bill to avoid daily 2-decimal rounding drift
    const sumBill =
      (sumKwh * DATA.meta.flat_unit_rate + n * DATA.meta.flat_standing_charge) *
      (1 + DATA.meta.vat_rate);
    const avgKwh = n ? sumKwh / n : 0;
    const avgBill = n ? sumBill / n : 0;
    const isFull = state.dayType === "All" && state.week === "All";

    document.getElementById("kpi-total-kwh").textContent = sumKwh.toFixed(1) + " kWh";
    document.getElementById("kpi-days-sub").textContent =
      n + " complete days (" + (n * 48).toLocaleString() + " slots)";
    document.getElementById("kpi-total-bill").textContent = fmtEur(sumBill);
    document.getElementById("kpi-bill-sub").textContent = isFull
      ? "+€13.19 recovered from 2-day cutoff bug"
      : "Filtered slice (" + state.dayType + ", " + state.week + ")";
    document.getElementById("kpi-avg-kwh").textContent = avgKwh.toFixed(2) + " kWh";
    document.getElementById("kpi-avg-bill").textContent =
      fmtEur(avgBill) + "/day avg · σ = " + DATA.meta.sd_daily_kwh.toFixed(2) + " kWh";
  }

  function renderDailyChart() {
    const filtered = getFilteredDaily();
    updateTab1KPIs(filtered);

    const includeFc = state.showForecast && state.dayType === "All" && state.week === "All";
    const actualDates = filtered.map((d) => d.reading_date);
    const labels = includeFc
      ? actualDates.concat(DATA.forecast_30d.map((f) => f.forecast_date))
      : actualDates;

    const actualValues = labels.map((iso, i) => (i < filtered.length ? filtered[i].total_kwh : null));
    const pointColors = labels.map((iso, i) => {
      if (i >= filtered.length) return "transparent";
      const st = filtered[i].anomaly_status;
      if (st === "High Spike") return COLORS.coral;
      if (st === "Low Dip") return COLORS.blue;
      if (filtered[i].reading_date > "2026-07-24") return COLORS.amber;
      return COLORS.navy;
    });
    const pointRadii = labels.map((iso, i) => {
      if (i >= filtered.length) return 0;
      const st = filtered[i].anomaly_status;
      return st !== "Normal" ? 6 : 3.8;
    });

    const datasets = [
      {
        label: "Actual Daily kWh",
        data: actualValues,
        borderColor: COLORS.navy,
        backgroundColor: "rgba(15, 41, 66, 0.08)",
        borderWidth: 2.3,
        pointBackgroundColor: pointColors,
        pointBorderColor: "#ffffff",
        pointBorderWidth: 1.3,
        pointRadius: pointRadii,
        pointHoverRadius: 7,
        tension: 0.14,
      },
    ];

    if (includeFc) {
      const fcOffset = filtered.length;
      const fcValues = labels.map((iso, i) => {
        if (i === fcOffset - 1) return filtered[fcOffset - 1].total_kwh;
        if (i >= fcOffset) return DATA.forecast_30d[i - fcOffset].predicted_kwh;
        return null;
      });
      const piUpper = labels.map((iso, i) =>
        i >= fcOffset ? DATA.forecast_30d[i - fcOffset].pi95_upper_kwh : null
      );
      const piLower = labels.map((iso, i) =>
        i >= fcOffset ? DATA.forecast_30d[i - fcOffset].pi95_lower_kwh : null
      );

      datasets.push(
        {
          label: "95% PI Upper",
          data: piUpper,
          borderColor: "transparent",
          backgroundColor: "rgba(13, 148, 136, 0.13)",
          pointRadius: 0,
          fill: "+1",
          tension: 0.14,
        },
        {
          label: "95% PI Lower",
          data: piLower,
          borderColor: "transparent",
          backgroundColor: "transparent",
          pointRadius: 0,
          fill: false,
          tension: 0.14,
        },
        {
          label: "30-Day DOW Forecast",
          data: fcValues,
          borderColor: COLORS.teal,
          borderDash: [6, 4],
          borderWidth: 2.2,
          pointRadius: 0,
          pointHoverRadius: 5,
          tension: 0.14,
        }
      );
    }

    const meanKwh = DATA.meta.mean_daily_kwh;
    const sdKwh = DATA.meta.sd_daily_kwh;
    const upper = +(meanKwh + 1.96 * sdKwh).toFixed(2);
    const lower = +(meanKwh - 1.96 * sdKwh).toFixed(2);

    const ctx = document.getElementById("chart-daily-series").getContext("2d");
    if (charts.daily) charts.daily.destroy();
    charts.daily = new Chart(ctx, {
      type: "line",
      data: {
        labels: labels.map(fmtShortDate),
        datasets,
      },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        interaction: { mode: "index", intersect: false },
        onClick(evt, elements) {
          if (!elements.length) return;
          const idx = elements[0].index;
          if (idx < filtered.length) {
            state.selectedDate = filtered[idx].reading_date;
            document.getElementById("date-inspector-select").value = state.selectedDate;
            renderDayInspector();
          }
        },
        plugins: {
          legend: {
            position: "bottom",
            labels: {
              usePointStyle: true,
              boxWidth: 10,
              padding: 16,
              filter: (item) => !item.text.startsWith("95% PI"),
            },
          },
          tooltip: {
            backgroundColor: "#0f172a",
            padding: 10,
            callbacks: {
              title(items) {
                const idx = items[0].dataIndex;
                const iso = labels[idx];
                if (idx < filtered.length) {
                  const row = filtered[idx];
                  return iso + " (" + row.day_of_week + " · " + row.anomaly_status + ")";
                }
                const fRow = DATA.forecast_30d[idx - filtered.length];
                return iso + " (" + fRow.day_of_week + " · Forecast)";
              },
              label(ctxItem) {
                if (ctxItem.dataset.label.startsWith("95% PI")) return null;
                const idx = ctxItem.dataIndex;
                const val = ctxItem.parsed.y;
                if (val == null) return null;
                if (idx < filtered.length && ctxItem.datasetIndex === 0) {
                  const row = filtered[idx];
                  return (
                    "Actual: " +
                    val.toFixed(2) +
                    " kWh | " +
                    fmtEur(row.total_daily_bill_eur) +
                    " (z = " +
                    (row.z_score >= 0 ? "+" : "") +
                    row.z_score.toFixed(2) +
                    "σ)"
                  );
                }
                if (idx >= filtered.length && ctxItem.dataset.label === "30-Day DOW Forecast") {
                  const fRow = DATA.forecast_30d[idx - filtered.length];
                  return "Forecast: " + val.toFixed(2) + " kWh | " + fmtEur(fRow.predicted_bill_eur);
                }
                return null;
              },
            },
          },
          referenceLines: {
            lines: [
              { axis: "y", value: upper, color: COLORS.coral, dash: [3, 3], label: "+1.96σ (" + upper + ")" },
              { axis: "y", value: meanKwh, color: COLORS.slate500, dash: [5, 4], label: "Mean (" + meanKwh + ")" },
              { axis: "y", value: lower, color: COLORS.blue, dash: [3, 3], label: "-1.96σ (" + lower + ")" },
            ],
          },
        },
        scales: {
          x: {
            grid: { display: false },
            ticks: { maxTicksLimit: 10, font: { size: 11 } },
          },
          y: {
            min: 8,
            max: 24,
            title: { display: true, text: "Daily Usage (kWh)", font: { weight: "600", size: 11 } },
            grid: { color: "#eef2f6" },
          },
        },
      },
    });
  }

  // Compute 48-slot average curve once for the Day Inspector overlay
  const slotLabels48 = [];
  for (let i = 0; i < 48; i++) {
    const hh = String(Math.floor(i / 2)).padStart(2, "0");
    const mm = i % 2 === 0 ? "00" : "30";
    slotLabels48.push(hh + ":" + mm);
  }
  const avg48Curve = slotLabels48.map((_, idx) => {
    const dates = Object.keys(DATA.day_profiles);
    const total = dates.reduce((acc, d) => acc + DATA.day_profiles[d][idx], 0);
    return +(total / dates.length).toFixed(3);
  });

  function populateDateInspector() {
    const sel = document.getElementById("date-inspector-select");
    DATA.daily.forEach((d) => {
      const opt = document.createElement("option");
      opt.value = d.reading_date;
      let suffix = "";
      if (d.anomaly_status === "High Spike") suffix = " — High Spike (+2.08σ)";
      else if (d.anomaly_status === "Low Dip") suffix = " — Low Dip (-2.24σ)";
      else if (d.reading_date > "2026-07-24") suffix = " — Recovered Day";
      opt.textContent = d.reading_date + " (" + d.day_of_week.slice(0, 3) + ")" + suffix;
      if (d.reading_date === state.selectedDate) opt.selected = true;
      sel.appendChild(opt);
    });
    sel.addEventListener("change", () => {
      state.selectedDate = sel.value;
      renderDayInspector();
    });
  }

  function renderDayInspector() {
    const row = DATA.daily.find((d) => d.reading_date === state.selectedDate) || DATA.daily[0];
    const slots = DATA.day_profiles[row.reading_date];
    const maxVal = Math.max(...slots);
    const maxSlot = slotLabels48[slots.indexOf(maxVal)];

    const badgeClass =
      row.anomaly_status === "High Spike"
        ? "coral"
        : row.anomaly_status === "Low Dip"
        ? "blue"
        : "slate";

    document.getElementById("inspector-meta").innerHTML =
      '<span>Total: <strong>' +
      row.total_kwh.toFixed(2) +
      " kWh</strong></span>" +
      '<span>Bill: <strong>' +
      fmtEur(row.total_daily_bill_eur) +
      "</strong></span>" +
      '<span>Peak 30m: <strong>' +
      maxVal.toFixed(2) +
      " kWh (" +
      maxSlot +
      ")</strong></span>" +
      '<span class="badge ' +
      badgeClass +
      '">' +
      row.anomaly_status +
      " (" +
      (row.z_score >= 0 ? "+" : "") +
      row.z_score.toFixed(2) +
      "σ)</span>";

    const ctx = document.getElementById("chart-day-inspector").getContext("2d");
    if (charts.inspector) charts.inspector.destroy();
    const barColor =
      row.anomaly_status === "High Spike"
        ? "rgba(220, 38, 38, 0.72)"
        : row.anomaly_status === "Low Dip"
        ? "rgba(29, 99, 184, 0.72)"
        : "rgba(15, 41, 66, 0.72)";
    charts.inspector = new Chart(ctx, {
      type: "bar",
      data: {
        labels: slotLabels48,
        datasets: [
          {
            type: "bar",
            label: row.reading_date + " Actual",
            data: slots,
            backgroundColor: barColor,
            borderRadius: 2,
            barPercentage: 0.9,
            categoryPercentage: 0.92,
            order: 2,
          },
          {
            type: "line",
            label: "33-Day Average",
            data: avg48Curve,
            borderColor: COLORS.teal,
            borderDash: [4, 3],
            borderWidth: 2,
            pointRadius: 0,
            fill: false,
            tension: 0.15,
            order: 1,
          },
        ],
      },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        interaction: { mode: "index", intersect: false },
        plugins: {
          legend: { position: "bottom", labels: { boxWidth: 10, padding: 16, usePointStyle: true } },
        },
        scales: {
          x: {
            grid: { display: false },
            ticks: { maxTicksLimit: 9, font: { size: 10 } },
          },
          y: {
            min: 0,
            max: 2.5,
            ticks: { stepSize: 0.5 },
            title: { display: true, text: "kWh / 30 min", font: { size: 10, weight: "600" } },
            grid: { color: "#eef2f6" },
          },
        },
      },
    });
  }

  // Wire Tab 1 slicers
  document.querySelectorAll("[data-daytype]").forEach((btn) => {
    btn.addEventListener("click", () => {
      state.dayType = btn.dataset.daytype;
      document.querySelectorAll("[data-daytype]").forEach((b) => b.classList.toggle("active", b === btn));
      renderDailyChart();
    });
  });

  document.getElementById("week-filter").addEventListener("change", (e) => {
    state.week = e.target.value;
    renderDailyChart();
  });

  document.getElementById("toggle-forecast").addEventListener("change", (e) => {
    state.showForecast = e.target.checked;
    renderDailyChart();
  });

  // =========================================================================
  // TAB 2: 24x7 HEATMAP, HOURLY CURVE & 7-DAY BACKTEST
  // =========================================================================
  function heatColor(val) {
    // Interpolate light cream -> soft teal -> medium blue -> deep navy
    const t = Math.max(0, Math.min(1, (val - 0.05) / 1.35));
    if (t < 0.35) {
      const k = t / 0.35;
      return `rgb(${Math.round(244 - 66 * k)}, ${Math.round(249 - 18 * k)}, ${Math.round(238 - 18 * k)})`;
    }
    if (t < 0.7) {
      const k = (t - 0.35) / 0.35;
      return `rgb(${Math.round(178 - 137 * k)}, ${Math.round(231 - 95 * k)}, ${Math.round(220 - 44 * k)})`;
    }
    const k = (t - 0.7) / 0.3;
    return `rgb(${Math.round(41 - 26 * k)}, ${Math.round(136 - 95 * k)}, ${Math.round(176 - 110 * k)})`;
  }

  function bandForHour(hr) {
    if (hr === 17 || hr === 18) return "Peak (17:00-19:00)";
    if (hr >= 2 && hr <= 5) return "Deep Night / Boost (02:00-06:00)";
    if (hr === 23 || hr <= 1 || hr === 6 || hr === 7) return "Night (23:00-02:00 & 06:00-08:00)";
    return "Day (08:00-17:00 & 19:00-23:00)";
  }

  function renderHeatmap() {
    const wrap = document.getElementById("heatmap-container");
    const readout = document.getElementById("hm-readout");
    let html = '<table class="heatmap-table"><thead><tr><th class="day-col">Day</th>';
    for (let h = 0; h < 24; h++) {
      html += "<th>" + String(h).padStart(2, "0") + "</th>";
    }
    html += "</tr></thead><tbody>";

    DATA.heatmap.forEach((row) => {
      html += '<tr><th class="day-col">' + row.short + "</th>";
      row.values.forEach((v, hr) => {
        const bg = heatColor(v);
        const fg = v >= 0.75 ? "#ffffff" : "#0f172a";
        const label = v >= 0.85 ? v.toFixed(2) : "";
        html += `<td class="hm-cell" style="background:${bg};color:${fg};" data-day="${row.day}" data-hr="${hr}" data-val="${v.toFixed(3)}">${label}</td>`;
      });
      html += "</tr>";
    });
    html += "</tbody></table>";
    wrap.innerHTML = html;

    wrap.querySelectorAll(".hm-cell").forEach((cell) => {
      const showInfo = () => {
        const day = cell.dataset.day;
        const hr = Number(cell.dataset.hr);
        const val = Number(cell.dataset.val);
        const hh = String(hr).padStart(2, "0") + ":00-" + String(hr).padStart(2, "0") + ":59";
        readout.innerHTML =
          `<span><strong>${day} ${hh}</strong> &middot; Mean: <strong>${val.toFixed(3)} kWh / 30m</strong> (${(val * 2).toFixed(2)} kW avg load)</span>` +
          `<span class="badge slate">CRU Band: ${bandForHour(hr)}</span>`;
      };
      cell.addEventListener("mouseenter", showInfo);
      cell.addEventListener("click", showInfo);
    });
  }

  function renderHourlyCurve() {
    const hours = DATA.hourly.map((r) => String(r.hour_number).padStart(2, "0") + ":00");
    const datasets = [];
    if (state.curveMode === "both" || state.curveMode === "weekday") {
      datasets.push({
        label: "Weekday Mean",
        data: DATA.hourly.map((r) => r.weekday_avg_kwh_30m),
        borderColor: COLORS.navy,
        backgroundColor: "rgba(15, 41, 66, 0.08)",
        borderWidth: 2.3,
        pointRadius: 2.5,
        tension: 0.2,
      });
    }
    if (state.curveMode === "both" || state.curveMode === "weekend") {
      datasets.push({
        label: "Weekend Mean",
        data: DATA.hourly.map((r) => r.weekend_avg_kwh_30m),
        borderColor: COLORS.teal,
        borderDash: [5, 4],
        borderWidth: 2.2,
        pointRadius: 2.5,
        tension: 0.2,
      });
    }
    if (state.curveMode === "all") {
      datasets.push({
        label: "All Days Mean",
        data: DATA.hourly.map((r) => r.all_days_avg_kwh_30m),
        borderColor: COLORS.blue,
        backgroundColor: "rgba(29, 99, 184, 0.12)",
        fill: true,
        borderWidth: 2.4,
        pointRadius: 2.8,
        tension: 0.2,
      });
    }

    const ctx = document.getElementById("chart-hourly-curve").getContext("2d");
    if (charts.hourly) charts.hourly.destroy();
    charts.hourly = new Chart(ctx, {
      type: "line",
      data: { labels: hours, datasets },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        interaction: { mode: "index", intersect: false },
        plugins: {
          legend: { position: "bottom", labels: { usePointStyle: true, boxWidth: 10, padding: 16 } },
          shadedBands: {
            bands: [
              { from: 2, to: 5, color: "rgba(13, 148, 136, 0.12)" },
              { from: 17, to: 18, color: "rgba(220, 38, 38, 0.12)" },
              { from: 22.6, to: 23, color: "rgba(217, 119, 6, 0.14)" },
              { from: 0, to: 1.4, color: "rgba(217, 119, 6, 0.14)" },
            ],
          },
        },
        scales: {
          x: { grid: { display: false }, ticks: { maxTicksLimit: 12, font: { size: 10 } } },
          y: {
            min: 0,
            max: 1.4,
            title: { display: true, text: "Mean kWh / 30 min", font: { size: 11, weight: "600" } },
            grid: { color: "#eef2f6" },
          },
        },
      },
    });
  }

  function renderBacktest() {
    const labels = DATA.backtest_daily.map((r) => r.day_of_week.slice(0, 3) + " " + r.reading_date.slice(5));
    const ctx = document.getElementById("chart-backtest").getContext("2d");
    if (charts.backtest) charts.backtest.destroy();
    charts.backtest = new Chart(ctx, {
      type: "bar",
      data: {
        labels,
        datasets: [
          {
            label: "Actual Holdout kWh",
            data: DATA.backtest_daily.map((r) => r.actual_kwh),
            backgroundColor: COLORS.navy,
            borderRadius: 4,
          },
          {
            label: "DOW x 30m Predicted kWh",
            data: DATA.backtest_daily.map((r) => r.pred_kwh),
            backgroundColor: COLORS.teal,
            borderRadius: 4,
          },
        ],
      },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        plugins: {
          legend: { position: "bottom", labels: { boxWidth: 10, padding: 16 } },
        },
        scales: {
          x: { grid: { display: false }, ticks: { font: { size: 11 } } },
          y: {
            min: 0,
            max: 24,
            title: { display: true, text: "Daily kWh", font: { size: 11, weight: "600" } },
            grid: { color: "#eef2f6" },
          },
        },
      },
    });

    const tbody = document.querySelector("#backtest-table tbody");
    tbody.innerHTML = DATA.backtest_models
      .map(
        (m, idx) => `
      <tr>
        <td><strong>${m.model_name}</strong>${idx === 0 ? ' <span class="badge teal">Lowest Bias</span>' : ""}</td>
        <td class="num">${m.actual_7d_kwh.toFixed(2)}</td>
        <td class="num">${m.predicted_7d_kwh.toFixed(2)}</td>
        <td class="num">${m.total_7d_error_pct >= 0 ? "+" : ""}${m.total_7d_error_pct.toFixed(2)}%</td>
        <td class="num">${m.daily_mae_kwh.toFixed(2)} kWh</td>
        <td class="num">${m.daily_rmse_kwh.toFixed(2)} kWh</td>
        <td class="num">${m.daily_mape_pct.toFixed(2)}%</td>
        <td class="num">${fmtEur(m.actual_7d_bill_eur)}</td>
        <td class="num">${fmtEur(m.predicted_7d_bill_eur)}</td>
      </tr>`
      )
      .join("");
  }

  document.querySelectorAll("[data-curve]").forEach((btn) => {
    btn.addEventListener("click", () => {
      state.curveMode = btn.dataset.curve;
      document.querySelectorAll("[data-curve]").forEach((b) => b.classList.toggle("active", b === btn));
      renderHourlyCurve();
    });
  });

  // =========================================================================
  // TAB 3: LIVE IRISH SMART TARIFF SIMULATOR
  // =========================================================================
  function calcScenarioBills() {
    const b = DATA.buckets_33d;
    const nDays = b.n_days;
    const vat = 1 + state.vatPct / 100;
    const eve = state.eveShift / 100;
    const late = state.lateShift / 100;

    // Standing charges & benchmark day/peak rates
    const flatEnergy = b.total_kwh * state.flatRate;
    const flatTotal33 = (flatEnergy + nDays * 0.83) * vat;

    // Smart ToU: Day 0.30, Peak 0.37, Night/Boost = state.touNight, Standing 0.88
    const touPassEnergy =
      b.peak_17_18 * 0.37 +
      (b.eve_day_19_20 + b.other_day) * 0.30 +
      (b.late_night_23_01 + b.early_night_06_07 + b.boost_02_05) * state.touNight;
    const touPass33 = (touPassEnergy + nDays * 0.88) * vat;

    const touShiftEnergy =
      b.peak_17_18 * (1 - eve) * 0.37 +
      (b.eve_day_19_20 * (1 - eve) + b.other_day) * 0.30 +
      (b.late_night_23_01 + b.early_night_06_07 + b.boost_02_05 + (b.peak_17_18 + b.eve_day_19_20) * eve) *
        state.touNight;
    const touShift33 = (touShiftEnergy + nDays * 0.88) * vat;

    // Smart Night-Boost: Day 0.31, Peak 0.37, Night 0.18, Boost = state.nbBoost, Standing 0.92
    const nbPassEnergy =
      b.peak_17_18 * 0.37 +
      (b.eve_day_19_20 + b.other_day) * 0.31 +
      (b.late_night_23_01 + b.early_night_06_07) * 0.18 +
      b.boost_02_05 * state.nbBoost;
    const nbPass33 = (nbPassEnergy + nDays * 0.92) * vat;

    const nbShiftEnergy =
      b.peak_17_18 * (1 - eve) * 0.37 +
      (b.eve_day_19_20 * (1 - eve) + b.other_day) * 0.31 +
      (b.late_night_23_01 * (1 - late) + b.early_night_06_07) * 0.18 +
      (b.boost_02_05 + b.late_night_23_01 * late + (b.peak_17_18 + b.eve_day_19_20) * eve) * state.nbBoost;
    const nbShift33 = (nbShiftEnergy + nDays * 0.92) * vat;

    const ann = (x) => (x / nDays) * 365;
    const m30 = (x) => (x / nDays) * 30;

    return {
      flat: { m30: m30(flatTotal33), ann: ann(flatTotal33) },
      touPass: { m30: m30(touPass33), ann: ann(touPass33) },
      touShift: { m30: m30(touShift33), ann: ann(touShift33) },
      nbPass: { m30: m30(nbPass33), ann: ann(nbPass33) },
      nbShift: { m30: m30(nbShift33), ann: ann(nbShift33) },
      bandsBefore: {
        peak: b.peak_17_18,
        day: b.eve_day_19_20 + b.other_day,
        night: b.late_night_23_01 + b.early_night_06_07,
        boost: b.boost_02_05,
      },
      bandsAfter: {
        peak: b.peak_17_18 * (1 - eve),
        day: b.eve_day_19_20 * (1 - eve) + b.other_day,
        night: b.late_night_23_01 * (1 - late) + b.early_night_06_07,
        boost: b.boost_02_05 + b.late_night_23_01 * late + (b.peak_17_18 + b.eve_day_19_20) * eve,
      },
    };
  }

  function renderSimulator() {
    document.getElementById("lbl-eve").textContent = state.eveShift + "%";
    document.getElementById("lbl-late").textContent = state.lateShift + "%";

    const res = calcScenarioBills();
    const touSav = res.flat.ann - res.touShift.ann;
    const nbSav = res.flat.ann - res.nbShift.ann;

    document.getElementById("sim-flat-annual").textContent = fmtEur(res.flat.ann) + "/yr";
    document.getElementById("sim-flat-sub").textContent = fmtEur(res.flat.m30) + " / 30 days · €0.83/day standing";

    const touEl = document.getElementById("sim-tou-annual");
    touEl.textContent = fmtEur(res.touShift.ann) + "/yr";
    touEl.className = "kpi-value " + (touSav >= 0 ? "blue" : "coral");
    document.getElementById("sim-tou-sub").textContent =
      (touSav >= 0 ? "Saves " : "Costs +") +
      fmtEur(Math.abs(touSav)) +
      "/yr (" +
      (touSav >= 0 ? "-" : "+") +
      ((Math.abs(touSav) / res.flat.ann) * 100).toFixed(1) +
      "%)";

    const nbEl = document.getElementById("sim-nb-annual");
    nbEl.textContent = fmtEur(res.nbShift.ann) + "/yr";
    nbEl.className = "kpi-value " + (nbSav >= 0 ? "teal" : "coral");
    document.getElementById("sim-nb-sub").textContent =
      (nbSav >= 0 ? "Saves " : "Costs +") +
      fmtEur(Math.abs(nbSav)) +
      "/yr (" +
      (nbSav >= 0 ? "-" : "+") +
      ((Math.abs(nbSav) / res.flat.ann) * 100).toFixed(1) +
      "%)";

    // Verdict banner
    const verdict = document.getElementById("sim-verdict");
    const bestOptions = [
      { name: "Flat 24h", ann: res.flat.ann },
      { name: "Smart Day/Night/Peak", ann: res.touShift.ann },
      { name: "Smart Night-Boost", ann: res.nbShift.ann },
    ].sort((a, b) => a.ann - b.ann);
    const winner = bestOptions[0];
    const bestSav = res.flat.ann - winner.ann;

    if (nbSav < 0) {
      verdict.className = "verdict-banner warn";
      verdict.innerHTML =
        `<span><strong>Tariff trap alert:</strong> At ${state.eveShift}% evening and ${state.lateShift}% late-night shift, Smart Night-Boost costs <strong>${fmtEur(Math.abs(nbSav))}/yr more</strong> than Flat 24h due to higher Day (€0.31) and Standing (€0.92) fees. Best option here is <strong>${winner.name}</strong> (${bestSav > 0 ? "saves " + fmtEur(bestSav) + "/yr" : "baseline"}).</span>` +
        `<span class="badge amber">Increase late-night timer delay</span>`;
    } else {
      verdict.className = "verdict-banner good";
      verdict.innerHTML =
        `<span><strong>Best plan at current timer settings: ${winner.name}</strong> — projects <strong>${fmtEur(winner.ann)}/yr</strong> (${fmtEur(bestSav)}/yr lower than Flat 24h, or -${((bestSav / res.flat.ann) * 100).toFixed(1)}%).</span>` +
        `<span class="badge teal">Boost share: ${((res.bandsAfter.boost / DATA.buckets_33d.total_kwh) * 100).toFixed(1)}% of load</span>`;
    }

    // Bar chart across 5 scenarios
    const rows = [
      { lbl: "Smart Night-Boost (Active Shift)", val: res.nbShift.ann, color: res.nbShift.ann < res.flat.ann ? COLORS.teal : COLORS.coral },
      { lbl: "Smart Day/Night/Peak (Active Shift)", val: res.touShift.ann, color: COLORS.blue },
      { lbl: "Smart Day/Night/Peak (No Change)", val: res.touPass.ann, color: "#64748b" },
      { lbl: "Flat 24h (Current Baseline)", val: res.flat.ann, color: COLORS.navy },
      { lbl: "Smart Night-Boost (No Change)", val: res.nbPass.ann, color: res.nbPass.ann > res.flat.ann ? COLORS.coral : COLORS.amber },
    ];

    const ctxBars = document.getElementById("chart-tariff-bars").getContext("2d");
    if (charts.tariffBars) charts.tariffBars.destroy();
    charts.tariffBars = new Chart(ctxBars, {
      type: "bar",
      data: {
        labels: rows.map((r) => r.lbl),
        datasets: [
          {
            label: "Annualized Bill (€)",
            data: rows.map((r) => +r.val.toFixed(2)),
            backgroundColor: rows.map((r) => r.color),
            borderRadius: 5,
            barThickness: 28,
          },
        ],
      },
      options: {
        indexAxis: "y",
        responsive: true,
        maintainAspectRatio: false,
        plugins: {
          legend: { display: false },
          referenceLines: {
            lines: [{ axis: "x", value: res.flat.ann, color: COLORS.navy, dash: [4, 4], width: 1.4 }],
          },
          tooltip: {
            callbacks: {
              label(item) {
                const v = item.parsed.x;
                const diff = res.flat.ann - v;
                return (
                  fmtEur(v) +
                  "/yr (" +
                  (Math.abs(diff) < 0.01 ? "Baseline" : diff > 0 ? "Saves " + fmtEur(diff) + "/yr" : "+" + fmtEur(Math.abs(diff)) + "/yr higher") +
                  ")"
                );
              },
            },
          },
        },
        scales: {
          x: {
            min: Math.max(1200, Math.floor(Math.min(...rows.map((r) => r.val)) / 100) * 100 - 150),
            title: { display: true, text: "Annualized Electricity Bill (€ Incl. VAT)", font: { size: 11, weight: "600" } },
            grid: { color: "#eef2f6" },
          },
          y: { grid: { display: false }, ticks: { font: { size: 11, weight: "600" } } },
        },
      },
    });

    // Stacked band shift chart
    const ctxBand = document.getElementById("chart-band-shift").getContext("2d");
    if (charts.bandShift) charts.bandShift.destroy();
    charts.bandShift = new Chart(ctxBand, {
      type: "bar",
      data: {
        labels: ["Observed Baseline (33 Days)", "After Timer Shift (33 Days)"],
        datasets: [
          {
            label: "Peak (17:00-19:00)",
            data: [+res.bandsBefore.peak.toFixed(1), +res.bandsAfter.peak.toFixed(1)],
            backgroundColor: COLORS.coral,
          },
          {
            label: "Day (08-17 & 19-23)",
            data: [+res.bandsBefore.day.toFixed(1), +res.bandsAfter.day.toFixed(1)],
            backgroundColor: COLORS.navy,
          },
          {
            label: "Night (23-02 & 06-08)",
            data: [+res.bandsBefore.night.toFixed(1), +res.bandsAfter.night.toFixed(1)],
            backgroundColor: COLORS.amber,
          },
          {
            label: "Deep Night Boost (02:00-06:00)",
            data: [+res.bandsBefore.boost.toFixed(1), +res.bandsAfter.boost.toFixed(1)],
            backgroundColor: COLORS.teal,
          },
        ],
      },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        plugins: {
          legend: { position: "bottom", labels: { boxWidth: 10 } },
        },
        scales: {
          x: { stacked: true, grid: { display: false }, ticks: { font: { weight: "600" } } },
          y: {
            stacked: true,
            max: 600,
            title: { display: true, text: "33-Day Consumption (kWh)", font: { size: 11, weight: "600" } },
            grid: { color: "#eef2f6" },
          },
        },
      },
    });
  }

  function setPreset(eve, late, activeBtnId) {
    state.eveShift = eve;
    state.lateShift = late;
    document.getElementById("slider-eve").value = eve;
    document.getElementById("slider-late").value = late;
    ["preset-passive", "preset-recommended", "preset-aggressive"].forEach((id) => {
      document.getElementById(id).classList.toggle("active", id === activeBtnId);
    });
    renderSimulator();
  }

  document.getElementById("preset-passive").addEventListener("click", () => setPreset(0, 0, "preset-passive"));
  document.getElementById("preset-recommended").addEventListener("click", () => setPreset(30, 60, "preset-recommended"));
  document.getElementById("preset-aggressive").addEventListener("click", () => setPreset(50, 80, "preset-aggressive"));

  document.getElementById("slider-eve").addEventListener("input", (e) => {
    state.eveShift = Number(e.target.value);
    ["preset-passive", "preset-recommended", "preset-aggressive"].forEach((id) =>
      document.getElementById(id).classList.remove("active")
    );
    renderSimulator();
  });

  document.getElementById("slider-late").addEventListener("input", (e) => {
    state.lateShift = Number(e.target.value);
    ["preset-passive", "preset-recommended", "preset-aggressive"].forEach((id) =>
      document.getElementById(id).classList.remove("active")
    );
    renderSimulator();
  });

  [
    ["in-flat-rate", "flatRate"],
    ["in-tou-night", "touNight"],
    ["in-nb-boost", "nbBoost"],
    ["in-vat", "vatPct"],
  ].forEach(([elId, key]) => {
    document.getElementById(elId).addEventListener("input", (e) => {
      const parsed = parseFloat(e.target.value);
      if (!Number.isNaN(parsed) && parsed >= 0) {
        state[key] = parsed;
        renderSimulator();
      }
    });
  });

  document.getElementById("btn-reset-rates").addEventListener("click", () => {
    state.flatRate = 0.28;
    state.touNight = 0.16;
    state.nbBoost = 0.09;
    state.vatPct = 9.0;
    document.getElementById("in-flat-rate").value = "0.28";
    document.getElementById("in-tou-night").value = "0.16";
    document.getElementById("in-nb-boost").value = "0.09";
    document.getElementById("in-vat").value = "9.0";
    renderSimulator();
  });

  // Boot all views
  populateDateInspector();
  renderDailyChart();
  renderDayInspector();
  renderHeatmap();
  renderHourlyCurve();
  renderBacktest();
  renderSimulator();
})();
