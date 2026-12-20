from umqtt.simple import MQTTClient
import network
import time
import urandom
from machine import Pin, ADC
from dht import DHT22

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

# ---------- Hardware ----------

dht = DHT22(Pin(15))

ph_sensor = ADC(Pin(34))
battery_sensor = ADC(Pin(35))
water_sensor = ADC(Pin(32))

ph_sensor.atten(ADC.ATTN_11DB)
battery_sensor.atten(ADC.ATTN_11DB)
water_sensor.atten(ADC.ATTN_11DB)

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


# ---------- Start MQTT ----------

connect_with_retry()

last_publish = time.ticks_ms()
last_ping = time.ticks_ms()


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

            ph = round((ph_sensor.read() / 4095) * 14, 2)

            battery = int(
                (battery_sensor.read() / 4095) * 100
            )

            water = int(
                (water_sensor.read() / 4095) * 100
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

# ---------- Automatic Pump Control ----------

            if pump_mode == "AUTO":

                if water < WATER_LOW and not relay.value():
                    print("AUTO: Pump ON")
                    set_pump(True)

                elif water >= WATER_OK and relay.value():
                    print("AUTO: Pump OFF")
                    set_pump(False)

    except Exception as e:

        print("Error:", e)
        print("Reconnecting MQTT...")

        time.sleep(2)
        connect_with_retry()

    time.sleep_ms(100)