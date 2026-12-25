# Simulation GPS « temps réel » depuis la carte Odoo

Un bouton **« Démarrer la simulation live »** a été ajouté dans la barre d'outils de la carte temps réel (`FleetLiveMap`). Il permet de lancer / arrêter l'émission de **vraies positions GPS** sans ouvrir de terminal, directement depuis Odoo — idéal pour la démonstration de soutenance.

## 1. Comment l'utiliser (démo)

1. Démarrer la stack complète :
   ```bash
   docker compose up -d
   docker compose ps
   ```
2. Ouvrir **Odoo → FleetIQ → Tableau de bord → onglet « Carte temps réel »** (`http://localhost:8070`).
3. (Optionnel) Cliquer sur un véhicule dans la liste de droite, par exemple `VEH-001` : la simulation ne concernera que ce véhicule. **Aucune sélection = toute la flotte Odoo est simulée.**
4. Cliquer sur **« Démarrer la simulation live »**.
5. Après ~5 à 10 secondes (micro-batch Spark de 5 s + polling carte de 10 s), le marqueur bouge sur la carte, la vitesse et le niveau d'activité (« En mouvement » / « À l'arrêt ») se mettent à jour, et le tracé du trajet se dessine au clic.
6. Cliquer sur **« Arrêter la simulation »** pour stopper l'émission (les dernières positions restent dans MongoDB).

> Le bouton « Auto 10 s » peut rester activé ; il rafraîchit automatiquement la carte.

## 2. Ce qui se passe réellement (chaîne complète)

```mermaid
flowchart LR
    B[Bouton carte Odoo] --> OC[/fleet_iq/sim/start ou /stop/]
    OC --> API[Connecteur FastAPI\n/simulator/start]
    API -->|thread daemon| SIM[connector/simulator.py\nGPSSimulator]
    SIM -->|KafkaProducer| K[(Kafka\nvehicle-gps)]
    K --> SP[Spark Structured Streaming\nprocess_batch : 5 s]
    SP --> M[(MongoDB\ngps_events)]
    API -->|GET /fleet/live| OC
    OC -->|/fleet_iq/live| MAP[Carte Leaflet OWL\n polling 10 s]
    M --> API
```

- Le simulateur du connecteur lit les références **depuis Odoo en XML-RPC** (`fleet.vehicle.vehicle_ref`) : seuls les `VEH-xxx` existants dans l'ERP sont émis.
- Chaque tick calcule une vitesse réaliste (15–75 km/h, parfois 0 pour l'état « À l'arrêt ») et avance la position en conséquence (`event_id` UUID, timestamp UTC ISO, `source = "odoo_live_simulator"`).
- **Aucune écriture directe dans MongoDB** : les événements passent bien par Kafka puis Spark (validation + déduplication + upsert), comme le simulateur local `simulator/producer.py`.
- Chaque démarrage/arrêt est tracé dans `fleet.sync.log` (`event_id = "sim-..."`, payload JSON) : visible dans le **Centre de synchronisation**.

## 3. Fichiers modifiés / ajoutés

| Fichier | Rôle |
|---|---|
| `connector/simulator.py` | Nouveau : classe `GPSSimulator` (thread daemon, producteur Kafka) |
| `connector/main.py` | Routes `/simulator/status`, `/simulator/start`, `/simulator/stop` |
| `connector/requirements.txt` | Ajout `kafka-python==2.0.2` |
| `connector/Dockerfile` | Copie de `simulator.py` |
| `odoo/addons/fleet_equipment/controllers/controllers.py` | Routes `/fleet_iq/sim/*` + journalisation `fleet.sync.log` |
| `odoo/addons/fleet_equipment/static/src/js/fleet_live_map.js` | `loadSimStatus()`, `toggleSimulation()` |
| `odoo/addons/fleet_equipment/static/src/xml/fleet_components.xml` | Bouton + indicateur dans la barre d'outils |
| `odoo/addons/fleet_equipment/static/src/scss/fleet_components.scss` | Style du bouton actif |

## 4. Rebuilder le connecteur après l'ajout

Les dépendances du connecteur ont changé, il faut reconstruire son image une fois :

```bash
docker compose up -d --build connector
docker compose logs -f connector
```

## 5. Vérification / dépannage

| Symptôme | Vérification |
|---|---|
| Bouton « Connecteur Big Data indisponible » | `curl http://localhost:8000/health` et `docker compose logs connector` |
| Le marqueur ne bouge pas | `docker compose logs fleetiq-spark-stream` (batch `valides=... rejetes=...`) ; vérifier que `kafka-init` a créé `vehicle-gps` |
| Aucun véhicule simulé | Vérifier que les fiches Odoo ont bien un `vehicle_ref` (`VEH-001`…) |
| Le bouton reste sur « Simulation… » | `docker compose logs connector` : connexion Kafka (`kafka:9092`) ou timeout Odoo XML-RPC |
| Simulation déjà lancée au redémarrage | Le thread est `daemon` : il s'arrête avec le conteneur ; l'état repart sur `running: false` |

Commandes utiles :

```bash
curl -H "X-API-Key: $CONNECTOR_API_KEY" http://localhost:8000/simulator/status
docker compose exec mongo mongosh -u fleetiq -p "$MONGO_PASSWORD" --authenticationDatabase admin \
  --eval 'db.gps_events.find({source:"odoo_live_simulator"}).sort({timestamp:-1}).limit(3).pretty()'
```

## 6. Alternative : simulateur local (terminal)

Le simulateur historique `python simulator/producer.py` reste disponible depuis Windows (il publie sur `localhost:9092`). Le bouton de la carte utilise le simulateur embarqué dans le connecteur pour que la démo soit **100 % cliquable dans Odoo**.
