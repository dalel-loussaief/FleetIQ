"""Job Spark Structured Streaming FleetIQ : Kafka (vehicle-gps) -> MongoDB.

- parse le JSON avec un schéma
- sépare événements valides / invalides (avec la raison du rejet)
- valides  -> collection gps_events, UPSERT sur event_id (pas de doublons)
- invalides -> collection rejected_events (+ log)
- checkpoint : reprise après arrêt sans perte
"""
import os
from datetime import datetime, timezone

from pymongo import MongoClient, UpdateOne
from pyspark.sql import SparkSession, functions as F
from pyspark.sql.types import DoubleType, StringType, StructField, StructType

KAFKA = os.getenv("KAFKA_BOOTSTRAP_SERVERS", "kafka:9092")
TOPIC = os.getenv("KAFKA_TOPIC_GPS", "vehicle-gps")
MONGO_URI = os.environ["MONGO_URI"]
DB = os.getenv("MONGO_DATABASE", "fleetiq")
COL_GPS = os.getenv("MONGO_COLLECTION_GPS", "gps_events")
COL_REJECTED = os.getenv("MONGO_COLLECTION_REJECTED", "rejected_events")
CHECKPOINT = os.getenv("CHECKPOINT_PATH", "/checkpoints/gps")

SCHEMA = StructType([
    StructField("event_id", StringType()),
    StructField("vehicle_id", StringType()),
    StructField("event_type", StringType()),
    StructField("timestamp", StringType()),
    StructField("speed_kmh", DoubleType()),
    StructField("source", StringType()),
    StructField("location", StructType([
        StructField("latitude", DoubleType()),
        StructField("longitude", DoubleType()),
    ])),
])

spark = (SparkSession.builder.appName(os.getenv("SPARK_APP_NAME", "FleetIQ-BigData"))
         .config("spark.sql.session.timeZone", "UTC")
         .getOrCreate())
spark.sparkContext.setLogLevel("WARN")


def parse_ts(value: str) -> datetime:
    return datetime.fromisoformat(value.replace("Z", "+00:00")).astimezone(timezone.utc)


def write_valid(rows):
    """Exécuté par partition : upsert des événements valides dans MongoDB."""
    client = MongoClient(MONGO_URI)
    db = client[DB]
    ops, rejected = [], []
    now = datetime.now(timezone.utc)
    for r in rows:
        try:
            doc = {
                "event_id": r.event_id,
                "vehicle_id": r.vehicle_id,
                "event_type": r.event_type,
                "timestamp": parse_ts(r.timestamp),
                "speed_kmh": r.speed_kmh,
                "source": r.source,
                # GeoJSON : [longitude, latitude] (obligatoire pour l'index 2dsphere)
                "location": {"type": "Point",
                             "coordinates": [r.location.longitude, r.location.latitude]},
            }
        except ValueError:
            rejected.append({"raw": r.raw, "reason": "timestamp illisible", "rejected_at": now})
            continue
        ops.append(UpdateOne({"event_id": r.event_id},
                             {"$set": doc, "$setOnInsert": {"ingested_at": now}},
                             upsert=True))
    if ops:
        db[COL_GPS].bulk_write(ops, ordered=False)
    if rejected:
        db[COL_REJECTED].insert_many(rejected)
    client.close()


def write_invalid(rows):
    client = MongoClient(MONGO_URI)
    now = datetime.now(timezone.utc)
    docs = [{"raw": r.raw, "reason": r.reason, "rejected_at": now} for r in rows]
    if docs:
        client[DB][COL_REJECTED].insert_many(docs)
    client.close()


def process_batch(df, batch_id):
    df = df.cache()
    e = F.col("e")
    lat, lon = e["location"]["latitude"], e["location"]["longitude"]
    speed = e["speed_kmh"]

    reason = (
        F.when(e.isNull() | F.get_json_object(F.col("raw"), "$").isNull(), "JSON invalide")
        .when(e["event_id"].isNull(), "event_id manquant")
        .when(e["vehicle_id"].isNull(), "vehicle_id manquant")
        .when(e["event_type"].isNull(), "event_type manquant")
        .when(F.to_timestamp(e["timestamp"]).isNull(), "timestamp manquant ou invalide")
        .when(lat.isNull() | lon.isNull(), "position manquante")
        .when((lat < -90) | (lat > 90) | (lon < -180) | (lon > 180), "position hors limites")
        .when(speed.isNull(), "vitesse manquante")
        .when(speed < 0, "vitesse négative")
        .when(speed > 300, "vitesse irréaliste")
    )
    flagged = df.withColumn("reason", reason)

    valid = (flagged.filter(F.col("reason").isNull())
             .select("e.*", "raw")
             .dropDuplicates(["event_id"]))
    invalid = flagged.filter(F.col("reason").isNotNull()).select("raw", "reason")

    n_valid, n_invalid = valid.count(), invalid.count()
    valid.rdd.foreachPartition(write_valid)
    invalid.rdd.foreachPartition(write_invalid)
    df.unpersist()
    print(f"[batch {batch_id}] valides={n_valid} rejetes={n_invalid}", flush=True)


raw = (spark.readStream.format("kafka")
       .option("kafka.bootstrap.servers", KAFKA)
       .option("subscribe", TOPIC)
       .option("startingOffsets", "earliest")
       .option("failOnDataLoss", "false")
       .load())

parsed = raw.select(
    F.from_json(F.col("value").cast("string"), SCHEMA).alias("e"),
    F.col("value").cast("string").alias("raw"),
)

query = (parsed.writeStream
         .foreachBatch(process_batch)
         .option("checkpointLocation", CHECKPOINT)
         .trigger(processingTime="5 seconds")
         .start())
query.awaitTermination()
