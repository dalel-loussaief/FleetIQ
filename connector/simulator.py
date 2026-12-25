"""Simulateur GPS temps réel du connecteur FleetIQ (bouton « Simulation live »).

Pourquoi ce simulateur vit dans le connecteur ?
    - Il est dans le même réseau Docker que Kafka (``kafka:9092``) et Odoo.
    - Il émet de VRAIS événements dans le topic ``vehicle-gps`` : ils passent
      ensuite par Spark Structured Streaming puis MongoDB, exactement comme le
      simulateur local ``simulator/producer.py``. Rien n'est écrit directement
      dans MongoDB : la chaîne Big Data reste intacte et démontrable en soutenance.

Mouvement réaliste :
    Chaque tick calcule une vitesse (15–75 km/h, parfois 0 pour l'état « arrêt »)
    et un cap aléatoire, puis avance la position de ``vitesse * intervalle``.
    La vitesse publiée correspond donc au déplacement réel entre deux points.
"""
import json
import logging
import math
import os
import random
import threading
import uuid
from datetime import datetime, timezone

from kafka import KafkaProducer

_logger = logging.getLogger(__name__)


class GPSSimulator:
    """Producteur GPS en arrière-plan, pilotable (start/stop/status) via l'API."""

    def __init__(self, bootstrap: str, topic: str, interval: float = 1.0):
        self.bootstrap = bootstrap
        self.topic = topic
        self.interval = max(0.2, min(float(interval or 1.0), 10.0))
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._thread = None
        self._targets = []
        self._positions = {}
        self._sent = 0

    # ------------------------------------------------------------ état public
    @property
    def running(self) -> bool:
        return bool(self._thread and self._thread.is_alive())

    def status(self) -> dict:
        """Instantané utilisé par ``GET /simulator/status`` et l'UI Odoo."""
        with self._lock:
            return {
                "running": self.running,
                "vehicles": list(self._targets),
                "interval_seconds": self.interval,
                "sent": self._sent,
                "topic": self.topic,
                "source": "odoo_live_simulator",
            }

    # ------------------------------------------------------------ contrôle
    def start(self, refs: list, interval: float = None) -> dict:
        """Démarre (ou redémarre) l'émission GPS pour les références données."""
        with self._lock:
            if interval is not None:
                self.interval = max(0.2, min(float(interval), 10.0))
            self._targets = list(dict.fromkeys(refs))
            # Position de départ autour de Tunis, stable tant que le thread vit.
            for ref in self._targets:
                self._positions.setdefault(
                    ref,
                    [36.80 + random.random() / 50, 10.18 + random.random() / 50],
                )
            if self.running:
                self._stop.set()
                self._thread.join(timeout=3)
            self._stop.clear()
            self._thread = threading.Thread(
                target=self._run, name="fleetiq-gps-simulator", daemon=True
            )
            self._thread.start()
            return self.status()

    def stop(self) -> dict:
        """Arrête proprement le producteur et libère la connexion Kafka."""
        with self._lock:
            self._stop.set()
            if self._thread:
                self._thread.join(timeout=4)
            self._thread = None
            return self.status()

    # ------------------------------------------------------------ boucle GPS
    def _next_position(self, ref: str, interval: float) -> dict:
        """Avance la position du véhicule et construit l'événement GPS."""
        lat, lon = self._positions[ref]
        # ~10 % d'arrêts pour montrer les couleurs « À l'arrêt » sur la carte.
        speed = 0.0 if random.random() < 0.10 else random.uniform(15.0, 75.0)
        heading = random.uniform(0, 2 * math.pi)
        # km parcourus pendant l'intervalle -> degrés (1° latitude ≈ 111 km).
        dist_deg = (speed * interval / 3600.0) / 111.0
        dlat = math.cos(heading) * dist_deg
        dlon = math.sin(heading) * dist_deg / max(0.2, math.cos(math.radians(lat)))
        lat = min(36.98, max(36.62, lat + dlat))
        lon = min(10.48, max(9.98, lon + dlon))
        self._positions[ref] = [lat, lon]
        return {
            "event_id": str(uuid.uuid4()),
            "vehicle_id": ref,
            "event_type": "gps_position",
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "location": {"latitude": round(lat, 6), "longitude": round(lon, 6)},
            "speed_kmh": round(speed, 1),
            "source": "odoo_live_simulator",
        }

    def _run(self) -> None:
        producer = None
        try:
            producer = KafkaProducer(
                bootstrap_servers=self.bootstrap,
                value_serializer=lambda v: json.dumps(v).encode("utf-8"),
                key_serializer=lambda k: k.encode("utf-8") if k else None,
                retries=3,
            )
            while not self._stop.is_set():
                targets = list(self._targets)
                for ref in targets:
                    if self._stop.is_set():
                        break
                    event = self._next_position(ref, self.interval)
                    producer.send(self.topic, key=ref, value=event)
                    with self._lock:
                        self._sent += 1
                producer.flush()
                self._stop.wait(self.interval)
        except Exception as exc:  # Kafka indisponible : on ne fait pas planter l'API
            _logger.warning("FleetIQ GPS simulator stopped: %s", exc)
        finally:
            if producer is not None:
                try:
                    producer.flush()
                    producer.close()
                except Exception:
                    pass
