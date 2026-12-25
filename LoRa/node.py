# ==========================================
# Hydroponic IoT - LoRa Node
# Phase 1: Packet Simulation
# ==========================================

import time
import json
import socket

NODE_ID = "hydro_node_01"

SEND_INTERVAL = 5  # seconds
GATEWAY_HOST = "127.0.0.1"
GATEWAY_PORT = 5005

sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)

# ---------- Create Packet ----------

def create_packet(temp, humidity, water_temp,
                  ph, ec, water, battery):

    packet = {
        "node_id": NODE_ID,
        "temp": temp,
        "humidity": humidity,
        "water_temp": water_temp,
        "ph": ph,
        "ec": ec,
        "water": water,
        "battery": battery
    }

    return json.dumps(packet)


# ---------- Simulated Send ----------

def send_packet(packet):

    sock.sendto(
        packet.encode("utf-8"),
        (GATEWAY_HOST, GATEWAY_PORT)
    )

    print("---------------------------")
    print("Node - Packet Sent")
    print(packet)
    print("---------------------------")
    # ---------- Main Loop ----------

while True:

    # Test values (simulation only)
    temperature = 25.0
    humidity = 60.0
    water_temperature = 23.0
    ph = 6.0
    ec = 1.5
    water = 75
    battery = 90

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