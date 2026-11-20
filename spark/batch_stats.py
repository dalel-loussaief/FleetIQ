"""Job Spark batch FleetIQ : gps_events -> vehicle_statistics (par véhicule et par jour).

Calcule : nombre d'événements, vitesse moyenne et max, distance parcourue (km),
premier et dernier événement. Écrit en UPSERT sur (vehicle_id, date).
"""
import os
from datetime import datetime, timezone

from pymongo import MongoClient, UpdateOne
from pyspark.sql import SparkSession, Window, functions as F
from pyspark.sql.types import (DoubleType, StringType, StructField, StructType,
                               TimestampType)

MONGO_URI = os.environ["MONGO_URI"]
DB = os.getenv("MONGO_DATABASE", "fleetiq")
COL_GPS = os.getenv("MONGO_COLLECTION_GPS", "gps_events")
COL_STATS = os.getenv("MONGO_COLLECTION_STATISTICS", "vehicle_statistics")

spark = (SparkSession.builder.appName("FleetIQ-BatchStats")
         .config("spark.sql.session.timeZone", "UTC").getOrCreate())
spark.sparkContext.setLogLevel("WARN")

client = MongoClient(MONGO_URI)
db = client[DB]

rows = [
    (d["vehicle_id"], d["timestamp"].replace(tzinfo=None), float(d["speed_kmh"]),
     float(d["location"]["coordinates"][1]), float(d["location"]["coordinates"][0]))
    for d in db[COL_GPS].find({}, {"vehicle_id": 1, "timestamp": 1, "speed_kmh": 1,
                                   "location": 1, "_id": 0})
]
if not rows:
    print("Aucun événement dans gps_events : rien à calculer.")
    raise SystemExit(0)

schema = StructType([
    StructField("vehicle_id", StringType()),
    StructField("ts", TimestampType()),
    StructField("speed", DoubleType()),
    StructField("lat", DoubleType()),
    StructField("lon", DoubleType()),
])
df = spark.createDataFrame(rows, schema).withColumn("date", F.to_date("ts"))

# Distance haversine entre deux points consécutifs d'un même véhicule et d'un même jour
w = Window.partitionBy("vehicle_id", "date").orderBy("ts")
df = (df.withColumn("plat", F.lag("lat").over(w))
        .withColumn("plon", F.lag("lon").over(w)))
dlat = F.radians(F.col("lat") - F.col("plat"))
dlon = F.radians(F.col("lon") - F.col("plon"))
a = (F.sin(dlat / 2) ** 2
     + F.cos(F.radians("plat")) * F.cos(F.radians("lat")) * F.sin(dlon / 2) ** 2)
df = df.withColumn("seg_km", F.when(F.col("plat").isNotNull(),
                                    2 * 6371.0 * F.asin(F.sqrt(a))).otherwise(0.0))

stats = (df.groupBy("vehicle_id", "date").agg(
    F.count("*").alias("event_count"),
    F.round(F.avg("speed"), 2).alias("avg_speed_kmh"),
    F.max("speed").alias("max_speed_kmh"),
    F.round(F.sum("seg_km"), 3).alias("distance_km"),
    F.min("ts").alias("first_event"),
    F.max("ts").alias("last_event"),
)).collect()

now = datetime.now(timezone.utc)
ops = []
for s in stats:
    doc = {
        "vehicle_id": s.vehicle_id,
        "date": s.date.isoformat(),
        "event_count": s.event_count,
        "avg_speed_kmh": s.avg_speed_kmh,
        "max_speed_kmh": s.max_speed_kmh,
        "distance_km": s.distance_km,
        "first_event": s.first_event,
        "last_event": s.last_event,
        "computed_at": now,
    }
    ops.append(UpdateOne({"vehicle_id": doc["vehicle_id"], "date": doc["date"]},
                         {"$set": doc}, upsert=True))
if ops:
    db[COL_STATS].bulk_write(ops, ordered=False)
print(f"{len(ops)} lignes écrites dans {COL_STATS}")
client.close()
