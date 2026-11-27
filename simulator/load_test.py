"""Générateur de volume FleetIQ : envoie beaucoup d'événements GPS dans Kafka.

Exemples (depuis la racine du projet) :
  python simulator/load_test.py --total 100000                  # 100 000 événements, à vitesse max
  python simulator/load_test.py --total 60000 --rate 1000       # 1 000 événements/seconde
  python simulator/load_test.py --total 500000 --vehicles 50 --spread-days 30
        -> 500 000 événements répartis sur les 30 derniers jours (pour des statistiques sur plusieurs jours)

Options :
  --vehicles N      nombre de véhicules VEH-001 .. VEH-N        (défaut 50, max 999)
  --total N         nombre d'événements à envoyer               (défaut 100000)
  --rate R          événements/seconde, 0 = vitesse maximale    (défaut 0)
  --invalid-rate P  part d'événements invalides                 (défaut 0.05)
  --duplicate-rate P part de doublons d'event_id                (défaut 0.01)
  --spread-days D   répartit les timestamps sur D jours passés  (défaut 0 = maintenant)
"""
import argparse
import json
import os
import random
import time
import uuid
from datetime import datetime, timedelta, timezone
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


def build_event(vid: str, pos: list, ts: datetime) -> dict:
    return {
        "event_id": str(uuid.uuid4()),
        "vehicle_id": vid,
        "event_type": "gps_position",
        "timestamp": ts.isoformat(),
        "location": {"latitude": round(pos[0], 6), "longitude": round(pos[1], 6)},
        "speed_kmh": round(random.uniform(0, 110), 1),
        "source": "load_test",
    }


def main() -> None:
    load_env(Path(__file__).resolve().parent.parent / ".env")
    ap = argparse.ArgumentParser(description="Générateur de volume FleetIQ")
    ap.add_argument("--vehicles", type=int, default=50)
    ap.add_argument("--total", type=int, default=100_000)
    ap.add_argument("--rate", type=float, default=0.0)
    ap.add_argument("--invalid-rate", type=float, default=0.05)
    ap.add_argument("--duplicate-rate", type=float, default=0.01)
    ap.add_argument("--spread-days", type=float, default=0.0)
    args = ap.parse_args()
    if not 1 <= args.vehicles <= 999:
        raise SystemExit("--vehicles doit être entre 1 et 999")

    bootstrap = os.getenv("KAFKA_BOOTSTRAP_SERVERS_HOST", "localhost:9092")
    topic = os.getenv("KAFKA_TOPIC_GPS", "vehicle-gps")

    producer = KafkaProducer(
        bootstrap_servers=bootstrap,
        value_serializer=lambda v: json.dumps(v).encode("utf-8"),
        key_serializer=lambda k: k.encode("utf-8"),
        linger_ms=20,
        batch_size=131072,
        acks=1,
    )

    vehicles = {f"VEH-{i:03d}": [36.70 + random.random() / 5, 10.00 + random.random() / 5]
                for i in range(1, args.vehicles + 1)}
    ids = list(vehicles)

    end = datetime.now(timezone.utc)
    start = end - timedelta(days=args.spread_days) if args.spread_days > 0 else end
    span = (end - start).total_seconds()

    print(f"-> {bootstrap} / topic '{topic}' / {args.vehicles} véhicules / {args.total} événements"
          f" / débit {'maximal' if args.rate <= 0 else f'{args.rate:g}/s'}")

    t0 = time.time()
    last_print, last_count = t0, 0
    invalid = dup = 0
    last_event = None

    for i in range(args.total):
        vid = ids[i % len(ids)]
        pos = vehicles[vid]
        pos[0] += random.uniform(-0.0005, 0.0005)
        pos[1] += random.uniform(-0.0005, 0.0005)
        ts = start + timedelta(seconds=span * i / args.total) if span else datetime.now(timezone.utc)
        event = build_event(vid, pos, ts)

        r = random.random()
        if r < args.invalid_rate / 2:
            event.pop("vehicle_id")
            invalid += 1
        elif r < args.invalid_rate:
            event["speed_kmh"] = -10.0
            invalid += 1
        elif last_event and r < args.invalid_rate + args.duplicate_rate:
            event = dict(last_event)
            dup += 1

        producer.send(topic, key=vid, value=event)
        last_event = event

        if args.rate > 0:                      # limitation de débit
            ahead = (i + 1) / args.rate - (time.time() - t0)
            if ahead > 0:
                time.sleep(ahead)

        now = time.time()
        if now - last_print >= 1:
            print(f"\r{i + 1:>9} / {args.total}  |  {(i + 1 - last_count) / (now - last_print):>8.0f} évt/s",
                  end="", flush=True)
            last_print, last_count = now, i + 1

    producer.flush()
    elapsed = time.time() - t0
    print(f"\n\nTerminé : {args.total} événements en {elapsed:.1f} s "
          f"({args.total / elapsed:.0f} évt/s, {args.total / elapsed * 60:.0f} évt/min)")
    print(f"Dont invalides : {invalid} | doublons : {dup} | valides attendus en base : "
          f"{args.total - invalid - dup} (environ, doublons de messages invalides exclus)")
    producer.close()


if __name__ == "__main__":
    main()