
import os
import sys
from pathlib import Path

from pymongo import ASCENDING, DESCENDING, GEOSPHERE, MongoClient
from pymongo.errors import OperationFailure, ServerSelectionTimeoutError


def load_env(path: Path) -> None:
    """Charge un .env simple (KEY=VALUE) sans dépendance externe."""
    if not path.exists():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


load_env(Path(__file__).resolve().parent.parent / ".env")

uri = os.getenv("MONGO_URI_HOST") or os.getenv("MONGO_URI")
db_name = os.getenv("MONGO_DATABASE", "fleetiq")

if not uri:
    sys.exit("Erreur : MONGO_URI_HOST ou MONGO_URI absent du .env")
if "@" not in uri:
    print("Attention : l'URI ne contient pas d'identifiants, "
          "alors que l'authentification MongoDB est activée.")

# Noms des collections, pris dans le .env avec des valeurs par défaut
COL = {
    "gps":         os.getenv("MONGO_COLLECTION_GPS", "gps_events"),
    "trips":       os.getenv("MONGO_COLLECTION_TRIPS", "vehicle_trips"),
    "fuel":        os.getenv("MONGO_COLLECTION_FUEL", "fuel_events"),
    "missions":    os.getenv("MONGO_COLLECTION_MISSIONS", "mission_events"),
    "maintenance": os.getenv("MONGO_COLLECTION_MAINTENANCE", "maintenance_events"),
    "statistics":  os.getenv("MONGO_COLLECTION_STATISTICS", "vehicle_statistics"),
    "rejected":    os.getenv("MONGO_COLLECTION_REJECTED", "rejected_events"),
}

# Collections d'événements : event_id unique (anti-doublons) + recherche par véhicule/temps
EVENT_COLLECTIONS = [COL["gps"], COL["trips"], COL["fuel"],
                     COL["missions"], COL["maintenance"]]


def main() -> None:
    client = MongoClient(uri, serverSelectionTimeoutMS=5000)
    try:
        client.admin.command("ping")
    except ServerSelectionTimeoutError:
        sys.exit("Erreur : MongoDB injoignable. Vérifie que le conteneur tourne "
                 "(docker compose ps) et que l'URI utilise localhost depuis Windows.")
    except OperationFailure as e:
        sys.exit(f"Erreur d'authentification : {e}\n"
                 "Vérifie MONGO_PASSWORD et '?authSource=admin' dans l'URI. "
                 "Le mot de passe n'est appliqué qu'à la première création du volume mongo_data.")

    db = client[db_name]
    existing = set(db.list_collection_names())

    for name in COL.values():
        if name not in existing:
            db.create_collection(name)
            print(f"  collection créée : {name}")
        else:
            print(f"  collection déjà présente : {name}")

    for name in EVENT_COLLECTIONS:
        db[name].create_index("event_id", unique=True, name="uniq_event_id")
        db[name].create_index([("vehicle_id", ASCENDING), ("timestamp", DESCENDING)],
                              name="vehicle_time")

    # Index géospatial : 'location' doit être du GeoJSON
    # {"type": "Point", "coordinates": [longitude, latitude]}
    db[COL["gps"]].create_index([("location", GEOSPHERE)], name="geo_location")

    db[COL["statistics"]].create_index(
        [("vehicle_id", ASCENDING), ("date", DESCENDING)],
        unique=True, name="uniq_vehicle_date")

    db[COL["rejected"]].create_index([("rejected_at", DESCENDING)], name="rejected_at")

    print(f"\nBase '{db_name}' prête. Collections :")
    for name in sorted(db.list_collection_names()):
        print(f"  - {name}  ({len(list(db[name].list_indexes()))} index)")


if __name__ == "__main__":
    main()