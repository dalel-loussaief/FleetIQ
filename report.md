# FleetIQ — Rapport technique de soutenance (niveau ingénieur)

> **Projet :** FleetIQ — Plateforme intégrée de gestion de flotte  
> **Stack :** Odoo 17 (ERP) · PostgreSQL · Kafka · Spark Structured Streaming · MongoDB · FastAPI (connecteur) · Elasticsearch/Logstash/Kibana · Leaflet (carte)  
> **Date :** 2026-12-19  
> **Périmètre du rapport :** architecture globale, intégration Big Data, fonctionnement du chatbot, carte temps réel, synchronisation et choix d’ingénierie.  
> **Complément :** [`FONCTIONS_CLES_SOUTENANCE.md`](FONCTIONS_CLES_SOUTENANCE.md) détaille fonction par fonction les méthodes clés du module Odoo (commentées dans le code) et indique les parties à privilégier pour la soutenance.

---

## 1. Contexte et objectifs

FleetIQ répond à un besoin de gestion de flotte combinant deux mondes complémentaires :

- **Le monde métier (ERP)** : véhicules, missions, incidents, matériel, consommables, facturation, traçabilité. Ces données sont structurées, transactionnelles et fiables ; elles sont portées par **Odoo 17** et **PostgreSQL**.
- **Le monde Big Data (IoT/GPS)** : positions GPS brutes, événements de télémétrie, statistiques agrégées, volumes importants et flux continu. Ces données sont portées par **Kafka / Spark / MongoDB** (et optionnellement la pile Elastic).

L’objectif d’ingénierie est de **faire coopérer ces deux mondes sans les confondre** : l’ERP ne stocke pas les traces GPS brutes, tandis que la plateforme Big Data ne porte pas la logique métier de facturation ou de gestion de stock. Le lien se fait via un **connecteur API** dédié et des **références métier communes** (`VEH-001`, `EQ-001`, `CONS-001`, `evt-...`).

### Objectifs fonctionnels couverts
- Gestion des véhicules (référence Big Data `vehicle_ref`), missions, incidents.
- Gestion du matériel/équipements (affectation, historique, état, inspection).
- Gestion des consommables (catalogue, mouvements entrée/sortie, coût, alertes de stock).
- Facturation des missions (HT/TVA/TTC, séquence `FAC/AAAA/NNNN`, impression PDF QWeb).
- Tableau de bord opérationnel (KPI descriptifs).
- **Carte temps réel** des véhicules (positions GPS issues du Big Data).
- **Assistant (chatbot)** interne pour interroger l’état de la flotte.
- **Centre de synchronisation** Odoo ↔ Big Data (journal, état connecteur, push des références).

### Contraintes de conception respectées
- **Pas de Machine Learning** (rappels par règles simples, chatbot par règles).
- **Pas de données GPS brutes dans PostgreSQL** (elles restent dans MongoDB).
- **Références cohérentes** entre Odoo, Kafka et MongoDB.
- **Secrets externalisés** dans `.env` (mots de passe, clé API connecteur).
- **Traçabilité** des échanges via `fleet.sync.log` (statut, erreur, retries, `event_id`).

---

## 2. Architecture globale

### 2.1 Vue d’ensemble

```mermaid
flowchart LR
    subgraph SOURCES[Sources / Simulation]
        SIM[Simulateur GPS\nsimulator/producer]
    end

    subgraph ERP[Monde ERP - métier]
        ODOO[Odoo 17\nfleet_mission + fleet_equipment]
        PG[(PostgreSQL\nodoo DB)]
        ODOO <--> PG
    end

    subgraph BIGDATA[Monde Big Data - IoT/flux]
        KAFKA[(Kafka\nvehicle-gps, mission-events...)]
        SPARK[Spark Structured Streaming\nstream_job.py]
        MONGO[(MongoDB\ngps_events, vehicle_statistics,\nrejected_events, fleet_references)]
        LOGSTASH[Logstash]
        ES[(Elasticsearch)]
        KIBANA[Kibana]
        TRACCAR[Traccar\nGPS tracking]
    end

    subgraph BRIDGE[Couche d'intégration]
        API[Connecteur FastAPI\n/health /fleet/live /sync/run ...]
    end

    SIM -->|JSON GPS| KAFKA
    TRACCAR -.->|source GPS possible| KAFKA
    KAFKA -->|consume vehicle-gps| SPARK
    SPARK -->|upsert valides| MONGO
    SPARK -->|rejetés + raison| MONGO
    KAFKA --> LOGSTASH --> ES --> KIBANA

    ODOO <-->|XML-RPC lecture véhicules| API
    MONGO <-->|positions/stats/références| API
    ODOO -->|JSON-RPC /fleet_iq/*| UI[Interface Odoo Web / OWL]
    API -->|REST sécurisé X-API-Key| ODOO
```

### 2.2 Rôle de chaque composant

| Composant | Rôle | Port (local) |
|---|---|---|
| **Odoo 17** | ERP : saisie métier, règles de gestion, vues, facturation PDF, dashboard, chatbot, carte | `8070` |
| **PostgreSQL 15** | Base relationnelle Odoo | interne |
| **Kafka (KRaft)** | Bus d’événements temps réel (topics GPS/missions/maintenance/...) | `9092` (host) |
| **Spark Structured Streaming** | Consommation Kafka, validation, déduplication, écriture MongoDB | interne |
| **MongoDB 7** | Stockage NoSQL des événements GPS, statistiques, rejets, références | `27017` |
| **Connecteur FastAPI** | Pont Odoo ↔ MongoDB (API REST sécurisée) | `8000` |
| **Logstash** | Ingestion Kafka → Elasticsearch (indexation/observabilité) | interne |
| **Elasticsearch / Kibana** | Recherche/indexation et visualisation | `9201` / `5602` |
| **Traccar** | Serveur de tracking GPS (source/ingestion possible) | `8082` / `5055` |
| **Mongo Express** | Interface d’administration MongoDB | `8081` |

### 2.3 Démarrage (orchestration)

Le déploiement est orchestré par `docker-compose.yml`. Les dépendances critiques sont déclarées (`depends_on` + healthchecks) : Postgres/Odoo, Kafka, Mongo, puis Spark/Connector/Logstash/Kibana. Le topic Kafka `vehicle-gps` (et autres) est créé par le service `kafka-init`.

```bash
docker compose up -d
docker compose ps
curl http://localhost:8000/health
```

---

## 3. Modèle métier Odoo (ERP)

L’extension Odoo est organisée en deux modules :

- `fleet_mission` : base métier (référence véhicule Big Data, missions, incidents).
- `fleet_equipment` : extension (matériel, consommables, mouvements, journal de synchro, dashboard, facturation, UI carte/chat/sync).

### 3.1 Modèles principaux

| Modèle | Rôle | Points clés |
|---|---|---|
| `fleet.vehicle` (hérité) | Véhicule | `vehicle_ref` (clé Big Data, unique), `operational_state` calculé, `immobilized`, coûts consommables |
| `fleet.mission` | Mission/transport | véhicule, chauffeur, trajet, dates, état, incidents, facturation |
| `fleet.incident` | Incident | type (retard/panne/accident/autre), mission/véhicule |
| `fleet.equipment.category` | Catégorie matériel | code unique (ex. `CAT-GPS`) |
| `fleet.equipment` | Matériel/équipement | `ref` unique (`EQ-xxx`), état, affectation véhicule, inspection, coûts |
| `fleet.equipment.assignment` | Historique d’affectation | véhicule, dates, odomètre, motif |
| `fleet.consumable` | Consommable (catalogue) | `ref` unique (`CONS-xxx`), unité, coût, seuil min, stock calculé |
| `fleet.consumable.move` | Mouvement de stock | entrée/sortie, quantité, coût total, rattachement véhicule/matériel/mission/maintenance |
| `fleet.sync.log` | Journal de synchronisation | direction, ressource, `event_id` unique, statut, erreur, retries, payload |
| `fleet.dashboard` | KPI descriptifs | agrégats flotte/missions/coûts/stock/synchro (calculés) |

### 3.2 Règles de gestion importantes (implémentées)

- **Unicité des références** : contraintes SQL `unique` sur `vehicle_ref`, `ref` matériel, `ref` consommable, `invoice_ref`, `event_id` sync.
- **Statut opérationnel véhicule** (calculé/stoké) :
  - `immobilized` si le drapeau immobilisé est actif ;
  - sinon `on_mission` s’il existe une mission `ongoing/late` ;
  - sinon `available`.
  - Recalcul déclenché à la création/écriture/suppression de missions et au changement d’état.
- **Stock consommable** : `stock_qty = Σ entrées − Σ sorties` (calculé/stoké à partir des mouvements).
- **Coût mouvement** : `total_cost = quantity * unit_cost` (calculé/stoké).
- **Facturation mission** : `amount_untaxed = distance_km * unit_price`, TVA paramétrable, TTC calculé ; séquence `FAC/AAAA/NNNN` ; impression QWeb A4.
- **Traçabilité synchro** : `fleet.sync.log` conserve sens, ressource, référence, statut, date, nombre de tentatives, message d’erreur, payload.

### 3.3 Vues et expérience utilisateur Odoo

- Vues `tree/form` pour matériel, catégories, affectations, consommables, mouvements, journal de synchro.
- Extensions de vues `fleet.vehicle` et `fleet.mission` (onglet matériel/consommables, onglet facturation).
- Menu racine **FleetIQ** : Tableau de bord, Véhicules, Missions, Factures, Incidents, Matériels, Consommables, Mouvements, Synchronisation Big Data.
- Assets frontend Odoo (`web.assets_backend`) : Leaflet, SCSS, templates OWL/XML, composants JS (dashboard, carte live, assistant, centre de sync, dialog).

---

## 4. Lien avec le Big Data (pipeline bout en bout)

C’est le point central de l’architecture : **comment une position GPS simulée devient une information exploitable dans Odoo, sans polluer l’ERP**.

### 4.1 Chaîne de données (flux temps réel)

1. **Production d’événements GPS** (simulateur/producer)  
   Les scripts `simulator/producer.py` / `simulator/load_test.py` / `producer/kafka_producer.py` publient des messages JSON dans Kafka (topic `vehicle-gps`).

2. **Bus d’événements Kafka**  
   Kafka découple producteurs et consommateurs. Le topic `vehicle-gps` est créé au démarrage (`kafka-init`). Les messages sont conservés et rejouables (offsets), ce qui améliore la résilience.

3. **Traitement streaming Spark (`spark/stream_job.py`)**  
   Spark lit Kafka en **Structured Streaming** (`readStream`, trigger 5 s, checkpoint). Pour chaque micro-batch :
   - parse JSON selon un schéma explicite ;
   - valide les champs (présence, type d’événement, timestamp, latitude/longitude, vitesse réaliste) ;
   - déduplique par `event_id` dans le batch ;
   - écrit les valides dans MongoDB `gps_events` (UPSERT sur `event_id`) ;
   - écrit les invalides dans MongoDB `rejected_events` avec la **raison du rejet** (idempotence via hash déterministe).

4. **Stockage MongoDB (NoSQL)**  
   - `gps_events` : documents GPS normalisés (GeoJSON `Point`, `[longitude, latitude]`), index unique `event_id`, index `(vehicle_id, timestamp)`, index géospatial `2dsphere`.
   - `rejected_events` : événements rejetés traçables (audit qualité de données).
   - `vehicle_statistics` : statistiques agrégées (consultées par le connecteur).
   - `fleet_references` : références véhicules poussées depuis Odoo (synchronisation).

5. **Exposition par le connecteur FastAPI (`connector/main.py`)**  
   Le connecteur lit MongoDB et Odoo, puis expose une API REST propre pour le frontend Odoo. Il constitue la **frontière** entre le monde Big Data et l’ERP.

6. **Consommation dans Odoo**  
   Les contrôleurs JSON Odoo (`/fleet_iq/*`) appellent le connecteur, puis les composants OWL affichent la carte, l’état de synchro et les réponses de l’assistant.

### 4.2 Pourquoi cette séparation est un bon choix d’ingénierie

- **Performance & volume** : les positions GPS sont fréquentes ; PostgreSQL ERP n’est pas la cible adaptée pour du brut IoT haute fréquence.
- **Responsabilités claires** : Odoo = vérité métier ; MongoDB = vérité télémétrie/événements.
- **Résilience** : Kafka bufferise, Spark reprend via checkpoint, MongoDB upsert évite les doublons.
- **Qualité de donnée** : les événements invalides ne sont pas perdus (collection `rejected_events` + raison).
- **Interopérabilité** : le connecteur fournit un contrat API simple, réutilisable (Odoo aujourd’hui, autre client demain).

### 4.3 Contrat de données GPS (côté streaming)

Le schéma Spark attend notamment :

```json
{
  "event_id": "evt-...",
  "vehicle_id": "VEH-001",
  "event_type": "gps_position",
  "timestamp": "2026-12-04T10:00:00Z",
  "speed_kmh": 42.5,
  "source": "simulator",
  "location": { "latitude": 36.8, "longitude": 10.18 }
}
```

**Règles de validation (Spark)** : JSON valide, `event_id`/`vehicle_id` présents, `event_type == gps_position`, timestamp ISO valide, coordonnées dans les bornes, vitesse présente et réaliste (0–300 km/h).  
**Effet** : un événement invalide est journalisé (rejeté) au lieu de corrompre la base de données.

### 4.4 Connecteur FastAPI : contrat d’intégration

Le connecteur (`connector/main.py`) expose :

| Endpoint | Méthode | Source | Usage |
|---|---|---|---|
| `/health` | GET | API + Mongo ping | supervision |
| `/vehicles` | GET | Odoo (XML-RPC) | liste des véhicules ayant un `vehicle_ref` |
| `/vehicles/{ref}/last-position` | GET | MongoDB `gps_events` | dernière position |
| `/vehicles/{ref}/history` | GET | MongoDB `gps_events` | historique (fenêtre temps/limit) |
| `/stats/{ref}` | GET | MongoDB `vehicle_statistics` | stats agrégées |
| `/vehicles/{ref}/summary` | GET | Odoo + MongoDB | fiche consolidée (bouton Odoo) |
| `/fleet/live` | GET | Odoo + MongoDB | positions live de toute la flotte (carte) |
| `/sync/status` | GET | MongoDB | compteurs GPS/stats/références + dernier GPS |
| `/sync/run` | POST | Odoo → MongoDB | upsert des références véhicules dans `fleet_references` |

**Sécurité API** : toutes les routes (sauf `/health`) exigent l’en-tête `X-API-Key`.  
**Côté Odoo** : le contrôleur lit `CONNECTOR_URL` et `CONNECTOR_API_KEY` (variables d’environnement / paramètres système) et appelle le connecteur en HTTP JSON.  
**Côté Odoo→connecteur (références)** : le connecteur s’authentifie à Odoo par **XML-RPC** (`/xmlrpc/2/common` + `/xmlrpc/2/object`) pour lire `fleet.vehicle`.

### 4.5 Logstash / Elasticsearch / Kibana (observabilité)

La pile Elastic complète la chaîne Big Data pour l’**indexation et la visualisation** :
- Logstash consomme les événements (pipeline `logstash/pipeline/logstash.conf`) ;
- Elasticsearch indexe les documents ;
- Kibana permet l’exploration/visualisation (dashboards analytiques).

Dans l’architecture FleetIQ, **MongoDB** est utilisé par l’application (connecteur/carte/assistant) pour les accès opérationnels temps réel, tandis qu’**Elastic** est orienté recherche/visualisation et exploitation analytique.

---

## 5. Carte temps réel (fonctionnement détaillé)

La carte temps réel est la fonctionnalité qui matérialise le lien Big Data → interface métier.

### 5.1 Composants impliqués

- **Frontend Odoo (OWL)** : `static/src/js/fleet_live_map.js` + template `fleet_components.xml` + Leaflet (`static/src/lib/leaflet/*`).
- **Contrôleur Odoo** : `controllers/controllers.py` (`/fleet_iq/live`, `/fleet_iq/history`).
- **Connecteur** : `/fleet/live`, `/vehicles/{ref}/history`.
- **Données** : MongoDB `gps_events` (+ références véhicule Odoo).

### 5.2 Séquence d’exécution

```mermaid
sequenceDiagram
    participant U as Utilisateur Odoo
    participant OWL as FleetLiveMap (OWL/Leaflet)
    participant OC as Contrôleur Odoo /fleet_iq
    participant C as Connecteur FastAPI
    participant M as MongoDB
    participant O as Odoo (XML-RPC)

    U->>OWL: Ouvre le dashboard / carte
    OWL->>OC: rpc('/fleet_iq/live')
    OC->>C: GET /fleet/live (X-API-Key)
    C->>O: XML-RPC search_read fleet.vehicle(vehicle_ref != False)
    C->>M: find_one last gps_events par vehicle_id
    M-->>C: dernière position par véhicule
    C-->>OC: liste véhicules + lat/lon/speed/level/age
    OC-->>OWL: {ok, vehicles, fetched_at}
    OWL->>OWL: Affiche marqueurs Leaflet + couleurs par niveau

    U->>OWL: Clique sur VEH-001
    OWL->>OC: rpc('/fleet_iq/history', {ref, limit})
    OC->>C: GET /vehicles/VEH-001/history?limit=120
    C->>M: find gps_events(vehicle_id=VEH-001) tri desc
    M-->>C: points historiques
    C-->>OC: historique
    OC-->>OWL: points
    OWL->>OWL: Trace le trajet (polyline) + marqueur départ + marqueur live
```

### 5.3 Logique côté backend (Odoo / connecteur)

- Le contrôleur Odoo valide la référence véhicule avec une regex (`VEH-\d{3}`) avant d’appeler l’historique.
- Le connecteur construit la vue « flotte live » en croisant :
  - la **liste des véhicules Odoo** ayant une `vehicle_ref` (source métier),
  - la **dernière position MongoDB** pour chaque référence (source télémétrie).
- Le connecteur calcule un **niveau d’activité** :
  - `moving` si vitesse ≥ 5 km/h,
  - `idle` si 0.5 < vitesse < 5,
  - `stopped` si vitesse ≤ 0.5,
  - `stale` si la dernière position est trop ancienne (`age_limit`),
  - `unknown` si aucune position.
- La réponse renvoie des coordonnées agrégées (lat/lon/vitesse/timestamp/âge), pas la base brute complète.

### 5.4 Logique côté frontend (Leaflet/OWL)

- Initialisation de la carte Leaflet (centre Tunisie, tuiles OpenStreetMap).
- Chargement initial + **auto-refresh toutes les 10 secondes** (`setInterval`).
- Marqueurs `circleMarker` colorés selon le niveau (`moving/idle/stopped/stale/unknown`).
- Popup HTML par véhicule : référence, plaque, chauffeur, vitesse, niveau, âge de la position.
- Sélection d’un véhicule :
  - appel `/fleet_iq/history` ;
  - remise en ordre chronologique des points ;
  - tracé d’une polyligne (trajet) + point de départ `A` + marqueur « en direct » ;
  - ajustement automatique du zoom (`fitBounds`).
- Gestion des états UI : chargement, erreur connecteur, pause auto-refresh, effacement du trajet.

### 5.5 Propriété importante (conformité architecture)

La carte affiche des positions GPS **issues de MongoDB via le connecteur**.  
Odoo ne persiste pas l’historique brut des positions GPS dans PostgreSQL : il consomme une **vue agrégée temps réel** adaptée à l’exploitation métier.

---

## 6. Chatbot / Assistant FleetIQ (fonctionnement détaillé)

L’assistant FleetIQ est un chatbot **interne, déterministe, basé sur règles** (pas d’IA générative, pas de ML), ce qui le rend fiable, explicable et conforme à la contrainte du projet.

### 6.1 Composants impliqués

- **Frontend OWL** : `static/src/js/fleet_assistant.js` + template `FleetAssistant` dans `fleet_components.xml`.
- **Backend Odoo** : route JSON `/fleet_iq/chat` dans `controllers/controllers.py`.
- **Sources de données** : ORM Odoo (missions, incidents, véhicules, stock, mouvements, sync logs, factures) + connecteur Big Data (position GPS).

### 6.2 Séquence de traitement d’un message

```mermaid
sequenceDiagram
    participant U as Utilisateur
    participant UI as Assistant OWL
    participant O as Contrôleur Odoo /fleet_iq/chat
    participant DB as PostgreSQL (ORM Odoo)
    participant C as Connecteur FastAPI
    participant M as MongoDB

    U->>UI: Saisit une question
    UI->>O: rpc('/fleet_iq/chat', {message})
    O->>O: Normalisation texte + détection intention (mots-clés/règles)
    alt Question métier (missions/stock/factures/sync...)
        O->>DB: search / search_count / mapped()
        DB-->>O: agrégats métier
    else Question position véhicule (VEH-xxx)
        O->>C: GET /vehicles/VEH-001/last-position
        C->>M: find_one dernière position
        M-->>C: position
        C-->>O: lat/lon/vitesse/timestamp
    end
    O-->>UI: {answer, suggestions}
    UI-->>U: Affiche la réponse dans la conversation
```

### 6.3 Logique NLP (règles) implémentée

Le contrôleur applique une stratégie simple et robuste :

1. **Normalisation** : trim + passage en minuscules pour la détection.
2. **Détection d’intention par mots-clés** (ordre prioritaire) :
   - salutations → message d’accueil ;
   - aide/capacités → aide contextuelle ;
   - position/localisation + référence `VEH-\d{3}` → appel connecteur GPS ;
   - « retard » → missions en retard ;
   - « mission/trajet » → compteurs par état ;
   - « incident/panne/accident » → compteurs par type ;
   - « stock/consommable/alerte » → articles sous seuil ;
   - « synchronisation/kafka/mongo/big data » → état sync Odoo + compteur GPS MongoDB ;
   - « chiffre d’affaires/facture/revenu » → CA validé + brouillons ;
   - « coût/dépense/consommation » → coût consommables du mois ;
   - « véhicule/flotte » → disponibilité de la flotte.
3. **Fallback** : message d’aide avec exemples si l’intention n’est pas reconnue.

### 6.4 Exemples de questions supportées

- « Combien de missions en retard ? »
- « Où est VEH-001 ? »
- « Alertes de stock »
- « État de la synchronisation »
- « Chiffre d’affaires facturé »
- « Coût des consommables ce mois »

### 6.5 Pourquoi ce choix (niveau ingénieur)

- **Déterminisme et explicabilité** : la réponse est traçable (règle + requête ORM/API).
- **Sécurité** : pas d’appel à un LLM externe, pas de fuite de données.
- **Coût/complexité maîtrisés** : pas d’infrastructure ML.
- **Cohérence projet** : respecte la contrainte « pas de Machine Learning ».
- **Évolutivité** : on peut ensuite ajouter un moteur NLU/LLM en surcouche, mais l’API `/fleet_iq/chat` et les sources de données restent les mêmes.

### 6.6 Limites actuelles du chatbot

- Compréhension limitée aux formulations prévues (mots-clés).
- Pas de gestion fine du dialogue multi-tours (contexte conversationnel métier).
- Pas de génération libre : réponses basées sur des modèles de phrases.
- Dépendance à la disponibilité du connecteur pour les questions GPS/synchro Big Data.

---

## 7. Synchronisation Odoo ↔ Big Data

### 7.1 Principe

La synchronisation ne copie pas les données GPS brutes dans Odoo. Elle sert principalement à :
- **publier les références métier Odoo** (véhicules) vers MongoDB (`fleet_references`) ;
- **observer l’état** de la plateforme Big Data côté Odoo ;
- **journaliser** les échanges (succès/erreur/en attente) dans `fleet.sync.log`.

### 7.2 Implémentation

- **Backend connecteur** : `POST /sync/run`
  - lit les véhicules Odoo via XML-RPC ;
  - construit des opérations `UpdateOne(..., upsert=True)` sur `fleet_references` ;
  - exécute un `bulk_write` ;
  - retourne compteurs (véhicules, références upsertées, gps_events, statistics).
- **Backend Odoo** : `/fleet_iq/sync/status` et `/fleet_iq/sync/run`
  - agrège les compteurs `fleet.sync.log` ;
  - interroge le connecteur (`/sync/status`) ;
  - lors d’un run manuel, crée une ligne de journal (`MANUAL-SYNC`, statut `sent` ou `error`, payload JSON).
- **Frontend OWL** : `FleetSyncCenter`
  - affiche les compteurs (pending/sent/ack/error) ;
  - affiche la santé connecteur/MongoDB ;
  - affiche le journal récent ;
  - bouton « Synchroniser maintenant ».

### 7.3 Journal de synchronisation (`fleet.sync.log`)

Champs structurants :
- `direction` (`out` Odoo→Big Data / `in` Big Data→Odoo)
- `resource_type` (vehicle, equipment, consumable, statistics…)
- `record_ref` (clé métier : `VEH-001`, `MANUAL-SYNC`, etc.)
- `event_id` (unique, anti-doublon)
- `status` (`pending/sent/error/ack`)
- `sent_at`, `retry_count`, `error_message`, `payload`

Ce journal fournit une base de **gouvernance des échanges** (audit, diagnostic, reprise).

---

## 8. Déploiement, sécurité et qualité

### 8.1 Déploiement

- Orchestration Docker Compose (services isolés, réseau par défaut, volumes persistants).
- Variables sensibles dans `.env` (non versionnées) : `PG_PASSWORD`, `MONGO_USER/PASSWORD`, `CONNECTOR_API_KEY`, `MONGO_URI`, etc.
- Healthchecks : Postgres, Kafka, MongoDB, Elasticsearch, connecteur.

### 8.2 Sécurité

- **API connecteur protégée** par clé (`X-API-Key`) sauf healthcheck.
- **Secrets hors code** (env/paramètres).
- **Séparation des bases** : PostgreSQL (ERP) vs MongoDB (Big Data).
- **Validation d’entrée** côté connecteur/contrôleur (format `VEH-001`, bornes de dates/limites).
- **Droits Odoo** (groupes) sur les modèles métier (manager/user/maintenance/lecture).

### 8.3 Qualité et robustesse du flux Big Data

- Validation schéma + règles métier dans Spark.
- Déduplication (`event_id`).
- UPSERT idempotent (MongoDB) pour rejouer sans doublons.
- Checkpoint Spark pour reprise après arrêt.
- Collection de rejets avec raison (`rejected_events`) pour audit qualité.

### 8.4 Tests / validation (réalisés dans le projet)

Le projet documente des tests d’acceptation et une validation sur base `fleetiq` (installation module, calculs de stock/coût/statut, génération de facture PDF, synchro). Un script de démonstration (`scripts/seed_fleetiq_data.py`) permet de charger un jeu de données cohérent et idempotent.

---

## 9. Limites et perspectives (ouverture soutenance)

### 9.1 Limites actuelles

- Chatbot rule-based (pas de compréhension sémantique avancée).
- Synchronisation principalement orientée « références véhicules » (pas un bus bidirectionnel complet pour tous les objets).
- Carte basée sur dernier point + historique récent (pas de clustering, pas de replay temporel avancé).
- Supervision Elastic présente dans la stack, mais le couplage applicatif principal est MongoDB/Connecteur.

### 9.2 Perspectives d’amélioration

- **Temps réel renforcé** : WebSocket/SSE pour pousser les positions sans polling 10 s.
- **Synchro événementielle sortante** : publier les événements Odoo (mission/matériel/consommable) vers Kafka avec schéma versionné.
- **Data quality & gouvernance** : tableau de bord qualité (taux de rejet, latence, complétude GPS).
- **Sécurité** : rotation des clés API, TLS inter-services, RBAC plus fin sur endpoints connecteur.
- **Analytics** : calcul Spark des `vehicle_statistics` enrichies (distance, arrêts, conduite) et restitution Odoo.
- **Chatbot** : ajout d’un NLU léger ou LLM local avec garde-fous, en conservant les requêtes déterministes côté données.

---

## 10. Conclusion

FleetIQ démontre une architecture d’ingénierie hybride **ERP + Big Data** cohérente et pragmatique :

- **Odoo** porte le référentiel métier et les processus (missions, stock, maintenance, facturation).
- **Kafka/Spark/MongoDB** portent l’ingestion, la validation et le stockage des événements GPS en temps réel.
- **Le connecteur FastAPI** joue le rôle de couche d’intégration propre et sécurisée, évitant le couplage direct Odoo ↔ MongoDB.
- **La carte temps réel** et **l’assistant FleetIQ** exploitent cette intégration pour offrir une supervision opérationnelle utile, tout en respectant les contraintes du projet (pas de ML, pas de GPS brut en PostgreSQL, références cohérentes, traçabilité).

Cette conception est défendable en soutenance car elle justifie clairement les choix : séparation des responsabilités, scalabilité du flux, qualité des données, sécurité, et évolutivité vers des fonctionnalités plus avancées (streaming bidirectionnel, analytics, supervision temps réel).
