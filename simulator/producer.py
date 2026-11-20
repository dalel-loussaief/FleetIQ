"""Simulateur GPS FleetIQ : envoie des positions dans Kafka (topic vehicle-gps).

Config lue dans .env (racine du projet) :
  KAFKA_BOOTSTRAP_SERVERS_HOST  (défaut localhost:9092, pour un lancement depuis Windows)
  KAFKA_TOPIC_GPS               (défaut vehicle-gps)
  SIM_VEHICLE_COUNT             (défaut 5  -> VEH-001 ... VEH-005)
  SIM_INTERVAL_SECONDS          (défaut 1)
  SIM_INVALID_RATE              (défaut 0.06 : part de messages invalides)
  SIM_DUPLICATE_RATE            (défaut 0.02 : part de doublons d'event_id)

Usage :  python simulator/producer.py        (Ctrl+C pour arrêter)
"""
import json
import os
import random
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path

from kafka import KafkaProducer


def load_env(path: Path) -> None:
    if not path.exists():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


load_env(Path(__file__).resolve().parent.parent / ".env")

BOOTSTRAP = os.getenv("KAFKA_BOOTSTRAP_SERVERS_HOST", "localhost:9092")
TOPIC = os.getenv("KAFKA_TOPIC_GPS", "vehicle-gps")
COUNT = int(os.getenv("SIM_VEHICLE_COUNT", "5"))
INTERVAL = float(os.getenv("SIM_INTERVAL_SECONDS", "1"))
INVALID_RATE = float(os.getenv("SIM_INVALID_RATE", "0.06"))
DUPLICATE_RATE = float(os.getenv("SIM_DUPLICATE_RATE", "0.02"))

producer = KafkaProducer(
    bootstrap_servers=BOOTSTRAP,
    value_serializer=lambda v: json.dumps(v).encode("utf-8"),
    key_serializer=lambda k: k.encode("utf-8") if k else None,
)

# Positions de départ autour de Tunis ; mêmes références que vehicle_ref dans Odoo
vehicles = {
    f"VEH-{i:03d}": [36.80 + random.random() / 50, 10.18 + random.random() / 50]
    for i in range(1, COUNT + 1)
}


def gps_event(vehicle_id: str, pos: list) -> dict:
    return {
        "event_id": str(uuid.uuid4()),
        "vehicle_id": vehicle_id,
        "event_type": "gps_position",
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "location": {"latitude": round(pos[0], 6), "longitude": round(pos[1], 6)},
        "speed_kmh": round(random.uniform(0, 110), 1),
        "source": "gps_simulator",
    }


def main() -> None:
    print(f"Simulateur -> {BOOTSTRAP} / topic '{TOPIC}' / {COUNT} véhicules. Ctrl+C pour arrêter.")
    sent = invalid = duplicates = 0
    last_event = None
    try:
        while True:
            for vid, pos in vehicles.items():
                pos[0] += random.uniform(-0.001, 0.001)
                pos[1] += random.uniform(-0.001, 0.001)
                event = gps_event(vid, pos)

                r = random.random()
                if r < INVALID_RATE / 2:
                    event.pop("vehicle_id")          # champ obligatoire manquant
                    invalid += 1
                elif r < INVALID_RATE:
                    event["speed_kmh"] = -10.0       # vitesse négative
                    invalid += 1
                elif last_event and r < INVALID_RATE + DUPLICATE_RATE:
                    event = dict(last_event)         # même event_id renvoyé : doublon
                    duplicates += 1

                producer.send(TOPIC, key=vid, value=event)
                last_event = event
                sent += 1
            producer.flush()
            print(f"\renvoyés={sent}  invalides={invalid}  doublons={duplicates}", end="", flush=True)
            time.sleep(INTERVAL)
    except KeyboardInterrupt:
        print("\nArrêt.")
    finally:
        producer.flush()
        producer.close()


if __name__ == "__main__":
    main()