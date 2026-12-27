# Hydroponic IoT - LoRa Gateway (Wokwi ESP32 + UDP Node -> MQTT Dashboard)

import socket
import json
import threading
import paho.mqtt.client as mqtt

# ---------- Settings ----------

HOST = "127.0.0.1"
PORT = 5005

BROKER = "broker.hivemq.com"
MQTT_PORT = 1883
PREFIX = "hydro_amjed"

LORA_UPLINK_TOPIC = PREFIX + "/lora/uplink"
LORA_DOWNLINK_TOPIC = PREFIX + "/lora/downlink"

WATER_LOW = 40
WATER_OK = 80
WATER_TEMP_MIN = 18.0
WATER_TEMP_MAX = 24.0

state_lock = threading.Lock()
pump_mode = "AUTO"
pump_on = False
last_udp_addr = None
last_alerts_json = None
last_pump_state = None
last_mode_state = None
last_cal_json = None
last_node_id = None

# ---------- UDP Socket (for local LoRa/node.py simulation) ----------

sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
sock.bind((HOST, PORT))


def send_udp_downlink():
    if last_udp_addr is None:
        return
    try:
        cmd = json.dumps({"pump_mode": pump_mode, "pump": pump_on}).encode("utf-8")
        sock.sendto(cmd, last_udp_addr)
    except OSError as e:
        print("UDP downlink failed:", e)


def send_lora_downlink(client, cmd, value):
    payload = json.dumps({"cmd": cmd, "value": value})
    if client.is_connected():
        client.publish(LORA_DOWNLINK_TOPIC, payload, qos=1)
        print("LoRa Downlink ->", payload)


def publish_retained_if_changed(client, subtopic, value, prev_value):
    if value != prev_value and client.is_connected():
        client.publish(PREFIX + "/" + subtopic, value, qos=1, retain=True)
        return value
    return prev_value


# ---------- Alerts ----------

def build_alerts(data):
    alerts = []

    if "ph" in data:
        ph = float(data["ph"])
        if ph < 5.5:
            alerts.append({
                "code": "ph_low",
                "level": "warn",
                "msg": f"pH too low ({ph:.2f}). Target 5.5 to 6.5"
            })
        elif ph > 6.5:
            alerts.append({
                "code": "ph_high",
                "level": "warn",
                "msg": f"pH too high ({ph:.2f}). Target 5.5 to 6.5"
            })

    if "ec" in data:
        ec = float(data["ec"])
        if ec < 1.2:
            alerts.append({
                "code": "ec_low",
                "level": "warn",
                "msg": f"EC low ({ec:.2f} mS/cm). Add nutrients"
            })
        elif ec > 2.4:
            alerts.append({
                "code": "ec_high",
                "level": "warn",
                "msg": f"EC high ({ec:.2f} mS/cm). Dilute with water"
            })

    if "water_temp" in data:
        wt = float(data["water_temp"])
        if wt < WATER_TEMP_MIN:
            alerts.append({
                "code": "wtemp_low",
                "level": "warn",
                "msg": f"Water temperature too low ({wt:.1f} °C). Target 18 to 24 °C"
            })
        elif wt > WATER_TEMP_MAX:
            alerts.append({
                "code": "wtemp_high",
                "level": "warn",
                "msg": f"Water temperature too high ({wt:.1f} °C). Target 18 to 24 °C"
            })

    if "water" in data:
        water = float(data["water"])
        if water < 10:
            alerts.append({
                "code": "water_empty",
                "level": "bad",
                "msg": f"Water tank almost empty ({water:.0f}%)"
            })
        elif water < WATER_LOW:
            alerts.append({
                "code": "water_low",
                "level": "warn",
                "msg": f"Water level low ({water:.0f}%)"
            })

    if "battery" in data:
        battery = float(data["battery"])
        if battery < 20:
            alerts.append({
                "code": "battery_low",
                "level": "bad",
                "msg": f"Battery low ({battery:.0f}%)"
            })

    return alerts


# ---------- Process Incoming LoRa Packet (from Wokwi OR UDP Node) ----------

def handle_uplink_packet(client, data, source):
    global pump_mode, pump_on
    global last_alerts_json, last_pump_state, last_mode_state, last_cal_json, last_node_id

    with state_lock:
        node_id = str(data.get("node_id", "unknown"))

        # Track and publish active node ID
        last_node_id = publish_retained_if_changed(client, "node_id", node_id, last_node_id)

        # Sync node-reported pump/mode/calibration state (e.g. from Wokwi ESP32)
        if "mode_state" in data and data["mode_state"] in ("AUTO", "MANUAL"):
            pump_mode = data["mode_state"]
            last_mode_state = publish_retained_if_changed(client, "mode_state", pump_mode, last_mode_state)

        if "pump_state" in data and data["pump_state"] in ("ON", "OFF"):
            pump_on = data["pump_state"] == "ON"
            last_pump_state = publish_retained_if_changed(client, "pump_state", data["pump_state"], last_pump_state)

        if "cal_state" in data and isinstance(data["cal_state"], dict):
            cal_json = json.dumps(data["cal_state"])
            last_cal_json = publish_retained_if_changed(client, "cal_state", cal_json, last_cal_json)

        # Calculate TDS from EC (500 ppm per mS/cm)
        if "ec" in data:
            data["tds"] = round(float(data["ec"]) * 500)

        # Only run gateway-side alerts if this packet carries sensor readings
        sensor_keys = ("temp", "humidity", "water_temp", "ph", "ec", "tds", "water", "battery", "battery_v")
        has_sensors = any(k in data for k in sensor_keys)

        if has_sensors:
            alerts_json = json.dumps(build_alerts(data))
            last_alerts_json = publish_retained_if_changed(client, "alerts", alerts_json, last_alerts_json)

            # Gateway-side AUTO pump control for nodes that don't report pump_state (e.g. LoRa/node.py)
            if "pump_state" not in data and pump_mode == "AUTO" and "water" in data:
                water = float(data["water"])
                if water < WATER_LOW and not pump_on:
                    pump_on = True
                    last_pump_state = publish_retained_if_changed(client, "pump_state", "ON", last_pump_state)
                    send_udp_downlink()
                elif water >= WATER_OK and pump_on:
                    pump_on = False
                    last_pump_state = publish_retained_if_changed(client, "pump_state", "OFF", last_pump_state)
                    send_udp_downlink()

        print("---------------------------")
        print(f"Gateway - LoRa Packet Received ({source})")
        print("Node:", node_id)

        for key in sensor_keys:
            if key not in data:
                continue

            topic = PREFIX + "/" + key
            value = str(data[key])

            if client.is_connected():
                info = client.publish(topic, value, qos=1)
                if info.rc == mqtt.MQTT_ERR_SUCCESS:
                    print("MQTT -> Dashboard:", topic, "=", value)
                else:
                    print("MQTT publish failed:", topic, info.rc)
            else:
                print("MQTT disconnected, skipped:", topic)

        print("---------------------------")


# ---------- MQTT Callbacks ----------

mqtt_client = mqtt.Client(
    mqtt.CallbackAPIVersion.VERSION2,
    client_id="hydro_gateway_amjed"
)


def on_connect(client, userdata, flags, reason_code, properties):
    if reason_code.is_failure:
        print("MQTT connection failed:", reason_code)
        return

    print("MQTT Connected!")
    client.subscribe([
        (LORA_UPLINK_TOPIC, 1),
        (PREFIX + "/pump_mode", 1),
        (PREFIX + "/pump", 1),
        (PREFIX + "/cal", 1),
    ])
    print("Listening for Wokwi LoRa packets on:", LORA_UPLINK_TOPIC)
    client.publish(PREFIX + "/mode_state", pump_mode, qos=1, retain=True)
    client.publish(PREFIX + "/pump_state", "ON" if pump_on else "OFF", qos=1, retain=True)


def on_message(client, userdata, msg):
    global pump_mode, pump_on, last_mode_state, last_pump_state
    topic = msg.topic
    payload = msg.payload.decode("utf-8", errors="ignore").strip()

    # 1. Uplink LoRa packet from Wokwi ESP32
    if topic == LORA_UPLINK_TOPIC:
        try:
            data = json.loads(payload)
            handle_uplink_packet(client, data, source="Wokwi LoRa")
        except (ValueError, TypeError) as e:
            print("Invalid Wokwi LoRa packet:", e)
        return

    # 2. Downlink commands from Web Dashboard -> forward to Wokwi ESP32 & UDP Node
    if topic == PREFIX + "/pump_mode" and payload in ("AUTO", "MANUAL"):
        with state_lock:
            pump_mode = payload
            last_mode_state = publish_retained_if_changed(client, "mode_state", pump_mode, last_mode_state)
            send_udp_downlink()
        send_lora_downlink(client, "pump_mode", payload)

    elif topic == PREFIX + "/pump" and payload in ("ON", "OFF"):
        with state_lock:
            if pump_mode == "MANUAL":
                pump_on = payload == "ON"
                last_pump_state = publish_retained_if_changed(client, "pump_state", payload, last_pump_state)
                send_udp_downlink()
        send_lora_downlink(client, "pump", payload)

    elif topic == PREFIX + "/cal" and payload:
        send_lora_downlink(client, "cal", payload)


mqtt_client.on_connect = on_connect
mqtt_client.on_message = on_message

mqtt_client.connect(BROKER, MQTT_PORT, 60)
mqtt_client.loop_start()

print("Gateway listening on UDP port", PORT, "and MQTT LoRa link")

# ---------- UDP Loop (local LoRa/node.py) ----------

while True:
    try:
        packet, address = sock.recvfrom(4096)
        with state_lock:
            last_udp_addr = address
        data = json.loads(packet.decode("utf-8"))
        handle_uplink_packet(mqtt_client, data, source="UDP Node")

    except (ValueError, KeyError, UnicodeDecodeError) as e:
        print("Invalid UDP packet:", e)

    except KeyboardInterrupt:
        print("Gateway stopped")
        break

sock.close()
mqtt_client.loop_stop()
mqtt_client.disconnect()
