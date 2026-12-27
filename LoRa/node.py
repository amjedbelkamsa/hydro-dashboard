# ==========================================
# Hydroponic IoT - LoRa Node
# Phase 1: Packet Simulation (with realistic drift & pump feedback)
# ==========================================

import time
import json
import random
import socket

NODE_ID = "hydro_node_01"

SEND_INTERVAL = 5  # seconds
GATEWAY_HOST = "127.0.0.1"
GATEWAY_PORT = 5005

sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
sock.setblocking(False)


def clamp(v, lo, hi):
    return max(lo, min(hi, v))


# ---------- Create Packet ----------

def create_packet(temp, humidity, water_temp,
                  ph, ec, water, battery):
    battery_v = round(3.0 + (battery / 100.0) * 1.2, 2)
    packet = {
        "node_id": NODE_ID,
        "temp": round(temp, 1),
        "humidity": round(humidity, 1),
        "water_temp": round(water_temp, 1),
        "ph": round(ph, 2),
        "ec": round(ec, 2),
        "water": round(water),
        "battery": round(battery),
        "battery_v": battery_v
    }
    return json.dumps(packet)


# ---------- Simulated Send & Downlink Check ----------

def send_packet(packet):
    sock.sendto(
        packet.encode("utf-8"),
        (GATEWAY_HOST, GATEWAY_PORT)
    )
    print("---------------------------")
    print("Node - Packet Sent")
    print(packet)
    print("---------------------------")


def check_downlink(pump_on):
    while True:
        try:
            raw, _ = sock.recvfrom(1024)
            cmd = json.loads(raw.decode("utf-8"))
            if "pump" in cmd:
                pump_on = bool(cmd["pump"])
                print("Node - Downlink received: pump =", "ON" if pump_on else "OFF")
        except (BlockingIOError, OSError):
            break
        except (ValueError, UnicodeDecodeError):
            break
    return pump_on


# ---------- Main Loop ----------

temperature = 24.5
humidity = 62.0
water_temperature = 21.5
ph = 6.0
ec = 1.75
water = 68.0
battery = 92.0
pump_on = False

try:
    while True:
        pump_on = check_downlink(pump_on)

        # Gentle realistic drift
        temperature = clamp(temperature + random.uniform(-0.3, 0.3), 18.0, 34.0)
        humidity = clamp(humidity + random.uniform(-1.0, 1.0), 40.0, 85.0)
        water_temperature = clamp(water_temperature + random.uniform(-0.15, 0.15), 16.0, 28.0)
        ph = clamp(ph + random.uniform(-0.05, 0.05), 5.0, 7.2)
        ec = clamp(ec + random.uniform(-0.04, 0.04), 0.9, 2.8)

        # Water rises when pump is ON, otherwise slowly drops
        if pump_on:
            water = clamp(water + random.uniform(4.0, 7.0), 0.0, 100.0)
        else:
            water = clamp(water - random.uniform(1.0, 2.5), 0.0, 100.0)

        # Slow simulated battery drain
        battery = clamp(battery - 0.05, 5.0, 100.0)

        packet = create_packet(
            temperature,
            humidity,
            water_temperature,
            ph,
            ec,
            water,
            battery
        )
        send_packet(packet)
        time.sleep(SEND_INTERVAL)

except KeyboardInterrupt:
    print("Node stopped")
finally:
    sock.close()
