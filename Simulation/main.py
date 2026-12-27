from umqtt.simple import MQTTClient
import network
import time
import urandom
import ujson
import machine
from machine import Pin, ADC
from dht import DHT22
import onewire
import ds18x20

# ---------- Settings ----------

BROKER = "broker.hivemq.com"
PREFIX = b"hydro_amjed"
NODE_ID = "esp32_wokwi_01"

# True: Wokwi ESP32 -> LoRa channel -> LoRa/gateway.py -> Dashboard
# False: Wokwi ESP32 -> Dashboard directly
USE_LORA_GATEWAY = True

CLIENT_ID = b"esp32_amjed_" + str(urandom.getrandbits(24)).encode()

RELAY_PIN = 26

PUBLISH_EVERY_MS = 2000
PING_EVERY_MS = 30000

WATER_LOW = 40
WATER_OK = 80
pump_mode = "AUTO"

# ---------- Added settings (EC, alerts, calibration, deep sleep) ----------

EC_FULL_SCALE = 5.0        # mS/cm at 3.3 V (potentiometer in the simulation)
EC_REFERENCE = 1.413       # mS/cm calibration solution at 25 C
TDS_FACTOR = 0.5           # ppm = EC (uS/cm) * 0.5
VREF = 3.3
CAL_FILE = "calibration.json"

PH_MIN, PH_MAX = 5.5, 6.5
EC_MIN, EC_HIGH = 1.2, 2.4     # mS/cm
WATER_TEMP_MIN, WATER_TEMP_MAX = 18.0, 24.0
BATTERY_LOW = 20               # %

# 18650 Li-Ion battery measurement (GPIO 35)
# False (Wokwi): potentiometer 0..3.3 V represents 3.00..4.20 V
# True  (Real hardware): 2x100 kOhm voltage divider (Vbat = Vadc * BAT_DIVIDER_RATIO)
USE_REAL_BATTERY_DIVIDER = False
BAT_DIVIDER_RATIO = 2.0        # (R1 + R2) / R2 for two equal 100 kOhm resistors
BAT_V_MIN = 3.00               # 0% cutoff voltage for 18650
BAT_V_MAX = 4.20               # 100% full charge voltage for 18650

# Realistic 18650 Li-Ion discharge curve: (voltage, percentage)
BAT_CURVE = (
    (4.20, 100),
    (4.05, 90),
    (3.95, 80),
    (3.85, 70),
    (3.78, 60),
    (3.72, 50),
    (3.68, 40),
    (3.62, 30),
    (3.55, 20),
    (3.40, 10),
    (3.00, 0),
)

DEEP_SLEEP = False             # True: sleep between readings (pump idle, AUTO mode)
SLEEP_SECONDS = 300

# ---------- Hardware ----------

dht = DHT22(Pin(15))

ds_sensor = ds18x20.DS18X20(
    onewire.OneWire(Pin(18))
)
ds_devices = ds_sensor.scan()

ph_sensor = ADC(Pin(34))
battery_sensor = ADC(Pin(35))
water_sensor = ADC(Pin(32))

ph_sensor.atten(ADC.ATTN_11DB)
battery_sensor.atten(ADC.ATTN_11DB)
water_sensor.atten(ADC.ATTN_11DB)

ec_sensor = ADC(Pin(33))
ec_sensor.atten(ADC.ATTN_11DB)

relay = Pin(RELAY_PIN, Pin.OUT)
relay.value(0)

# ---------- WiFi ----------

wifi = network.WLAN(network.STA_IF)
wifi.active(True)
wifi.connect("Wokwi-GUEST", "")

while not wifi.isconnected():
    print("Connecting WiFi...")
    time.sleep(1)

print("WiFi connected!")

# ---------- State ----------

client = None
cal = {"ph_v4": None, "ph_v7": None, "ec_k": 1.0}
last_cal_msg = "Ready"
last_alerts = None
temperature = None
water_temp = None


def topic(name):
    return PREFIX + b"/" + name


def load_cal():
    try:
        with open(CAL_FILE) as f:
            cal.update(ujson.load(f))
    except Exception:
        pass


def save_cal():
    try:
        with open(CAL_FILE, "w") as f:
            ujson.dump(cal, f)
    except Exception as e:
        print("Could not save calibration:", e)


def volts(adc, n=16):
    total = 0
    for _ in range(n):
        total += adc.read()
    return total / n / 4095 * VREF


def ph_is_calibrated():
    return (cal["ph_v4"] is not None and cal["ph_v7"] is not None
            and cal["ph_v4"] != cal["ph_v7"])


def ph_calibrated(ph_default):
    if not ph_is_calibrated():
        return ph_default
    slope = 3.0 / (cal["ph_v7"] - cal["ph_v4"])
    ph = 7.0 + slope * (volts(ph_sensor) - cal["ph_v7"])
    return round(min(14.0, max(0.0, ph)), 2)


def ec_uncalibrated(v, temp):
    ec = v / VREF * EC_FULL_SCALE
    if temp is not None:
        ec = ec / (1 + 0.02 * (temp - 25))      # compensate to 25 C
    return ec


def ec_value(temp):
    return round(ec_uncalibrated(volts(ec_sensor), temp) * cal["ec_k"], 2)


def battery_voltage():
    v_adc = volts(battery_sensor)
    if USE_REAL_BATTERY_DIVIDER:
        v_bat = v_adc * BAT_DIVIDER_RATIO
    else:
        # In Wokwi, map potentiometer 0..3.3 V -> 3.00..4.20 V
        v_bat = BAT_V_MIN + (v_adc / VREF) * (BAT_V_MAX - BAT_V_MIN)
    return round(v_bat, 2)


def battery_percent(v_bat):
    if v_bat >= BAT_CURVE[0][0]:
        return 100
    if v_bat <= BAT_CURVE[-1][0]:
        return 0
    for i in range(len(BAT_CURVE) - 1):
        v_hi, p_hi = BAT_CURVE[i]
        v_lo, p_lo = BAT_CURVE[i + 1]
        if v_bat >= v_lo:
            frac = (v_bat - v_lo) / (v_hi - v_lo)
            return int(round(p_lo + frac * (p_hi - p_lo)))
    return 0


def cal_state_dict():
    return {
        "ph": ph_is_calibrated(),
        "ec": cal["ec_k"] != 1.0,
        "msg": last_cal_msg
    }


def send_lora_uplink(payload_dict):
    raw = ujson.dumps(payload_dict)
    client.publish(topic(b"lora/uplink"), raw.encode())
    print("LoRa TX ->", raw)


def send_status_uplink():
    if not USE_LORA_GATEWAY:
        return
    send_lora_uplink({
        "node_id": NODE_ID,
        "pump_state": "ON" if relay.value() else "OFF",
        "mode_state": pump_mode,
        "cal_state": cal_state_dict()
    })


def publish_cal_state(msg):
    global last_cal_msg
    last_cal_msg = msg
    if USE_LORA_GATEWAY:
        send_status_uplink()
    else:
        client.publish(
            topic(b"cal_state"),
            ujson.dumps(cal_state_dict()).encode(),
            retain=True
        )


def set_pump(on):
    relay.value(1 if on else 0)
    state = b"ON" if on else b"OFF"
    print("Pump:", state)

    if USE_LORA_GATEWAY:
        send_status_uplink()
    else:
        client.publish(topic(b"pump_state"), state, retain=True)


def set_mode(mode):
    global pump_mode
    if mode not in ("AUTO", "MANUAL"):
        return
    pump_mode = mode
    print("Pump Mode:", pump_mode)

    if USE_LORA_GATEWAY:
        send_status_uplink()
    else:
        client.publish(topic(b"mode_state"), pump_mode.encode(), retain=True)


def calibrate(cmd):
    if cmd == b"PH4":
        cal["ph_v4"] = volts(ph_sensor)
        msg = "pH 4 point saved"
    elif cmd == b"PH7":
        cal["ph_v7"] = volts(ph_sensor)
        msg = "pH 7 point saved"
    elif cmd == b"EC":
        comp_temp = water_temp if water_temp is not None else temperature
        ec0 = ec_uncalibrated(volts(ec_sensor), comp_temp)
        if ec0 < 0.05:
            publish_cal_state("EC reading too low, check the probe")
            return
        cal["ec_k"] = EC_REFERENCE / ec0
        msg = "EC calibrated with %.3f mS/cm" % EC_REFERENCE
    elif cmd == b"RESET":
        cal["ph_v4"] = None
        cal["ph_v7"] = None
        cal["ec_k"] = 1.0
        msg = "Calibration reset"
    else:
        return

    save_cal()
    print("Calibration:", msg)
    publish_cal_state(msg)


def handle_command(cmd, val):
    if cmd == "pump_mode":
        set_mode(val)
    elif cmd == "pump":
        if pump_mode == "MANUAL":
            if val == "ON":
                set_pump(True)
            elif val == "OFF":
                set_pump(False)
    elif cmd == "cal":
        calibrate(val.encode())


def on_message(t, msg):
    if USE_LORA_GATEWAY and t == topic(b"lora/downlink"):
        try:
            data = ujson.loads(msg.decode())
            print("LoRa RX <-", data)
            cmd = data.get("cmd")
            val = data.get("value")
            if cmd and val is not None:
                handle_command(cmd, str(val))
        except Exception as e:
            print("Invalid LoRa downlink:", e)
        return

    if t == topic(b"pump_mode"):
        set_mode(msg.decode())
    elif t == topic(b"pump"):
        handle_command("pump", msg.decode())
    elif t == topic(b"cal"):
        calibrate(msg)


def connect_mqtt():
    global client

    try:
        if client:
            client.sock.close()
    except Exception:
        pass

    client = MQTTClient(
        CLIENT_ID,
        BROKER,
        keepalive=60
    )

    client.set_callback(on_message)
    client.connect()

    if USE_LORA_GATEWAY:
        client.subscribe(topic(b"lora/downlink"))
        send_status_uplink()
        print("MQTT Connected (LoRa Gateway Mode)!")
    else:
        client.subscribe(topic(b"pump"))
        client.subscribe(topic(b"pump_mode"))
        client.subscribe(topic(b"cal"))
        client.publish(topic(b"mode_state"), pump_mode.encode(), retain=True)
        state = b"ON" if relay.value() else b"OFF"
        client.publish(topic(b"pump_state"), state, retain=True)
        publish_cal_state("Ready")
        print("MQTT Connected (Direct Mode)!")


def connect_with_retry():
    while True:
        try:
            connect_mqtt()
            return
        except Exception as e:
            print("MQTT connection failed:", e)
            time.sleep(3)


def publish(name, value):
    client.publish(
        topic(name),
        str(value).encode()
    )


def build_alerts(ph, ec, water, battery, wtemp=None):
    a = []
    if ph < PH_MIN:
        a.append({"code": "ph_low", "level": "warn",
                  "msg": "pH too low (%.2f). Target %.1f to %.1f" % (ph, PH_MIN, PH_MAX)})
    elif ph > PH_MAX:
        a.append({"code": "ph_high", "level": "warn",
                  "msg": "pH too high (%.2f). Target %.1f to %.1f" % (ph, PH_MIN, PH_MAX)})
    if ec < EC_MIN:
        a.append({"code": "ec_low", "level": "warn",
                  "msg": "EC low (%.2f mS/cm). Add nutrients" % ec})
    elif ec > EC_HIGH:
        a.append({"code": "ec_high", "level": "warn",
                  "msg": "EC high (%.2f mS/cm). Dilute with water" % ec})
    if wtemp is not None:
        if wtemp < WATER_TEMP_MIN:
            a.append({"code": "wtemp_low", "level": "warn",
                      "msg": "Water temp too low (%.1f C). Target %.0f to %.0f C" % (wtemp, WATER_TEMP_MIN, WATER_TEMP_MAX)})
        elif wtemp > WATER_TEMP_MAX:
            a.append({"code": "wtemp_high", "level": "warn",
                      "msg": "Water temp too high (%.1f C). Target %.0f to %.0f C" % (wtemp, WATER_TEMP_MIN, WATER_TEMP_MAX)})
    if water < 10:
        a.append({"code": "water_empty", "level": "bad",
                  "msg": "Water tank almost empty (%d%%)" % water})
    elif water < WATER_LOW:
        a.append({"code": "water_low", "level": "warn",
                  "msg": "Water level low (%d%%)" % water})
    if battery < BATTERY_LOW:
        a.append({"code": "battery_low", "level": "bad",
                  "msg": "Battery low (%d%%)" % battery})
    return a


def publish_alerts(alerts):
    global last_alerts
    payload = ujson.dumps(alerts)
    if payload != last_alerts:
        client.publish(topic(b"alerts"), payload.encode(), retain=True)
        last_alerts = payload
        print("Alerts:", payload)


load_cal()
connect_with_retry()

last_publish = time.ticks_ms()
last_ping = time.ticks_ms()


def read_average(sensor, samples=10):
    total = 0
    for _ in range(samples):
        total += sensor.read()
        time.sleep_ms(20)
    return total / samples


# ---------- Main Loop ----------

while True:
    try:
        client.check_msg()

        now = time.ticks_ms()

        if time.ticks_diff(now, last_ping) >= PING_EVERY_MS:
            client.ping()
            last_ping = now

        if time.ticks_diff(now, last_publish) >= PUBLISH_EVERY_MS:
            last_publish = now

            dht.measure()
            temperature = dht.temperature()
            humidity = dht.humidity()

            if ds_devices:
                ds_sensor.convert_temp()
                time.sleep_ms(750)
                wt = ds_sensor.read_temp(ds_devices[0])
                if wt is not None:
                    water_temp = round(wt, 1)
            else:
                print("DS18B20 not detected")

            ph = round((read_average(ph_sensor) / 4095) * 14, 2)
            ph = ph_calibrated(ph)

            battery_v = battery_voltage()
            battery = battery_percent(battery_v)
            water = int((read_average(water_sensor) / 4095) * 100)

            comp_temp = water_temp if water_temp is not None else temperature
            ec = ec_value(comp_temp)
            tds = int(ec * 1000 * TDS_FACTOR)

            # Automatic Pump Control
            if pump_mode == "AUTO":
                if water < WATER_LOW and not relay.value():
                    print("AUTO: Pump ON")
                    relay.value(1)
                elif water >= WATER_OK and relay.value():
                    print("AUTO: Pump OFF")
                    relay.value(0)

            print("-------------------------")
            print("Air Temp =", temperature, "| Water Temp =", water_temp)
            print("Humidity =", humidity, "| pH =", ph)
            print("EC =", ec, "mS/cm | TDS =", tds, "ppm")
            print("Water =", water, "% | Battery =", battery, "%% (%.2f V)" % battery_v)
            print("Pump =", "ON" if relay.value() else "OFF", "| Mode =", pump_mode)
            print("-------------------------")

            if USE_LORA_GATEWAY:
                packet = {
                    "node_id": NODE_ID,
                    "temp": temperature,
                    "humidity": humidity,
                    "ph": ph,
                    "ec": ec,
                    "water": water,
                    "battery": battery,
                    "battery_v": battery_v,
                    "pump_state": "ON" if relay.value() else "OFF",
                    "mode_state": pump_mode,
                    "cal_state": cal_state_dict()
                }
                if water_temp is not None:
                    packet["water_temp"] = water_temp

                send_lora_uplink(packet)
            else:
                publish(b"temp", temperature)
                publish(b"humidity", humidity)
                if water_temp is not None:
                    publish(b"water_temp", water_temp)
                publish(b"ph", ph)
                publish(b"battery", battery)
                publish(b"battery_v", battery_v)
                publish(b"water", water)
                publish(b"ec", ec)
                publish(b"tds", tds)
                publish(b"pump_state", "ON" if relay.value() else "OFF")
                publish_alerts(build_alerts(ph, ec, water, battery, water_temp))

            # Deep sleep between readings (only when the pump is idle in AUTO mode)
            if DEEP_SLEEP and pump_mode == "AUTO" and not relay.value():
                client.check_msg()
                time.sleep(1)
                client.disconnect()
                print("Deep sleep for", SLEEP_SECONDS, "s")
                machine.deepsleep(SLEEP_SECONDS * 1000)

    except Exception as e:
        print("Error:", e)
        print("Reconnecting MQTT...")
        time.sleep(2)
        connect_with_retry()

    time.sleep_ms(100)
