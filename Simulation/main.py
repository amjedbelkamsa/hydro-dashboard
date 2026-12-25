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
BATTERY_LOW = 20               # %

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


# ---------- MQTT ----------

client = None


def topic(name):
    return PREFIX + b"/" + name


def set_pump(on):
    relay.value(1 if on else 0)

    state = b"ON" if on else b"OFF"

    print("Pump:", state)

    client.publish(
        topic(b"pump_state"),
        state,
        retain=True
    )


def on_message(t, msg):
    global pump_mode

    if t == topic(b"pump_mode"):

        if msg == b"AUTO":
            pump_mode = "AUTO"

        elif msg == b"MANUAL":
            pump_mode = "MANUAL"

        else:
            return

        print("Pump Mode:", pump_mode)

        client.publish(
            topic(b"mode_state"),
            pump_mode.encode(),
            retain=True
        )

    elif t == topic(b"pump"):

        if pump_mode == "MANUAL":

            if msg == b"ON":
                set_pump(True)

            elif msg == b"OFF":
                set_pump(False)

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

    client.subscribe(topic(b"pump"))
    client.subscribe(topic(b"pump_mode"))
    client.subscribe(topic(b"cal"))

    client.publish(
        topic(b"mode_state"),
        pump_mode.encode(),
        retain=True
    )

    state = b"ON" if relay.value() else b"OFF"

    client.publish(
        topic(b"pump_state"),
        state,
        retain=True
    )

    publish_cal_state("Ready")

    print("MQTT Connected!")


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


# ---------- Calibration, EC and alerts ----------

cal = {"ph_v4": None, "ph_v7": None, "ec_k": 1.0}
last_alerts = None
temperature = None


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
    # Same value as before until the two calibration points are saved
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


def publish_cal_state(msg):
    client.publish(
        topic(b"cal_state"),
        ujson.dumps({"ph": ph_is_calibrated(), "ec": cal["ec_k"] != 1.0, "msg": msg}).encode(),
        retain=True
    )


def calibrate(cmd):
    if cmd == b"PH4":
        cal["ph_v4"] = volts(ph_sensor)
        msg = "pH 4 point saved"
    elif cmd == b"PH7":
        cal["ph_v7"] = volts(ph_sensor)
        msg = "pH 7 point saved"
    elif cmd == b"EC":
        ec0 = ec_uncalibrated(volts(ec_sensor), temperature)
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


def build_alerts(ph, ec, water, battery):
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


# ---------- Start MQTT ----------

connect_with_retry()

last_publish = time.ticks_ms()
last_ping = time.ticks_ms()

# ---------- Average Sensor Readings ----------

def read_average(sensor, samples=10):
    total = 0

    for i in range(samples):
        total += sensor.read()
        time.sleep_ms(20)

    return total / samples
# ---------- Main Loop ----------

while True:

    try:

        client.check_msg()

        now = time.ticks_ms()

        # MQTT Keep Alive

        if time.ticks_diff(now, last_ping) >= PING_EVERY_MS:

            client.ping()
            last_ping = now
        
        # Read Sensors

        if time.ticks_diff(now, last_publish) >= PUBLISH_EVERY_MS:

            last_publish = now

            dht.measure()

            temperature = dht.temperature()
            humidity = dht.humidity()
            if ds_devices:
                ds_sensor.convert_temp()
                time.sleep_ms(750)

                water_temp = ds_sensor.read_temp(ds_devices[0])

                if water_temp is not None:
                    publish(b"water_temp", round(water_temp, 1))
                    print("Water Temperature =", water_temp)
            else:
                print("DS18B20 not detected")

            ph = round((read_average(ph_sensor) / 4095) * 14, 2)
            ph = ph_calibrated(ph)

            battery = int(
                (read_average(battery_sensor) / 4095) * 100
            )

            water = int(
                (read_average(water_sensor) / 4095) * 100
            )

            # Publish MQTT

            publish(b"temp", temperature)
            publish(b"humidity", humidity)
            publish(b"ph", ph)
            publish(b"battery", battery)
            publish(b"water", water)

            # Serial Monitor

            print("-------------------------")
            print("Temperature =", temperature)
            print("Humidity =", humidity)
            print("pH =", ph)
            print("Battery =", battery)
            print("Water Level =", water)
            print("-------------------------")

            # EC / TDS and alerts

            ec = ec_value(temperature)
            tds = int(ec * 1000 * TDS_FACTOR)

            publish(b"ec", ec)
            publish(b"tds", tds)

            print("EC =", ec, "mS/cm")
            print("TDS =", tds, "ppm")

            publish_alerts(build_alerts(ph, ec, water, battery))

# ---------- Automatic Pump Control ----------

            if pump_mode == "AUTO":

                if water < WATER_LOW and not relay.value():
                    print("AUTO: Pump ON")
                    set_pump(True)

                elif water >= WATER_OK and relay.value():
                    print("AUTO: Pump OFF")
                    set_pump(False)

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