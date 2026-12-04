# FleetIQ — Project Context

> Source of truth: the French *cahier des charges* (specification) provided by the user, cross-checked against the code/configuration already present in this repository.
> This file is the shared context for all later design and implementation work (Odoo extensions, field design, Big Data pipeline).

---

## 1. Project summary

**FleetIQ** = *Système de gestion de flotte automobile* combining:

- an **Odoo 17 ERP** for day-to-day fleet operations (vehicles, drivers, missions, fuel, maintenance, incidents);
- a **Big Data pipeline** for high-volume telemetry (GPS positions, technical events, mission events): **Kafka → Spark → MongoDB**;
- a **Python connector** that exchanges references/aggregates between Odoo (PostgreSQL) and MongoDB;
- dashboards/KPIs built from the available data.

**Explicitly out of scope:** Machine Learning / Deep Learning, predictive failure or delay prediction, predictive route optimisation, mandatory purchase of GPS hardware (a simulator is acceptable).

**Academic context:** République Tunisienne — Ministère de l'Enseignement Supérieur et de la Recherche Scientifique, IT Business School. Prepared by Laith Mahdi & Dalel Loussaief, supervised by Dalel Ayed. Year 2026–2027. Duration: ~8 weeks.

---

## 2. Problem statement & objectives

**Problem:** How to integrate an Odoo ERP with a Big Data architecture in order to manage fleet operations while collecting, processing, storing and analysing large volumes of fleet data without overloading the transactional ERP?

**General objective:** a centralised fleet management solution based on Odoo + Kafka + Spark + MongoDB.

**Specific objectives:**

1. Configure Odoo and extend its fleet modules where needed.
2. Collect real or simulated GPS / operational events.
3. Transport events through Kafka and process them with Spark.
4. Store events and history in MongoDB.
5. Synchronise useful data between Odoo and the Big Data platform.
6. Produce operational indicators and dashboards.

---

## 3. Functional scope

### Included

- Vehicle & driver management (fiches).
- Mission creation and tracking (departure, destination, planned/real times, status).
- Fuel logs (volume, cost, date, odometer) and maintenance interventions (priority, cost, status, simple reminder rules by date or mileage).
- Incident and delay recording (date, type, linked mission).
- GPS/telemetry collection and processing.
- NoSQL storage, historical statistics, dashboards.
- Odoo ↔ Big Data synchronisation, users & access rights.

### Excluded

- ML/DL, prediction, predictive optimisation.
- Mandatory real GPS sensors / paid GPS provider — `gps_simulator` or JSON/CSV files are acceptable.

---

## 4. Architecture

```
Sources GPS / simulateur ──▶ Kafka ──▶ Spark ──▶ MongoDB
        Odoo ERP/PostgreSQL ──▶ Kafka        MongoDB ──▶ Dashboards ──▶ Odoo
```

| Component | Role |
|---|---|
| Odoo 17 + PostgreSQL | Transactional business data (vehicles, drivers, missions, fuel, maintenance, incidents). Standard `fleet` and `maintenance` modules are privileged, completed by custom Python modules. |
| Collection | GPS devices, sensors, apps, files or Python simulator producing structured JSON events. |
| Apache Kafka | Event transport via topics, partitioned by event type. |
| Apache Spark | Validation, normalisation, invalid/duplicate detection, streaming + batch aggregations. |
| MongoDB | Events, GPS positions, history, aggregated results. **Does not replace PostgreSQL.** Raw GPS is not systematically copied into Odoo's DB. |
| Integration | Odoo API + Python services to exchange references and indicators. |

**Key DB separation rule:** Odoo keeps its business data in PostgreSQL; MongoDB holds the heavy/historical event data. This avoids stuffing all GPS points into the ERP database.

---

## 5. Current implementation state (as found in the repository)

### Services (`docker-compose.yml`)

| Service | Image/version | Port / notes |
|---|---|---|
| `postgres` | postgres:15 | internal, env `${PG_PASSWORD}` |
| `odoo` | odoo:17.0 | host `8070` → `8069`; addons mounted from `./odoo/addons`; config `./odoo/odoo.conf` |
| `kafka` | confluentinc/cp-kafka:7.7.1 | KRaft single node, host `9092`; auto-create topics disabled |
| `kafka-init` | same image | creates topics once |
| `mongo` | mongo:7.0 | host `27017`, auth `${MONGO_USER}`/`${MONGO_PASSWORD}` |
| `mongo-express` | 1.0.2 | host `8081` |
| `spark-stream` | built from `./spark` | `spark-submit --master local[*]`, Kafka package `spark-sql-kafka-0-10_2.12:3.5.1`, checkpoint volume |
| `traccar` | traccar/traccar:6.16 | GPS tracking, host `8082` / `5055` |
| `connector` | built from `./connector` | FastAPI-style service, host `8000` |
| `elasticsearch` / `kibana` / `logstash` | 9.5.7 | ES `127.0.0.1:9201`, Kibana `127.0.0.1:5602`; Logstash reads Kafka and writes `fleet-gps-*` indices |

**Kafka topics created by `kafka-init`:**
`vehicle-gps`, `vehicle-trips`, `fuel-events`, `mission-events`, `maintenance-events`, `invalid-events` (3 partitions each).

**Other code present:**
- `simulator/producer.py`, `simulator/load_test.py`, `producer/kafka_producer.py` — event generators.
- `spark/stream_job.py`, `spark/batch_stats.py` — streaming validation/aggregation and batch statistics.
- `connector/main.py` — Odoo/MongoDB bridge.
- `scripts/seed_odoo.py`, `scripts/init_mongo.py` — seeding helpers.
- `logstash/pipeline/fleet.conf`, `fleet-gps-template.json` — Elasticsearch ingestion.
- `.env` / `.env.example` — credentials (must never be committed; `.gitignore` present).
- README contains local setup commands (DB creation, module installation, logs, reset).

### Existing Odoo module: `odoo/addons/fleet_mission` (v17.0.1.0.0)

Depends on `fleet` + `maintenance`. Models:

1. **`fleet.vehicle` (inherited)** — adds `vehicle_ref` (`Char`, unique SQL constraint) = Big Data reference (`VEH-001` style), shown in the vehicle form after `license_plate`.
2. **`fleet.mission`** — `name`, `vehicle_id` (required), `driver_id` (`res.partner`), `origin`, `destination`, `planned_start`, `planned_end`, `actual_start`, `actual_end`, `state` (`planned / ongoing / done / cancelled / late`), `incident_ids` (1→many). Ordered by `planned_start desc`.
3. **`fleet.incident`** — `name`, `mission_id`, `vehicle_id`, `date`, `type` (`delay / breakdown / accident / other`), `description`.

Views: mission tree/form (statusbar), incident tree/form, inherited vehicle form, actions + menus "Missions" / "Incidents". Access rights in `security/ir.model.access.csv`.

> **Observation / improvement area:** the module currently covers vehicles↔Big Data reference, missions and incidents only. The cahier des charges also asks for fuel tracking, maintenance follow-up (beyond the standard `maintenance` module), driver availability/licence data, GPS last-position/history consultation, KPI dashboards and synchronisation status/traceability. These were the natural places for the requested "add some functionality in Odoo" work.

### Extension added: `odoo/addons/fleet_equipment` (2026-12-04)

Following the user's request, a new modular addon was designed and implemented for **Matériel / équipements** and **Matières / consommables**, plus ERP improvements (operational vehicle status, cost rollups, dashboard, sync journal). It depends on `fleet`, `maintenance` and `fleet_mission` and does not modify the existing module.

- Detailed field design: [`docs/conception_materiel_consommables.md`](docs/conception_materiel_consommables.md)
- New models: `fleet.equipment.category`, `fleet.equipment`, `fleet.equipment.assignment`, `fleet.consumable`, `fleet.consumable.move`, `fleet.sync.log`, `fleet.dashboard` (single stored record).
- Extended models: `fleet.vehicle`, `fleet.mission` (including client, distance, price, tax, invoice reference and state), `maintenance.request`.
- A root **FleetIQ** menu consolidates the dashboard and all fleet data (vehicles, missions, invoices, incidents, equipment, consumables, moves, sync).
- Mission invoicing is implemented: `FAC/AAAA/NNNN` sequence, **Facturer & imprimer** button, and an A4 QWeb PDF report (`fleet_equipment.report_mission_invoice`). The redesigned invoice shows a clear invoice number, client block, mission details, line table, VAT/totals and footer. Printing through the **Print** menu also assigns the invoice reference and validates the document, so a PDF is never generated without an ID. Invoices are listed under **FleetIQ → Factures**.
- The demo company is configured as **FleetIQ** (Tunis) with TND currency when the database still uses Odoo's default `My Company`/USD, so the invoice header and amounts look realistic.
- Demo data (8 vehicles, 4 clients, 9 billable missions, 8 equipment, 5 consumables, 13 moves, sync logs) was loaded into the `fleetiq` database via `scripts/seed_fleetiq_data.py`; dashboard indicators are now non-zero.
- The FastAPI connector is a default Docker service; Swagger is available at `http://localhost:8000/docs` after `docker compose up -d`.
- Project-local OpenCode skills were added under `.opencode/skills/`: `frontend-design`, `odoo-ui-design`, `qweb-report-design`.
- Big Data extension points are documented but not yet enabled (no new Kafka topics/collections created in this step). MongoDB was empty at the time of seeding, so Big Data KPIs are not yet displayed in Odoo.

---

## 6. Data contracts

### Event JSON (minimum fields)

```json
{
  "event_id": "evt-10001",
  "vehicle_id": "VEH-001",
  "event_type": "gps_position",
  "timestamp": "2026-10-16T08:30:00Z",
  "location": {"latitude": 36.8008, "longitude": 10.1800},
  "speed_kmh": 55.5,
  "source": "gps_simulator"
}
```

Rules: unique `event_id`, consistent vehicle references with Odoo, validated mandatory fields, normalised dates/units, invalid messages isolated and logged, duplicate mitigation.

### MongoDB collections

| Collection | Content |
|---|---|
| `gps_events` | Positions, coordinates, timestamp, speed, vehicle. |
| `telemetry_events` | Technical measurements/events. |
| `fuel_events` | Volumes, costs, fuel events. |
| `mission_events` | Mission status changes/events. |
| `maintenance_events` | Interventions, costs, statuses. |
| `vehicle_statistics` | Aggregates per vehicle and period. |

Indexes: unique event IDs, indexes on `vehicle_id` and dates, optional geospatial index on location. Auth enabled, backups documented.

### Integration rules

- Vehicle/mission references are exposed by Odoo or pushed to the connector so events can be attached to business entities.
- Spark-computed statistics can be exposed to Odoo through an API/service.
- Raw GPS is **not** copied wholesale into PostgreSQL.
- APIs must be protected, validated, handle retries/errors, avoid duplicates, and document exchanged fields.

---

## 7. KPIs / dashboards

- **Fleet:** vehicles available / on mission / immobilised.
- **Missions:** planned & completed missions, delays, durations.
- **Costs:** fuel consumption & expense, maintenance cost.
- **Big Data:** events received / processed / rejected, throughput, processing latency, stored volume.

No ML-based predictions.

---

## 8. Security & non-functional requirements

- Roles: **administrator, fleet manager, maintenance manager, analyst** — least privilege.
- No passwords/API keys in code (use `.env`).
- Services and databases authenticated; personal data restricted to authorised users; errors logged.
- Solution must be testable, documented, modular (easy to add vehicles/event types).
- Tests measure throughput, storage latency, response times, resource usage on defined volumes; verify recovery, consistency, backups.

---

## 9. Delivery plan & acceptance criteria

8 weeks: (1) requirements/architecture → (2) Odoo install → (3) Fleet/missions/maintenance → (4) Kafka+MongoDB → (5) Spark → (6) connector → (7) dashboards & integration tests → (8) fixes & documentation.

Demo scenario: create a vehicle + mission in Odoo → simulator emits GPS to Kafka → Spark validates/aggregates → MongoDB stores → statistics exposed to connector → dashboard in Odoo. No GPS hardware and no ML required.

Acceptance: vehicles/drivers/missions/maintenance manageable in Odoo; events flow Kafka→Spark→MongoDB; invalid events detected & logged; statistics match test data; indicators visible in Odoo/an integrated dashboard; deployment & tests reproducible.

**Deliverables:** Odoo module code, Kafka producers/consumers, Spark jobs, MongoDB collections & indexes, connector, Docker configs, test data, test results, technical documentation.

---

## 10. Conventions to follow in future work

- Keep all new Odoo extensions as custom addons under `odoo/addons/` (Odoo 17, Python 3.10 style already used).
- Depend on `fleet` / `maintenance` rather than reimplementing standard objects; use `_inherit` for extensions and `_name` for new models.
- Prefix Big Data identifiers consistently (`VEH-001`, `evt-...`) so Odoo ↔ Kafka ↔ MongoDB joins work.
- Every new field must be documented (name, type, required?, default, relation, purpose, where it is displayed, and whether it is synchronised).
- Never commit secrets; extend `.env.example` when adding configuration.
- Respect the no-ML constraint: compute descriptive statistics only.
