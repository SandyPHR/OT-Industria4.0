#!/usr/bin/env python3
import os
import json
import time
import socket
import sqlite3
from datetime import datetime

import paho.mqtt.client as mqtt

MQTT_HOST = os.getenv("MQTT_HOST", "mosquitto")
MQTT_PORT = int(os.getenv("MQTT_PORT", "1883"))
MQTT_TOPIC = os.getenv("MQTT_TOPIC", "ot/plc/status")

SQLITE_PATH = os.getenv("SQLITE_PATH", "/data/plc_data.db")

CLIENT_ID = f"it-writer-sqlite-{socket.gethostname()}"

print(f"[config] MQTT {MQTT_HOST}:{MQTT_PORT} topic={MQTT_TOPIC}")
print(f"[config] SQLite DB: {SQLITE_PATH}")


def init_db():
    os.makedirs(os.path.dirname(SQLITE_PATH), exist_ok=True)
    conn = sqlite3.connect(SQLITE_PATH)
    cur = conn.cursor()
    cur.execute(
        """
        CREATE TABLE IF NOT EXISTS plc_events (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            ts TEXT NOT NULL,
            source TEXT NOT NULL,
            BotonArranque   INTEGER,
            BotonParo       INTEGER,
            SensorExtendido INTEGER,
            SensorRetraido  INTEGER,
            SalidaExtendido INTEGER,
            SalidaRetraido  INTEGER
        )
        """
    )
    conn.commit()
    return conn


conn = init_db()
cur = conn.cursor()


def on_connect(client, userdata, flags, rc):
    print(f"[mqtt] conectado rc={rc}, suscribiendo a {MQTT_TOPIC}")
    client.subscribe(MQTT_TOPIC, qos=0)


def on_message(client, userdata, msg):
    global conn, cur
    try:
        payload_str = msg.payload.decode("utf-8", errors="ignore")
        data = json.loads(payload_str)
    except Exception as e:
        print(f"[sqlite-bridge] payload no es JSON: {e} -> {msg.payload!r}")
        return

    try:
        ts = data.get("timestamp") or datetime.utcnow().isoformat() + "Z"
        source = data.get("source", "unknown")
        inputs = data.get("inputs", {})
        outputs = data.get("outputs", {})

        def b(section, name):
            return int(bool(section.get(name, False)))

        row = (
            ts,
            source,
            b(inputs, "BotonArranque"),
            b(inputs, "BotonParo"),
            b(inputs, "SensorExtendido"),
            b(inputs, "SensorRetraido"),
            b(outputs, "SalidaExtendido"),
            b(outputs, "SalidaRetraido"),
        )

        cur.execute(
            """
            INSERT INTO plc_events
            (ts, source, BotonArranque, BotonParo, SensorExtendido, SensorRetraido, SalidaExtendido, SalidaRetraido)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            row,
        )
        conn.commit()
        print(f"[sqlite-bridge] insert row ts={ts} source={source}")
    except Exception as e:
        print(f"[sqlite-bridge] error insertando en SQLite: {e}")
        try:
            conn.close()
        except:
            pass
        conn = init_db()
        cur = conn.cursor()


def main():
    client = mqtt.Client(client_id=CLIENT_ID)
    client.on_connect = on_connect
    client.on_message = on_message

    while True:
        try:
            print(f"[mqtt] conectando a {MQTT_HOST}:{MQTT_PORT}...")
            client.connect(MQTT_HOST, MQTT_PORT, keepalive=30)
            client.loop_forever()
        except Exception as e:
            print(f"[mqtt] error conexión, reintento en 3s: {e}")
            time.sleep(3)


if __name__ == "__main__":
    main()