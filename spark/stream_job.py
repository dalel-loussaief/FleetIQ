# """Job Spark Structured Streaming FleetIQ : Kafka (vehicle-gps) -> MongoDB.

# - parse le JSON avec un schéma
# - sépare événements valides / invalides (avec la raison du rejet)
# - valides  -> collection gps_events, UPSERT sur event_id (pas de doublons)
# - invalides -> collection rejected_events (+ log)
# - checkpoint : reprise après arrêt sans perte
# """
# import os
# from datetime import datetime, timezone

# from pymongo import MongoClient, UpdateOne
# from pyspark.sql import SparkSession, functions as F
# from pyspark.sql.types import DoubleType, StringType, StructField, StructType

# KAFKA = os.getenv("KAFKA_BOOTSTRAP_SERVERS", "kafka:9092")
# TOPIC = os.getenv("KAFKA_TOPIC_GPS", "vehicle-gps")
# MONGO_URI = os.environ["MONGO_URI"]
# DB = os.getenv("MONGO_DATABASE", "fleetiq")
# COL_GPS = os.getenv("MONGO_COLLECTION_GPS", "gps_events")
# COL_REJECTED = os.getenv("MONGO_COLLECTION_REJECTED", "rejected_events")
# CHECKPOINT = os.getenv("CHECKPOINT_PATH", "/checkpoints/gps")

# SCHEMA = StructType([
#     StructField("event_id", StringType()),
#     StructField("vehicle_id", StringType()),
#     StructField("event_type", StringType()),
#     StructField("timestamp", StringType()),
#     StructField("speed_kmh", DoubleType()),
#     StructField("source", StringType()),
#     StructField("location", StructType([
#         StructField("latitude", DoubleType()),
#         StructField("longitude", DoubleType()),
#     ])),
# ])

# spark = (SparkSession.builder.appName(os.getenv("SPARK_APP_NAME", "FleetIQ-BigData"))
#          .config("spark.sql.session.timeZone", "UTC")
#          .getOrCreate())
# spark.sparkContext.setLogLevel("WARN")


# def parse_ts(value: str) -> datetime:
#     return datetime.fromisoformat(value.replace("Z", "+00:00")).astimezone(timezone.utc)


# def write_valid(rows):
#     """Exécuté par partition : upsert des événements valides dans MongoDB."""
#     client = MongoClient(MONGO_URI)
#     db = client[DB]
#     ops, rejected = [], []
#     now = datetime.now(timezone.utc)
#     for r in rows:
#         try:
#             doc = {
#                 "event_id": r.event_id,
#                 "vehicle_id": r.vehicle_id,
#                 "event_type": r.event_type,
#                 "timestamp": parse_ts(r.timestamp),
#                 "speed_kmh": r.speed_kmh,
#                 "source": r.source,
#                 # GeoJSON : [longitude, latitude] (obligatoire pour l'index 2dsphere)
#                 "location": {"type": "Point",
#                              "coordinates": [r.location.longitude, r.location.latitude]},
#             }
#         except ValueError:
#             rejected.append({"raw": r.raw, "reason": "timestamp illisible", "rejected_at": now})
#             continue
#         ops.append(UpdateOne({"event_id": r.event_id},
#                              {"$set": doc, "$setOnInsert": {"ingested_at": now}},
#                              upsert=True))
#     if ops:
#         db[COL_GPS].bulk_write(ops, ordered=False)
#     if rejected:
#         db[COL_REJECTED].insert_many(rejected)
#     client.close()


# def write_invalid(rows):
#     client = MongoClient(MONGO_URI)
#     now = datetime.now(timezone.utc)
#     docs = [{"raw": r.raw, "reason": r.reason, "rejected_at": now} for r in rows]
#     if docs:
#         client[DB][COL_REJECTED].insert_many(docs)
#     client.close()


# def process_batch(df, batch_id):
#     df = df.cache()
#     e = F.col("e")
#     lat, lon = e["location"]["latitude"], e["location"]["longitude"]
#     speed = e["speed_kmh"]

#     reason = (
#         F.when(e.isNull() | F.get_json_object(F.col("raw"), "$").isNull(), "JSON invalide")
#         .when(e["event_id"].isNull(), "event_id manquant")
#         .when(e["vehicle_id"].isNull(), "vehicle_id manquant")
#         .when(e["event_type"].isNull(), "event_type manquant")
#         .when(F.to_timestamp(e["timestamp"]).isNull(), "timestamp manquant ou invalide")
#         .when(lat.isNull() | lon.isNull(), "position manquante")
#         .when((lat < -90) | (lat > 90) | (lon < -180) | (lon > 180), "position hors limites")
#         .when(speed.isNull(), "vitesse manquante")
#         .when(speed < 0, "vitesse négative")
#         .when(speed > 300, "vitesse irréaliste")
#     )
#     flagged = df.withColumn("reason", reason)

#     valid = (flagged.filter(F.col("reason").isNull())
#              .select("e.*", "raw")
#              .dropDuplicates(["event_id"]))
#     invalid = flagged.filter(F.col("reason").isNotNull()).select("raw", "reason")

#     n_valid, n_invalid = valid.count(), invalid.count()
#     valid.rdd.foreachPartition(write_valid)
#     invalid.rdd.foreachPartition(write_invalid)
#     df.unpersist()
#     print(f"[batch {batch_id}] valides={n_valid} rejetes={n_invalid}", flush=True)


# raw = (spark.readStream.format("kafka")
#        .option("kafka.bootstrap.servers", KAFKA)
#        .option("subscribe", TOPIC)
#        .option("startingOffsets", "earliest")
#        .option("failOnDataLoss", "false")
#        .load())

# parsed = raw.select(
#     F.from_json(F.col("value").cast("string"), SCHEMA).alias("e"),
#     F.col("value").cast("string").alias("raw"),
# )

# query = (parsed.writeStream
#          .foreachBatch(process_batch)
#          .option("checkpointLocation", CHECKPOINT)
#          .trigger(processingTime="5 seconds")
#          .start())
# query.awaitTermination()

"""
FleetIQ - Spark Structured Streaming

Kafka vehicle-gps
        |
        v
Validation et déduplication
        |
        +----> MongoDB gps_events
        |
        +----> MongoDB rejected_events

Idempotence :
- event_id unique dans gps_events
- _id déterministe dans rejected_events
- UPSERT pour éviter les insertions répétées
"""

import os
import hashlib
from datetime import datetime, timezone

from pymongo import MongoClient, UpdateOne

from pyspark.sql import SparkSession, functions as F
from pyspark.sql.types import (
    DoubleType,
    StringType,
    StructField,
    StructType
)


# =====================================================
# CONFIGURATION
# =====================================================

KAFKA = os.getenv(
    "KAFKA_BOOTSTRAP_SERVERS",
    "kafka:9092"
)

TOPIC = os.getenv(
    "KAFKA_TOPIC_GPS",
    "vehicle-gps"
)

MONGO_URI = os.environ["MONGO_URI"]

DB = os.getenv("MONGO_DATABASE", "fleetiq")

COL_GPS = os.getenv(
    "MONGO_COLLECTION_GPS",
    "gps_events"
)

COL_REJECTED = os.getenv(
    "MONGO_COLLECTION_REJECTED",
    "rejected_events"
)

CHECKPOINT = os.getenv(
    "CHECKPOINT_PATH",
    "/checkpoints/gps"
)

BATCH_SIZE = int(os.getenv("MONGO_BATCH_SIZE", "1000"))


# =====================================================
# SPARK SESSION
# =====================================================

spark = (
    SparkSession.builder
    .appName(
        os.getenv(
            "SPARK_APP_NAME",
            "FleetIQ-BigData"
        )
    )
    .config(
        "spark.sql.session.timeZone",
        "UTC"
    )
    .config(
        "spark.sql.shuffle.partitions",
        "4"
    )
    .getOrCreate()
)

spark.sparkContext.setLogLevel("WARN")


# =====================================================
# MONGODB INDEXES
# =====================================================

def initialize_mongodb():

    client = MongoClient(
        MONGO_URI,
        serverSelectionTimeoutMS=10000
    )

    client.admin.command("ping")

    db = client[DB]

    # Unique event identifier
    db[COL_GPS].create_index(
        [("event_id", 1)],
        unique=True,
        name="uniq_event_id"
    )

    # Vehicle history
    db[COL_GPS].create_index(
        [
            ("vehicle_id", 1),
            ("timestamp", -1)
        ],
        name="vehicle_timestamp"
    )

    # Geographical queries
    db[COL_GPS].create_index(
        [("location", "2dsphere")],
        name="gps_location_2dsphere"
    )

    # Rejected events
    db[COL_REJECTED].create_index(
        [("rejected_at", -1)],
        name="rejected_date"
    )

    print("MongoDB connected successfully")
    print("Indexes initialized")

    client.close()


initialize_mongodb()


# =====================================================
# GPS SCHEMA
# =====================================================

SCHEMA = StructType([

    StructField(
        "event_id",
        StringType(),
        True
    ),

    StructField(
        "vehicle_id",
        StringType(),
        True
    ),

    StructField(
        "event_type",
        StringType(),
        True
    ),

    StructField(
        "timestamp",
        StringType(),
        True
    ),

    StructField(
        "speed_kmh",
        DoubleType(),
        True
    ),

    StructField(
        "source",
        StringType(),
        True
    ),

    StructField(
        "location",
        StructType([

            StructField(
                "latitude",
                DoubleType(),
                True
            ),

            StructField(
                "longitude",
                DoubleType(),
                True
            )

        ]),
        True
    )

])


# =====================================================
# TIMESTAMP CONVERSION
# =====================================================

def parse_ts(value):

    return (
        datetime.fromisoformat(
            value.replace("Z", "+00:00")
        )
        .astimezone(timezone.utc)
    )


# =====================================================
# WRITE VALID EVENTS
# =====================================================

def write_valid(rows):

    client = MongoClient(
        MONGO_URI,
        serverSelectionTimeoutMS=10000
    )

    db = client[DB]
    collection = db[COL_GPS]

    operations = []

    try:

        for r in rows:

            try:

                doc = {
                    "event_id": r.event_id,
                    "vehicle_id": r.vehicle_id,
                    "event_type": r.event_type,
                    "timestamp": parse_ts(r.timestamp),
                    "speed_kmh": float(r.speed_kmh),
                    "source": r.source,

                    # GeoJSON: longitude puis latitude
                    "location": {
                        "type": "Point",
                        "coordinates": [
                            float(r.location.longitude),
                            float(r.location.latitude)
                        ]
                    }
                }

                operations.append(
                    UpdateOne(
                        {
                            "event_id": r.event_id
                        },
                        {
                            "$set": doc,
                            "$setOnInsert": {
                                "ingested_at": datetime.now(timezone.utc)
                            }
                        },
                        upsert=True
                    )
                )

            except (ValueError, TypeError, AttributeError):

                print(
                    f"Impossible de convertir event_id={r.event_id}",
                    flush=True
                )

                continue

            if len(operations) >= BATCH_SIZE:

                collection.bulk_write(
                    operations,
                    ordered=False
                )

                operations.clear()

        if operations:

            collection.bulk_write(
                operations,
                ordered=False
            )

    finally:

        client.close()


# =====================================================
# WRITE INVALID EVENTS
# =====================================================

def write_invalid(rows):

    client = MongoClient(
        MONGO_URI,
        serverSelectionTimeoutMS=10000
    )

    collection = client[DB][COL_REJECTED]

    operations = []

    try:

        for r in rows:

            raw = r.raw or ""
            reason = r.reason or "Erreur inconnue"

            # Deterministic ID:
            # same invalid message -> same MongoDB document
            identifier = hashlib.sha256(
                f"{raw}|{reason}".encode("utf-8")
            ).hexdigest()

            doc = {
                "raw": raw,
                "reason": reason,
                "rejected_at": datetime.now(timezone.utc)
            }

            operations.append(
                UpdateOne(
                    {
                        "_id": identifier
                    },
                    {
                        "$setOnInsert": doc
                    },
                    upsert=True
                )
            )

            if len(operations) >= BATCH_SIZE:

                collection.bulk_write(
                    operations,
                    ordered=False
                )

                operations.clear()

        if operations:

            collection.bulk_write(
                operations,
                ordered=False
            )

    finally:

        client.close()


# =====================================================
# VALIDATION
# =====================================================

def process_batch(batch_df, batch_id):

    if batch_df.isEmpty():
        return

    df = batch_df.cache()

    try:

        e = F.col("e")

        lat = e["location"]["latitude"]
        lon = e["location"]["longitude"]
        speed = e["speed_kmh"]

        reason = (

            F.when(
                e.isNull(),
                "JSON invalide"
            )

            .when(
                e["event_id"].isNull()
                | (F.trim(e["event_id"]) == ""),
                "event_id manquant"
            )

            .when(
                e["vehicle_id"].isNull()
                | (F.trim(e["vehicle_id"]) == ""),
                "vehicle_id manquant"
            )

            .when(
                e["event_type"] != "gps_position",
                "type evenement invalide"
            )

            .when(
                e["timestamp"].isNull()
                | (F.trim(e["timestamp"]) == "")
                | F.to_timestamp(e["timestamp"]).isNull(),
                "timestamp manquant ou invalide"
            )

            .when(
                lat.isNull() | lon.isNull(),
                "position manquante"
            )

            .when(
                (lat < -90)
                | (lat > 90)
                | (lon < -180)
                | (lon > 180),
                "position hors limites"
            )

            .when(
                speed.isNull(),
                "vitesse manquante"
            )

            .when(
                speed < 0,
                "vitesse negative"
            )

            .when(
                speed > 300,
                "vitesse irrealiste"
            )

        )

        flagged = df.withColumn(
            "reason",
            reason
        )

        # Valid events
        valid = (
            flagged
            .filter(F.col("reason").isNull())
            .select("e.*", "raw")
            .dropDuplicates(["event_id"])
        )

        # Invalid events
        invalid = (
            flagged
            .filter(F.col("reason").isNotNull())
            .select("raw", "reason")
        )

        n_valid = valid.count()
        n_invalid = invalid.count()

        # MongoDB writes
        if n_valid > 0:

            valid.rdd.foreachPartition(
                write_valid
            )

        if n_invalid > 0:

            invalid.rdd.foreachPartition(
                write_invalid
            )

        print(
            f"[batch {batch_id}] "
            f"valides={n_valid} "
            f"rejetes={n_invalid}",
            flush=True
        )

    finally:

        df.unpersist()


# =====================================================
# READ KAFKA STREAM
# =====================================================

raw = (
    spark.readStream
    .format("kafka")

    .option(
        "kafka.bootstrap.servers",
        KAFKA
    )

    .option(
        "subscribe",
        TOPIC
    )

    .option(
        "startingOffsets",
        "earliest"
    )

    .option(
        "failOnDataLoss",
        "false"
    )

    .option(
        "maxOffsetsPerTrigger",
        "10000"
    )

    .load()
)


# =====================================================
# PARSE JSON
# =====================================================

parsed = raw.select(

    F.from_json(
        F.col("value").cast("string"),
        SCHEMA
    ).alias("e"),

    F.col("value")
    .cast("string")
    .alias("raw")

)


# =====================================================
# START STREAMING
# =====================================================

query = (

    parsed.writeStream

    .foreachBatch(
        process_batch
    )

    .option(
        "checkpointLocation",
        CHECKPOINT
    )

    .trigger(
        processingTime="5 seconds"
    )

    .start()

)

print(
    "FleetIQ Kafka -> Spark -> MongoDB started",
    flush=True
)

query.awaitTermination()
