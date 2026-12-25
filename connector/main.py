"""Connecteur FleetIQ : Odoo (ERP) <-> MongoDB (Big Data) + simulateur live.

  Odoo    -> API : véhicules et références (XML-RPC, /xmlrpc/2/object)
  MongoDB -> API : dernière position, historique, statistiques
  Kafka   <- API : simulateur GPS pilotable depuis la carte Odoo

Toutes les routes (sauf /health) exigent l'en-tête  X-API-Key.
"""
import os
import re
import xmlrpc.client
from datetime import datetime, timezone
from typing import List, Optional

from fastapi import Body, Depends, FastAPI, Header, HTTPException, Path, Query
from pydantic import BaseModel, Field
from pymongo import DESCENDING, MongoClient, UpdateOne
from tenacity import retry, retry_if_exception_type, stop_after_attempt, wait_fixed

from simulator import GPSSimulator

API_KEY = os.getenv("CONNECTOR_API_KEY", "")
MONGO_URI = os.getenv("MONGO_URI", "")
DB = os.getenv("MONGO_DATABASE", "fleetiq")
COL_GPS = os.getenv("MONGO_COLLECTION_GPS", "gps_events")
COL_STATS = os.getenv("MONGO_COLLECTION_STATISTICS", "vehicle_statistics")
COL_REFS = os.getenv("MONGO_COLLECTION_REFERENCES", "fleet_references")

ODOO_URL = os.getenv("ODOO_URL", "http://odoo:8069")
ODOO_DB = os.getenv("ODOO_DB", "fleetiq")
ODOO_USER = os.getenv("ODOO_USER", "admin")
ODOO_PASSWORD = os.getenv("ODOO_PASSWORD", "admin")

REF_PATTERN = r"^VEH-\d{3}$"

app = FastAPI(title="FleetIQ Connector", version="1.0.0")
_mongo: Optional[MongoClient] = None
_odoo_uid: Optional[int] = None

# Simulateur GPS temps réel : émet dans Kafka (vehicle-gps) quand on clique sur
# « Démarrer la simulation » dans la carte Odoo. Les événements passent ensuite
# par Spark -> MongoDB -> /fleet/live -> la carte (chaîne Big Data complète).
_simulator = GPSSimulator(
    bootstrap=os.getenv("KAFKA_BOOTSTRAP_SERVERS", "kafka:9092"),
    topic=os.getenv("KAFKA_TOPIC_GPS", "vehicle-gps"),
    interval=float(os.getenv("SIM_INTERVAL_SECONDS", "1")),
)


# ---------------------------------------------------------------- sécurité
def check_key(x_api_key: str = Header(default="")) -> None:
    if not API_KEY or x_api_key != API_KEY:
        raise HTTPException(status_code=401, detail="Clé API invalide ou absente")


# ---------------------------------------------------------------- MongoDB
def mongo_db():
    global _mongo
    if _mongo is None:
        _mongo = MongoClient(MONGO_URI, serverSelectionTimeoutMS=5000)
    return _mongo[DB]


def iso(dt: Optional[datetime]) -> Optional[str]:
    if dt is None:
        return None
    if dt.tzinfo is None:                      # pymongo renvoie du UTC "naïf"
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.isoformat()


def parse_dt(value: Optional[str], name: str) -> Optional[datetime]:
    if not value:
        return None
    try:
        dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        raise HTTPException(status_code=422, detail=f"'{name}' doit être une date ISO 8601")
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc).replace(tzinfo=None)


# ---------------------------------------------------------------- Odoo (XML-RPC)
@retry(retry=retry_if_exception_type((OSError, xmlrpc.client.ProtocolError)),
       stop=stop_after_attempt(3), wait=wait_fixed(1), reraise=True)
def odoo_call(model: str, method: str, args: list, kwargs: Optional[dict] = None):
    global _odoo_uid
    if _odoo_uid is None:
        common = xmlrpc.client.ServerProxy(f"{ODOO_URL}/xmlrpc/2/common")
        _odoo_uid = common.authenticate(ODOO_DB, ODOO_USER, ODOO_PASSWORD, {})
        if not _odoo_uid:
            raise HTTPException(status_code=502, detail="Authentification Odoo refusée")
    models = xmlrpc.client.ServerProxy(f"{ODOO_URL}/xmlrpc/2/object")
    return models.execute_kw(ODOO_DB, _odoo_uid, ODOO_PASSWORD, model, method, args, kwargs or {})


def odoo_vehicles(ref: Optional[str] = None) -> list:
    domain = [("vehicle_ref", "=", ref)] if ref else [("vehicle_ref", "!=", False)]
    try:
        return odoo_call("fleet.vehicle", "search_read", [domain],
                         {"fields": ["vehicle_ref", "license_plate", "driver_id", "model_id"],
                          "order": "vehicle_ref"})
    except HTTPException:
        raise
    except Exception as e:                      # Odoo injoignable, etc.
        raise HTTPException(status_code=502, detail=f"Odoo indisponible : {e}")


# ---------------------------------------------------------------- modèles de réponse
class Position(BaseModel):
    vehicle_id: str
    timestamp: str
    latitude: float
    longitude: float
    speed_kmh: float


class Stats(BaseModel):
    vehicle_id: str
    date: str
    event_count: int
    avg_speed_kmh: float
    max_speed_kmh: float
    distance_km: float


class Vehicle(BaseModel):
    vehicle_ref: str
    license_plate: Optional[str] = None
    driver: Optional[str] = None
    model: Optional[str] = None


class Summary(BaseModel):
    vehicle: Vehicle
    last_position: Optional[Position] = None
    latest_stats: Optional[Stats] = None


class LiveVehicle(BaseModel):
    vehicle_ref: str
    license_plate: Optional[str] = None
    driver: Optional[str] = None
    timestamp: Optional[str] = None
    latitude: Optional[float] = None
    longitude: Optional[float] = None
    speed_kmh: Optional[float] = None
    level: str = "unknown"          # moving / idle / stopped / stale / unknown
    age_seconds: Optional[int] = None


class SyncStatus(BaseModel):
    mongodb: str
    gps_events: int
    statistics: int
    references: int
    last_gps_at: Optional[str] = None


class SyncResult(BaseModel):
    vehicles: int
    references_upserted: int
    gps_events: int
    statistics: int
    synced_at: str


class SimStartRequest(BaseModel):
    # Si omis, on simule tous les véhicules Odoo ayant un vehicle_ref.
    vehicle_ref: Optional[str] = Field(default=None, pattern=REF_PATTERN)
    interval: Optional[float] = Field(default=None, ge=0.2, le=10.0)


class SimStatus(BaseModel):
    running: bool
    vehicles: List[str]
    interval_seconds: float
    sent: int
    topic: str
    source: str


def level_from_speed(speed: Optional[float]) -> str:
    if speed is None:
        return "unknown"
    if speed >= 5:
        return "moving"
    if speed > 0.5:
        return "idle"
    return "stopped"


def to_position(doc: dict) -> Position:
    lon, lat = doc["location"]["coordinates"]
    return Position(vehicle_id=doc["vehicle_id"], timestamp=iso(doc["timestamp"]),
                    latitude=lat, longitude=lon, speed_kmh=doc["speed_kmh"])


def to_stats(doc: dict) -> Stats:
    return Stats(vehicle_id=doc["vehicle_id"], date=doc["date"], event_count=doc["event_count"],
                 avg_speed_kmh=doc["avg_speed_kmh"], max_speed_kmh=doc["max_speed_kmh"],
                 distance_km=doc["distance_km"])


def to_vehicle(rec: dict) -> Vehicle:
    return Vehicle(vehicle_ref=rec["vehicle_ref"], license_plate=rec.get("license_plate") or None,
                   driver=rec["driver_id"][1] if rec.get("driver_id") else None,
                   model=rec["model_id"][1] if rec.get("model_id") else None)


Ref = Path(..., pattern=REF_PATTERN, description="Référence véhicule, ex. VEH-001")


# ---------------------------------------------------------------- routes
@app.get("/health")
def health():
    status = {"api": "ok"}
    try:
        mongo_db().command("ping")
        status["mongodb"] = "ok"
    except Exception:
        status["mongodb"] = "indisponible"
    return status


@app.get("/vehicles", response_model=List[Vehicle], dependencies=[Depends(check_key)])
def list_vehicles():
    """Véhicules d'Odoo qui ont une référence Big Data."""
    return [to_vehicle(r) for r in odoo_vehicles()]


@app.get("/vehicles/{ref}/last-position", response_model=Position, dependencies=[Depends(check_key)])
def last_position(ref: str = Ref):
    doc = mongo_db()[COL_GPS].find_one({"vehicle_id": ref}, sort=[("timestamp", DESCENDING)])
    if not doc:
        raise HTTPException(status_code=404, detail=f"Aucune position pour {ref}")
    return to_position(doc)


@app.get("/vehicles/{ref}/history", response_model=List[Position], dependencies=[Depends(check_key)])
def history(ref: str = Ref,
            date_from: Optional[str] = Query(None, alias="from", description="ISO 8601"),
            date_to: Optional[str] = Query(None, alias="to", description="ISO 8601"),
            limit: int = Query(200, ge=1, le=5000)):
    query: dict = {"vehicle_id": ref}
    start, end = parse_dt(date_from, "from"), parse_dt(date_to, "to")
    if start or end:
        query["timestamp"] = {}
        if start:
            query["timestamp"]["$gte"] = start
        if end:
            query["timestamp"]["$lte"] = end
    docs = mongo_db()[COL_GPS].find(query).sort("timestamp", DESCENDING).limit(limit)
    return [to_position(d) for d in docs]


@app.get("/stats/{ref}", response_model=List[Stats], dependencies=[Depends(check_key)])
def stats(ref: str = Ref, days: int = Query(7, ge=1, le=365)):
    docs = mongo_db()[COL_STATS].find({"vehicle_id": ref}).sort("date", DESCENDING).limit(days)
    result = [to_stats(d) for d in docs]
    if not result:
        raise HTTPException(status_code=404, detail=f"Aucune statistique pour {ref}")
    return result


@app.get("/vehicles/{ref}/summary", response_model=Summary, dependencies=[Depends(check_key)])
def summary(ref: str = Ref):
    """Fiche véhicule Odoo + dernière position + dernières statistiques (pour le bouton Odoo)."""
    recs = odoo_vehicles(ref)
    if not recs:
        raise HTTPException(status_code=404, detail=f"{ref} absent d'Odoo")
    pos = mongo_db()[COL_GPS].find_one({"vehicle_id": ref}, sort=[("timestamp", DESCENDING)])
    st = mongo_db()[COL_STATS].find_one({"vehicle_id": ref}, sort=[("date", DESCENDING)])
    return Summary(vehicle=to_vehicle(recs[0]),
                   last_position=to_position(pos) if pos else None,
                   latest_stats=to_stats(st) if st else None)


# ---------------------------------------------------------------- flotte live / sync
@app.get("/fleet/live", response_model=List[LiveVehicle], dependencies=[Depends(check_key)])
def fleet_live(age_limit: int = Query(900, ge=0, le=86400,
                                      description="Age max en secondes, 0 = illimité")):
    """Dernière position connue de chaque véhicule Odoo (carte temps réel)."""
    now = datetime.now(timezone.utc)
    result = []
    for rec in odoo_vehicles():
        ref = rec["vehicle_ref"]
        doc = mongo_db()[COL_GPS].find_one({"vehicle_id": ref}, sort=[("timestamp", DESCENDING)])
        base = {
            "vehicle_ref": ref,
            "license_plate": rec.get("license_plate") or None,
            "driver": rec["driver_id"][1] if rec.get("driver_id") else None,
        }
        if not doc:
            result.append(LiveVehicle(**base))
            continue
        ts = doc.get("timestamp")
        age = None
        if ts:
            if ts.tzinfo is None:
                ts = ts.replace(tzinfo=timezone.utc)
            age = max(0, int((now - ts).total_seconds()))
        if age_limit and age is not None and age > age_limit:
            result.append(LiveVehicle(**base, timestamp=iso(ts), level="stale", age_seconds=age))
            continue
        pos = to_position(doc)
        result.append(LiveVehicle(
            **base,
            timestamp=pos.timestamp,
            latitude=pos.latitude,
            longitude=pos.longitude,
            speed_kmh=pos.speed_kmh,
            level=level_from_speed(pos.speed_kmh),
            age_seconds=age,
        ))
    return result


@app.get("/sync/status", response_model=SyncStatus, dependencies=[Depends(check_key)])
def sync_status():
    """État des collections Big Data utiles au centre de synchronisation Odoo."""
    db = mongo_db()
    last = db[COL_GPS].find_one({}, sort=[("timestamp", DESCENDING)])
    return SyncStatus(
        mongodb="ok",
        gps_events=db[COL_GPS].estimated_document_count(),
        statistics=db[COL_STATS].estimated_document_count(),
        references=db[COL_REFS].estimated_document_count(),
        last_gps_at=iso(last["timestamp"]) if last else None,
    )


@app.post("/sync/run", response_model=SyncResult, dependencies=[Depends(check_key)])
def sync_run():
    """Pousse les références véhicules Odoo vers MongoDB (collection fleet_references)."""
    db = mongo_db()
    vehicles = odoo_vehicles()
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    operations = []
    for rec in vehicles:
        operations.append(UpdateOne(
            {"vehicle_ref": rec["vehicle_ref"]},
            {"$set": {
                "vehicle_ref": rec["vehicle_ref"],
                "license_plate": rec.get("license_plate") or None,
                "driver": rec["driver_id"][1] if rec.get("driver_id") else None,
                "model": rec["model_id"][1] if rec.get("model_id") else None,
                "synced_at": now,
            }},
            upsert=True,
        ))
    if operations:
        db[COL_REFS].bulk_write(operations, ordered=False)
    return SyncResult(
        vehicles=len(vehicles),
        references_upserted=len(operations),
        gps_events=db[COL_GPS].estimated_document_count(),
        statistics=db[COL_STATS].estimated_document_count(),
        synced_at=iso(now),
    )


# ---------------------------------------------------------------- simulateur live
@app.get("/simulator/status", response_model=SimStatus, dependencies=[Depends(check_key)])
def simulator_status():
    """État du simulateur GPS (utilisé par le bouton de la carte Odoo)."""
    return _simulator.status()


@app.post("/simulator/start", response_model=SimStatus, dependencies=[Depends(check_key)])
def simulator_start(body: SimStartRequest = Body(default_factory=SimStartRequest)):
    """Démarre l'émission GPS réelle vers Kafka pour un véhicule ou toute la flotte.

    Les références sont issues d'Odoo (XML-RPC) : on ne simule que des véhicules
    existants dans l'ERP, garantissant la cohérence ``VEH-xxx``.
    """
    if body.vehicle_ref:
        refs = [body.vehicle_ref]
    else:
        refs = [rec["vehicle_ref"] for rec in odoo_vehicles()
                if re.fullmatch(REF_PATTERN, rec["vehicle_ref"] or "")]
    if not refs:
        raise HTTPException(status_code=404, detail="Aucun véhicule Odoo avec référence Big Data")
    return _simulator.start(refs, body.interval)


@app.post("/simulator/stop", response_model=SimStatus, dependencies=[Depends(check_key)])
def simulator_stop():
    """Arrête le simulateur GPS (les dernières positions restent dans MongoDB)."""
    return _simulator.stop()
