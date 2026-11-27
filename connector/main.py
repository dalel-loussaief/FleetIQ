"""Connecteur FleetIQ : Odoo (ERP) <-> MongoDB (Big Data).

  Odoo    -> API : véhicules et références (XML-RPC, /xmlrpc/2/object)
  MongoDB -> API : dernière position, historique, statistiques

Toutes les routes (sauf /health) exigent l'en-tête  X-API-Key.
"""
import os
import xmlrpc.client
from datetime import datetime, timezone
from typing import List, Optional

from fastapi import Depends, FastAPI, Header, HTTPException, Path, Query
from pydantic import BaseModel
from pymongo import DESCENDING, MongoClient
from tenacity import retry, retry_if_exception_type, stop_after_attempt, wait_fixed

API_KEY = os.getenv("CONNECTOR_API_KEY", "")
MONGO_URI = os.getenv("MONGO_URI", "")
DB = os.getenv("MONGO_DATABASE", "fleetiq")
COL_GPS = os.getenv("MONGO_COLLECTION_GPS", "gps_events")
COL_STATS = os.getenv("MONGO_COLLECTION_STATISTICS", "vehicle_statistics")

ODOO_URL = os.getenv("ODOO_URL", "http://odoo:8069")
ODOO_DB = os.getenv("ODOO_DB", "fleetiq")
ODOO_USER = os.getenv("ODOO_USER", "admin")
ODOO_PASSWORD = os.getenv("ODOO_PASSWORD", "admin")

REF_PATTERN = r"^VEH-\d{3}$"

app = FastAPI(title="FleetIQ Connector", version="1.0.0")
_mongo: Optional[MongoClient] = None
_odoo_uid: Optional[int] = None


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
