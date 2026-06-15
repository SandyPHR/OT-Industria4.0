#!/usr/bin/env python3
import os
import json
import time
import socket
from datetime import datetime

import paho.mqtt.client as mqtt
from influxdb_client import InfluxDBClient, Point, WritePrecision
from influxdb_client.client.write_api import SYNCHRONOUS

MQTT_HOST = os.getenv("MQTT_HOST", "mosquitto")
MQTT_PORT = int(os.getenv("MQTT_PORT", "1883"))
MQTT_TOPIC = os.getenv("MQTT_TOPIC", "ot/plc/status")

# Configuración InfluxDB OT (original)
INFLUX_URL = os.getenv("INFLUX_URL", "http://influxdb:8086")

INFLUX_TOKEN = os.getenv("INFLUX_TOKEN", "super-token-ot-it")
INFLUX_ORG = os.getenv("INFLUX_ORG", "ot-it-org")
INFLUX_BUCKET = os.getenv("INFLUX_BUCKET", "plc_bucket")

# Configuración InfluxDB IT (nuevo)
INFLUX_URL_IT   = os.getenv("INFLUX_URL_IT", "http://192.168.10.3:8086")
INFLUX_TOKEN_IT = os.getenv("TOKEN_IT")
INFLUX_ORG_IT = os.getenv("TU_ORG_IT")
INFLUX_BUCKET_IT = os.getenv("plc_bucket_it")

CLIENT_ID = f"it-writer-influx-{socket.gethostname()}"

print(f"[config] MQTT {MQTT_HOST}:{MQTT_PORT} topic={MQTT_TOPIC}")
print(f"[config] Influx OT {INFLUX_URL} org={INFLUX_ORG} bucket={INFLUX_BUCKET}")
print(f"[config] Influx IT {INFLUX_URL_IT} org={INFLUX_ORG_IT} bucket={INFLUX_BUCKET_IT}")

# Clientes de Influx para ambos servidores
client_influx_ot = InfluxDBClient(url=INFLUX_URL, token=INFLUX_TOKEN, org=INFLUX_ORG)
write_api_ot = client_influx_ot.write_api(write_options=SYNCHRONOUS)

client_influx_it = InfluxDBClient(url=INFLUX_URL_IT, token=INFLUX_TOKEN_IT, org=INFLUX_ORG_IT)
write_api_it = client_influx_it.write_api(write_options=SYNCHRONOUS)


def on_connect(client, userdata, flags, rc):
    print(f"[mqtt] conectado rc={rc}, suscribiendo a {MQTT_TOPIC}")
    client.subscribe(MQTT_TOPIC, qos=0)


def write_to_influx(write_api, bucket, org, data, ts, server_name):
    """Función auxiliar para escribir datos a InfluxDB"""
    try:
        source = data.get("source", "unknown")
        inputs = data.get("inputs", {})
        outputs = data.get("outputs", {})

        def b(section, name):
            return int(bool(section.get(name, False)))

        p = (
            Point("plc_status")
            .tag("source", source)
            .field("BotonArranque", b(inputs, "BotonArranque"))
            .field("BotonParo", b(inputs, "BotonParo"))
            .field("SensorExtendido", b(inputs, "SensorExtendido"))
            .field("SensorRetraido", b(inputs, "SensorRetraido"))
            .field("SalidaExtendido", b(outputs, "SalidaExtendido"))
            .field("SalidaRetraido", b(outputs, "SalidaRetraido"))
            .time(ts, WritePrecision.NS)
        )

        write_api.write(bucket=bucket, org=org, record=p)
        print(f"[influx-bridge] mqtt -> {server_name}:plc_status source={source}")
        return True
    except Exception as e:
        print(f"[influx-bridge] error escribiendo en {server_name}: {e}")
        return False


def on_message(client, userdata, msg):
    try:
        payload_str = msg.payload.decode("utf-8", errors="ignore")
        data = json.loads(payload_str)
    except Exception as e:
        print(f"[influx-bridge] payload no es JSON: {e} -> {msg.payload!r}")
        return

    try:
        ts_str = data.get("timestamp")
        if ts_str:
            # Soporta timestamp con 'Z'
            ts = datetime.fromisoformat(ts_str.replace("Z", "+00:00"))
        else:
            ts = datetime.utcnow()

        # Escribir en ambos servidores InfluxDB
        success_ot = write_to_influx(write_api_ot, INFLUX_BUCKET, INFLUX_ORG, data, ts, "influx-ot")
        success_it = write_to_influx(write_api_it, INFLUX_BUCKET_IT, INFLUX_ORG_IT, data, ts, "influx-it")
        
        if success_ot and success_it:
            print(f"[influx-bridge] datos escritos en ambos servidores InfluxDB")
        else:
            print(f"[influx-bridge] advertencia: fallo en uno o más servidores InfluxDB")

    except Exception as e:
        print(f"[influx-bridge] error procesando mensaje: {e}")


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