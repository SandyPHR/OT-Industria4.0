import json, os, time, random, socket
import paho.mqtt.client as mqtt
from datetime import datetime
import logging

# ===== Env =====
# Acepta ambas variables de entorno: MQTT_HOST o MQTT_BROKER
MQTT_HOST = os.getenv("MQTT_HOST", os.getenv("MQTT_BROKER", "mosquitto"))
MQTT_PORT = int(os.getenv("MQTT_PORT", "1883"))
MQTT_TOPIC = os.getenv("MQTT_TOPIC", "ot/plc/status")
READ_INTERVAL = float(os.getenv("READ_INTERVAL", "2"))

PLC_IP = os.getenv("PLC_IP", "192.168.100.3")
PLC_RACK = int(os.getenv("PLC_RACK", "0"))
PLC_SLOT = int(os.getenv("PLC_SLOT", "1")) 

# modos: "sim", "real" o vacío (auto)
PLC_MODE = os.getenv("PLC_MODE", "").lower()

SIMULATE_IF_NO_PLC = os.getenv("SIMULATE_IF_NO_PLC", "1") == "1"

# Logging
logging.basicConfig(level=logging.INFO, format="%(asctime)s - %(levelname)s - %(message)s")
logger = logging.getLogger("plc-reader")

# Etiquetas / tags para inputs/outputs (mapa de bits)
TAGS = {
    "inputs": {
        "BotonArranque": {"bit": 0, "desc": "BotonArranque (%I0.0)"},
        "BotonParo": {"bit": 1, "desc": "BotonParo (%I0.1)"},
        "SensorExtendido": {"bit": 3, "desc": "SensorExtendido (%I0.3)"},
        "SensorRetraido": {"bit": 2, "desc": "SensorRetraido (%I0.2)"},
    },
    "outputs": {
        "SalidaExtendido": {"bit": 0, "desc": "SalidaExtendido (%Q0.0)"},
        "SalidaRetraido": {"bit": 1, "desc": "SalidaRetraido (%Q0.1)"},
    }
}

# ===== PLC (opcional) =====
snap7 = None
client = None

def plc_connect():
    global snap7, client
    try:
        import snap7
        from snap7.client import Client
        logger.info("creating snap7 client")
        client = Client()
        logger.info(f"connecting to {PLC_IP}:102 rack {PLC_RACK} slot {PLC_SLOT}")
        client.connect(PLC_IP, PLC_RACK, PLC_SLOT)
        return client.get_connected()
    except Exception as e:
        logger.warning(f"[plc] No se pudo conectar al PLC ({PLC_IP}): {e}")
        return False

def plc_read_payload():
    """
    Lee estados desde el PLC si está conectado (I/O areas) y devuelve
    un payload simplificado con solo los estados de inputs y outputs.
    """
    try:
        # Si el cliente dispone de read_area (snap7), leemos I/O
        if client is not None and hasattr(client, "read_area"):
            try:
                from snap7.types import Areas
                inputs_raw = client.read_area(Areas.PE, 0, 0, 1)  # %I0..%I7
                outputs_raw = client.read_area(Areas.PA, 0, 0, 1)  # %Q0..%Q7
                ib = inputs_raw[0]
                qb = outputs_raw[0]

                inputs = {
                    key: bool(ib & (1 << TAGS["inputs"][key]["bit"]))
                    for key in TAGS["inputs"]
                }
                outputs = {
                    key: bool(qb & (1 << TAGS["outputs"][key]["bit"]))
                    for key in TAGS["outputs"]
                }

                payload = {
                    "timestamp": datetime.utcnow().isoformat() + "Z",
                    "source": "plc",
                    "inputs": inputs,
                    "outputs": outputs
                }
                return payload
            except Exception as e:
                # Si falla la lectura por áreas, intentamos fallback a DB
                logger.warning(f"Fallo lectura I/O por áreas, intentando DB fallback: {e}")

        # Fallback / legacy: lee DB1, byte 0
        db_number = 1
        start = 0
        size = 1
        data = client.db_read(db_number, start, size)  # bytes
        byte0 = data[0]
        ib = byte0
        qb = 0

        inputs = {
            key: bool(ib & (1 << TAGS["inputs"][key]["bit"]))
            for key in TAGS["inputs"]
        }
        outputs = {
            key: bool(qb & (1 << TAGS["outputs"][key]["bit"]))
            for key in TAGS["outputs"]
        }

        payload = {
            "timestamp": datetime.utcnow().isoformat() + "Z",
            "source": "plc",
            "inputs": inputs,
            "outputs": outputs
        }
        return payload
    except Exception as e:
        raise RuntimeError(f"Error leyendo PLC: {e}")

# ===== MQTT =====
def mqtt_connect():
    c = mqtt.Client(client_id=f"plc-reader-{socket.gethostname()}")
    c.connect(MQTT_HOST, MQTT_PORT, keepalive=30)
    return c

def main():
    print(f"[config] MQTT {MQTT_HOST}:{MQTT_PORT} topic={MQTT_TOPIC}")
    print(f"[config] PLC {PLC_IP} rack={PLC_RACK} slot={PLC_SLOT} interval={READ_INTERVAL}s")
    client_connected = False

    # ==============================
    #     SELECCIÓN DE MODO
    # ==============================
    if PLC_MODE == "sim":      # sim / real / "" (auto)
        print("[plc] PLC_MODE=sim → MODO SIMULADO FORZADO")
        use_plc = False

    elif PLC_MODE == "real":
        print("[plc] PLC_MODE=real → MODO REAL")
        use_plc = plc_connect()
        if not use_plc:
            print("[plc] No se pudo conectar al PLC en modo REAL. Saliendo.")
            return

    else:
        # modo automático
        use_plc = plc_connect()
        if not use_plc:
            if SIMULATE_IF_NO_PLC:
                print("[plc] No hay PLC → MODO SIMULADO (auto)")
                use_plc = False
            else:
                print("[plc] No hay PLC y simulación deshabilitada. Saliendo.")
                return

    print(f"[plc] modo={'REAL' if use_plc else 'SIMULADO'}")

    # MQTT:
    while True:
        try:
            mqttc = mqtt_connect()
            client_connected = True
            print("[mqtt] conectado")
            break
        except Exception as e:
            print(f"[mqtt] reintento en 2s: {e}")
            time.sleep(2)

    while True:
        try:
            if use_plc:
                payload = plc_read_payload()
            else:
                # SIMULADO: generamos un byte de entradas y otro de salidas
                ib = random.getrandbits(8)
                qb = random.getrandbits(8)

                inputs = {
                    key: bool(ib & (1 << TAGS["inputs"][key]["bit"]))
                    for key in TAGS["inputs"]
                }
                outputs = {
                    key: bool(qb & (1 << TAGS["outputs"][key]["bit"]))
                    for key in TAGS["outputs"]
                }

                payload = {
                    "timestamp": datetime.utcnow().isoformat() + "Z",
                    "source": "sim",
                    "inputs": inputs,
                    "outputs": outputs
                }

            mqttc.publish(MQTT_TOPIC, json.dumps(payload), qos=0, retain=False)
            print(f"[pub] {MQTT_TOPIC} -> {payload}")
        except Exception as e:
            print(f"[loop] error: {e}")

        time.sleep(READ_INTERVAL)

if __name__ == "__main__":
    main()