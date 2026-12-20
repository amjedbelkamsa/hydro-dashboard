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
    batFill: $("batFill"),
    batteryIcon: $("batteryIcon"),
    water: $("water"),
    waterFill: $("waterFill"),
    tank: $("tank"),
    pumpBtn: $("pumpBtn"),
    pumpText: $("pumpText"),
    pumpHint: $("pumpHint")
};

// ---------- Static labels ----------

$("markLow").style.bottom = WATER_LOW + "%";
$("markLow").querySelector("span").textContent = "Pump starts below " + WATER_LOW + "%";
$("markOk").style.bottom = WATER_OK + "%";
$("markOk").querySelector("span").textContent = "Pump stops at " + WATER_OK + "%";
el.pumpHint.textContent = "Starts on its own when water drops below " + WATER_LOW + "%.";

// ---------- Status ----------

let lastUpdate = null;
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
    el.updated.textContent = "Updated " + age + " s ago";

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

const numeric = {
    temp: showTemp,
    humidity: showHumidity,
    ph: showPh,
    battery: showBattery,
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
        PREFIX + "/water",
        PREFIX + "/pump_state",
        PREFIX + "/mode_state"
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
