# Hydroponic IoT - UDP to MQTT Gateway

import socket
import json
import paho.mqtt.client as mqtt

# ---------- Settings ----------

HOST = "127.0.0.1"
PORT = 5005

BROKER = "broker.hivemq.com"
MQTT_PORT = 1883
PREFIX = "hydro_amjed"

# ---------- MQTT ----------

mqtt_client = mqtt.Client(
    mqtt.CallbackAPIVersion.VERSION2,
    client_id="hydro_gateway_amjed"
)

def on_connect(client, userdata, flags, reason_code, properties):
    if reason_code.is_failure:
        print("MQTT connection failed:", reason_code)
    else:
        print("MQTT Connected!")

mqtt_client.on_connect = on_connect

mqtt_client.connect(BROKER, MQTT_PORT, 60)
mqtt_client.loop_start()

# ---------- UDP ----------

sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
sock.bind((HOST, PORT))

print("Gateway listening on UDP port", PORT)

# ---------- Receive and Publish ----------

while True:
    try:
        packet, address = sock.recvfrom(4096)
        data = json.loads(packet.decode("utf-8"))
        # ---------- Generate Alerts ----------
        alerts = []

        ph = float(data.get("ph", 0))
        ec = float(data.get("ec", 0))
        water = float(data.get("water", 0))
        battery = float(data.get("battery", 0))

        if ph < 5.5:
            alerts.append({
                "level": "warning",
                "msg": f"pH too low ({ph:.2f}). Target 5.5 to 6.5"
            })
        elif ph > 6.5:
            alerts.append({
                "level": "warning",
                "msg": f"pH too high ({ph:.2f}). Target 5.5 to 6.5"
            })

        if ec < 1.2:
            alerts.append({
                "level": "warning",
                "msg": f"EC low ({ec:.2f} mS/cm). Add nutrients"
            })
        elif ec > 2.4:
            alerts.append({
                "level": "warning",
                "msg": f"EC high ({ec:.2f} mS/cm). Dilute with water"
            })

        if water < 20:
            alerts.append({
                "level": "critical",
                "msg": f"Water tank almost empty ({water:.0f}%)"
            })

        if battery < 20:
            alerts.append({
                "level": "critical",
                "msg": f"Battery low ({battery:.0f}%)"
            })

        # Publish alerts to MQTT
        if mqtt_client.is_connected():
            mqtt_client.publish(
                PREFIX + "/alerts",
                json.dumps(alerts),
                qos=1,
                retain=True
            )
        # Calculate simulated TDS from EC
        if "ec" in data:
            data["tds"] = round(float(data["ec"]) * 500)

        print("---------------------------")
        print("Gateway - Packet Received")
        print("Node:", data["node_id"])

        for key in [
            "temp",
            "humidity",
            "water_temp",
            "ph",
            "ec",
            "water",
            "tds",
            "battery"
        ]:
            if key not in data:
                continue

            topic = PREFIX + "/" + key
            value = str(data[key])

            if mqtt_client.is_connected():
                info = mqtt_client.publish(
                    topic,
                    value,
                    qos=1
                )

                if info.rc == mqtt.MQTT_ERR_SUCCESS:
                    print("MQTT queued:", topic, value)
                else:
                    print("MQTT publish failed:", topic, info.rc)
            else:
                print("MQTT disconnected,, skipped:", topic)

        print("---------------------------")

    except (ValueError, KeyError, UnicodeDecodeError) as e:
        print("Invalid packet:", e)

    except KeyboardInterrupt:
        print("Gateway stopped")
        break

sock.close()
mqtt_client.loop_stop()
mqtt_client.disconnect()