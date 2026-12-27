// Must match main.py on the ESP32
const PREFIX = "hydro_amjed";
const WATER_LOW = 40;   // pump starts below this %
const WATER_OK = 80;    // pump stops at/above this %
const STALE_AFTER_S = 10;
const RING_LENGTH = 263.9; // circumference of the humidity ring (2 * PI * 42)

const $ = (id) => document.getElementById(id);
const clamp = (v, lo, hi) => Math.min(hi, Math.max(lo, v));
const pct = (v, lo, hi) => clamp(((v - lo) / (hi - lo)) * 100, 0, 100);

const el = {
    status: $("status"),
    statusText: $("statusText"),
    updated: $("updated"),
    temp: $("temp"),
    tempMarker: $("tempMarker"),
    humidity: $("humidity"),
    humArc: $("humArc"),
    ph: $("ph"),
    phNote: $("phNote"),
    phMarker: $("phMarker"),
    battery: $("battery"),
    batteryV: $("batteryV"),
    batFill: $("batFill"),
    batteryIcon: $("batteryIcon"),
    water: $("water"),
    waterFill: $("waterFill"),
    tank: $("tank"),
    pumpBtn: $("pumpBtn"),
    pumpText: $("pumpText"),
    waterTemp: $("waterTemp"),
    waterTempMarker: $("waterTempMarker"),
    waterTempNote: $("waterTempNote"),
    pumpHint: $("pumpHint"),
    themeBtn: $("themeBtn")
};

// ---------- Theme toggle ----------

const THEME_KEY = "hydro_theme";

function applyTheme(theme) {
    document.documentElement.dataset.theme = theme;
    el.themeBtn.textContent = theme === "dark" ? "☀️" : "🌙";
    el.themeBtn.setAttribute("aria-label", theme === "dark" ? "Switch to light mode" : "Switch to dark mode");
}

(function initTheme() {
    let saved = null;
    try { saved = localStorage.getItem(THEME_KEY); } catch (e) { saved = null; }
    const prefersDark = window.matchMedia && window.matchMedia("(prefers-color-scheme: dark)").matches;
    applyTheme(saved === "dark" || saved === "light" ? saved : (prefersDark ? "dark" : "light"));
})();

el.themeBtn.addEventListener("click", () => {
    const next = document.documentElement.dataset.theme === "dark" ? "light" : "dark";
    applyTheme(next);
    try { localStorage.setItem(THEME_KEY, next); } catch (e) { /* ignore */ }
});

// ---------- Static labels ----------

$("markLow").style.bottom = WATER_LOW + "%";
$("markLow").querySelector("span").textContent = "Pump starts below " + WATER_LOW + "%";
$("markOk").style.bottom = WATER_OK + "%";
$("markOk").querySelector("span").textContent = "Pump stops at " + WATER_OK + "%";
el.pumpHint.textContent = "Starts on its own when water drops below " + WATER_LOW + "%.";

// ---------- Status ----------

let lastUpdate = null;
let activeNodeId = null;
let pumpOn = false;
let pumpMode = null;

const modeSelect = document.getElementById("pumpMode");

function showMode(mode) {
    if (mode !== "AUTO" && mode !== "MANUAL") return;

    pumpMode = mode;
    modeSelect.value = mode;
    modeSelect.disabled = false;

    el.pumpBtn.disabled = mode !== "MANUAL";

    el.pumpHint.textContent =
        mode === "AUTO"
        ? "AUTO: Pump starts below 40% and stops at 80%."
        : "MANUAL: You control the Pump.";
}
function setStatus(state, text) {
    el.status.dataset.state = state;
    el.statusText.textContent = text;
}

function markFresh() {
    lastUpdate = Date.now();
}

setInterval(() => {
    if (!client.connected) return;

    if (lastUpdate === null) {
        setStatus("waiting", "Connected, waiting for the ESP32");
        return;
    }

    const age = Math.round((Date.now() - lastUpdate) / 1000);
    const nodeSuffix = activeNodeId ? " · LoRa node: " + activeNodeId : "";
    el.updated.textContent = "Updated " + age + " s ago" + nodeSuffix;

    if (age > STALE_AFTER_S) {
        setStatus("stale", "No data from the ESP32");
    } else {
        setStatus("live", "Live");
    }
}, 1000);

// ---------- Display updates ----------

function showTemp(n) {
    el.temp.textContent = n.toFixed(1);
    el.tempMarker.style.left = pct(n, 0, 50) + "%";
}

function showHumidity(n) {
    el.humidity.textContent = Math.round(n);
    el.humArc.style.strokeDashoffset = RING_LENGTH * (1 - clamp(n, 0, 100) / 100);
}

function showPh(n) {
    el.ph.textContent = n.toFixed(1);
    el.phMarker.style.left = pct(n, 0, 14) + "%";

    if (n < 5.5) {
        el.phNote.textContent = "Too acidic for most crops";
        el.phNote.dataset.state = "bad";
    } else if (n <= 6.5) {
        el.phNote.textContent = "In the ideal range";
        el.phNote.dataset.state = "good";
    } else {
        el.phNote.textContent = "Too alkaline for most crops";
        el.phNote.dataset.state = "bad";
    }
}

function showBattery(n) {
    const v = clamp(n, 0, 100);
    el.battery.textContent = Math.round(v);
    el.batFill.style.width = v + "%";
    el.batteryIcon.dataset.level = v < 20 ? "low" : v < 50 ? "mid" : "ok";
}

function showBatteryV(v) {
    el.batteryV.textContent = v.toFixed(2) + " V (18650)";
    el.batteryV.dataset.state = v < 3.4 ? "bad" : "good";
}

function showWater(n) {
    const v = clamp(n, 0, 100);
    el.water.textContent = Math.round(v);
    el.waterFill.style.height = v + "%";
    el.waterFill.classList.toggle("empty", v < 1);
    el.tank.dataset.level = v < WATER_LOW ? "low" : "ok";
    el.tank.setAttribute("aria-label", "Water tank at " + Math.round(v) + " percent");
}

function showPump(on) {
    pumpOn = on;
    el.pumpBtn.setAttribute("aria-checked", on ? "true" : "false");
    el.pumpText.textContent = on ? "Running" : "Off";
}
function showWaterTemp(n) {
    el.waterTemp.textContent = n.toFixed(1);
    el.waterTempMarker.style.left = pct(n, 0, 40) + "%";

    if (n < 18) {
        el.waterTempNote.textContent = "Too cold for root growth";
        el.waterTempNote.dataset.state = "bad";
    } else if (n <= 24) {
        el.waterTempNote.textContent = "Ideal for roots";
        el.waterTempNote.dataset.state = "good";
    } else {
        el.waterTempNote.textContent = "Too warm (low oxygen)";
        el.waterTempNote.dataset.state = "bad";
    }
}
const numeric = {
    temp: showTemp,
    humidity: showHumidity,
    ph: showPh,
    battery: showBattery,
    battery_v: showBatteryV,
    water_temp: showWaterTemp,
    water: showWater
};

// ---------- MQTT ----------

const client = mqtt.connect("wss://broker.hivemq.com:8884/mqtt", {
    clientId: "dashboard_" + Math.random().toString(16).slice(2, 10),
    reconnectPeriod: 2000
});

client.on("connect", () => {
    setStatus(lastUpdate === null ? "waiting" : "live",
        lastUpdate === null ? "Connected, waiting for the ESP32" : "Live");
    client.subscribe([
        PREFIX + "/temp",
        PREFIX + "/humidity",
        PREFIX + "/ph",
        PREFIX + "/battery",
        PREFIX + "/battery_v",
        PREFIX + "/water",
        PREFIX + "/pump_state",
        PREFIX + "/mode_state",
        PREFIX + "/water_temp"
    ]);
});

client.on("reconnect", () => setStatus("connecting", "Reconnecting"));
client.on("offline", () => setStatus("offline", "Disconnected"));
client.on("error", (e) => setStatus("offline", "Error: " + e.message));
client.on("message", (topic, message) => {

    console.log("MQTT:", topic, message.toString());

    const key = topic.slice(PREFIX.length + 1);
    const value = message.toString().trim();

    // AUTO / MANUAL
    if (key === "mode_state") {
        showMode(value);
        return;
    }

    // PUMP STATE
    if (key === "pump_state") {
        if (value === "ON" || value === "OFF") {
            showPump(value === "ON");
        }
        return;
    }

    // SENSORS
    const handler = numeric[key];
    const n = Number(value);

    if (!handler || !value || !Number.isFinite(n)) {
        return;
    }

    handler(n);
    markFresh();
});

el.pumpBtn.addEventListener("click", () => {

    if (!client.connected || pumpMode !== "MANUAL") {
        return;
    }

    client.publish(
        PREFIX + "/pump",
        pumpOn ? "OFF" : "ON"
    );
});
modeSelect.addEventListener("change", () => {
    if (!client.connected) {
        modeSelect.value = pumpMode || "AUTO";
        return;
    }

    client.publish(
        PREFIX + "/pump_mode",
        modeSelect.value
    );
});


// ====================================================================
// Added: EC/TDS, alerts, calibration, history and chart.
// Nothing above this line was changed.
// ====================================================================

const latest = {};
const FIELDS = ["temp", "water_temp", "humidity", "ph", "ec", "tds", "water", "battery", "battery_v"];

client.on("connect", () => {
    client.subscribe([
        PREFIX + "/ec",
        PREFIX + "/tds",
        PREFIX + "/alerts",
        PREFIX + "/cal_state",
        PREFIX + "/node_id"
    ]);
});

client.on("message", (topic, message) => {
    const key = topic.slice(PREFIX.length + 1);
    const value = message.toString().trim();

    if (key === "node_id") {
        activeNodeId = value || null;
        return;
    }

    if (key === "alerts") {
        renderAlerts(value);
        return;
    }

    if (key === "cal_state") {
        showCalState(value);
        return;
    }

    const n = Number(value);
    if (!value || !Number.isFinite(n)) return;

    if (key === "ec") { showEc(n); markFresh(); }
    else if (key === "tds") { showTds(n); markFresh(); }

    if (FIELDS.includes(key)) latest[key] = n;
});

function showEc(n) {
    $("ec").textContent = n.toFixed(2);
    $("ecMarker").style.left = pct(n, 0, 5) + "%";

    const note = $("ecNote");
    if (n < 1.2) {
        note.textContent = "Low: add nutrients";
        note.dataset.state = "bad";
    } else if (n <= 2.4) {
        note.textContent = "In the typical range";
        note.dataset.state = "good";
    } else {
        note.textContent = "High: dilute with water";
        note.dataset.state = "bad";
    }
}

function showTds(n) {
    $("tds").textContent = Math.round(n);
}

// ---------- Alerts and calibration ----------

function renderAlerts(json) {
    let list = [];
    try { list = JSON.parse(json); } catch (e) { return; }

    const box = $("alerts");
    box.innerHTML = "";
    list.forEach((a) => {
        const d = document.createElement("div");
        d.className = "alert";
        const lvl = (a.level === "critical" || a.level === "bad") ? "bad" : "warn";
        d.dataset.level = lvl;
        d.textContent = a.msg;
        box.appendChild(d);
    });
    box.hidden = list.length === 0;
}

function showCalState(json) {
    let s;
    try { s = JSON.parse(json); } catch (e) { return; }
    $("calState").textContent =
        (s.ph ? "pH calibrated" : "pH not calibrated") + ", " +
        (s.ec ? "EC calibrated" : "EC not calibrated");
    $("calState").title = s.msg || "";
}

document.querySelectorAll("[data-cal]").forEach((btn) => {
    btn.addEventListener("click", () => {
        if (!client.connected) return;
        client.publish(PREFIX + "/cal", btn.dataset.cal);
    });
});

// ---------- History and chart ----------

const HISTORY_KEY = "hydro_history";
const HISTORY_EVERY_S = 30;
const HISTORY_MAX = 2880; // 24 h at one point every 30 s

const METRICS = {
    ph:         { band: [5.5, 6.5], dec: 2, unit: "" },
    ec:         { band: [1.2, 2.4], dec: 2, unit: " mS/cm" },
    temp:       { band: null,       dec: 1, unit: " °C" },
    water_temp: { band: [18, 24],   dec: 1, unit: " °C" },
    humidity:   { band: null,       dec: 0, unit: "%" },
    water:      { band: [WATER_LOW, WATER_OK], dec: 0, unit: "%" },
    battery:    { band: [20, 100],  dec: 0, unit: "%" }
};

let history = [];
try { history = JSON.parse(localStorage.getItem(HISTORY_KEY) || "[]"); } catch (e) { history = []; }

function saveHistory() {
    try { localStorage.setItem(HISTORY_KEY, JSON.stringify(history)); } catch (e) { /* storage full or blocked */ }
}

setInterval(() => {
    if (lastUpdate === null || Date.now() - lastUpdate > STALE_AFTER_S * 1000) return;

    const row = { t: Date.now() };
    FIELDS.forEach((f) => { if (latest[f] !== undefined) row[f] = latest[f]; });
    history.push(row);
    if (history.length > HISTORY_MAX) history.splice(0, history.length - HISTORY_MAX);

    saveHistory();
    drawChart();
}, HISTORY_EVERY_S * 1000);

function drawChart() {
    const key = $("chartMetric").value;
    const metric = METRICS[key];
    const hours = Number($("chartRange").value);
    const now = Date.now();
    const from = now - hours * 3600 * 1000;
    const pts = history.filter((r) => r.t >= from && typeof r[key] === "number");
    const svg = $("chart");
    svg.innerHTML = "";

    if (pts.length < 2) {
        $("chartNote").textContent =
            "Not enough data yet. One point is saved every " + HISTORY_EVERY_S + " s while the ESP32 is live.";
        return;
    }
    const vals = pts.map((p) => p[key]);
    const minVal = Math.min(...vals);
    const maxVal = Math.max(...vals);
    const avgVal = vals.reduce((acc, v) => acc + v, 0) / vals.length;
    $("chartNote").textContent =
        pts.length + " points · min " + minVal.toFixed(metric.dec) + metric.unit +
        " · avg " + avgVal.toFixed(metric.dec) + metric.unit +
        " · max " + maxVal.toFixed(metric.dec) + metric.unit;

    const W = 600, H = 220, L = 44, R = 14, T = 12, B = 26;
    let lo = minVal;
    let hi = maxVal;
    if (metric.band) {
        lo = Math.min(lo, metric.band[0]);
        hi = Math.max(hi, metric.band[1]);
    }
    if (hi - lo < 0.5) { hi += 0.25; lo -= 0.25; }
    const pad = (hi - lo) * 0.1;
    lo -= pad;
    hi += pad;

    const x = (t) => L + ((t - from) / (now - from)) * (W - L - R);
    const y = (v) => T + (1 - (v - lo) / (hi - lo)) * (H - T - B);

    let s = "";
    if (metric.band) {
        s += `<rect class="c-band" x="${L}" y="${y(metric.band[1])}" width="${W - L - R}" height="${y(metric.band[0]) - y(metric.band[1])}"/>`;
    }
    for (let i = 0; i <= 4; i++) {
        const v = lo + ((hi - lo) * i) / 4;
        const yy = y(v);
        s += `<line class="c-grid" x1="${L}" x2="${W - R}" y1="${yy}" y2="${yy}"/>`;
        s += `<text class="c-label" x="${L - 6}" y="${yy + 4}" text-anchor="end">${v.toFixed(metric.dec)}</text>`;
    }
    const clock = new Date(from).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
    s += `<text class="c-label" x="${L}" y="${H - 6}">${clock}</text>`;
    s += `<text class="c-label" x="${W - R}" y="${H - 6}" text-anchor="end">now</text>`;
    const polyPts = pts.map((p) => x(p.t).toFixed(1) + "," + y(p[key]).toFixed(1)).join(" ");
    const firstX = x(pts[0].t).toFixed(1);
    const lastPt = pts[pts.length - 1];
    const lastX = x(lastPt.t).toFixed(1);
    const lastY = y(lastPt[key]).toFixed(1);
    const baseY = (H - B).toFixed(1);
    s += `<polygon class="c-area" points="${firstX},${baseY} ${polyPts} ${lastX},${baseY}"/>`;
    s += `<polyline class="c-line" points="${polyPts}"/>`;
    s += `<circle class="c-dot" cx="${lastX}" cy="${lastY}" r="4"/>`;
    svg.innerHTML = s;
}

$("chartMetric").addEventListener("change", drawChart);
$("chartRange").addEventListener("change", drawChart);

$("csvBtn").addEventListener("click", () => {
    const head = ["time"].concat(FIELDS).join(",");
    const rows = history.map((r) =>
        [new Date(r.t).toISOString()].concat(FIELDS.map((f) => (r[f] === undefined ? "" : r[f]))).join(","));
    const blob = new Blob([head + "\n" + rows.join("\n")], { type: "text/csv" });
    const a = document.createElement("a");
    a.href = URL.createObjectURL(blob);
    a.download = "hydro_history.csv";
    a.click();
    URL.revokeObjectURL(a.href);
});

let clearArmed = false;
$("clearBtn").addEventListener("click", () => {
    const btn = $("clearBtn");
    if (!clearArmed) {
        clearArmed = true;
        btn.textContent = "Click again to clear";
        setTimeout(() => { clearArmed = false; btn.textContent = "Clear history"; }, 4000);
        return;
    }
    history = [];
    saveHistory();
    clearArmed = false;
    btn.textContent = "Clear history";
    drawChart();
});

drawChart();
