# Fonctions clés du module Odoo — Guide détaillé pour la soutenance

> **Public :** préparation de soutenance niveau ingénieur (FleetIQ)  
> **Complément :** `report.md` (architecture globale) et `docs/conception_materiel_consommables.md` (cahier de conception)  
> **Objectif :** expliquer **ce que fait chaque fonction importante**, **comment elle le fait**, **pourquoi ce choix** et **sur quelles parties concentrer votre présentation**.  
> **Code commenté :** toutes les fonctions ci-dessous sont désormais commentées en français dans les fichiers sources du module Odoo.

---

## 0. Carte des fichiers commentés

| Fichier | Ce qui y a été commenté |
|---|---|
| `odoo/addons/fleet_mission/models/models.py` | Module docstring, `vehicle_ref` (clé Big Data), `FleetMission`, `FleetIncident` |
| `odoo/addons/fleet_equipment/__manifest__.py` | Dépendances, `data`, ordre de chargement des assets frontend |
| `odoo/addons/fleet_equipment/models/models.py` | 6 sections commentées : matériel, consommables, journal synchro, extensions `_inherit`, dashboard, garde-fou facture |
| `odoo/addons/fleet_equipment/controllers/controllers.py` | Routes `/fleet_iq/*`, `_connector`, moteur de règles `_answer`, sync |
| `odoo/addons/fleet_equipment/static/src/js/fleet_live_map.js` | Carte Leaflet, polling 10 s, marqueurs incrémentaux, tracé de trajet |
| `odoo/addons/fleet_equipment/static/src/js/fleet_assistant.js` | Envoi RPC, état conversationnel, gestion d'erreur |
| `odoo/addons/fleet_equipment/static/src/js/fleet_sync_center.js` | Polling statut synchro, bouton de synchronisation |
| `odoo/addons/fleet_equipment/static/src/js/fleet_dashboard.js` | Chargement API agrégée, graphiques, sous-composants |
| `odoo/addons/fleet_equipment/static/src/js/fleet_detail_dialog.js` | Formatage et affichage tabulaire des KPI |

---

## 1. Sur quelles parties se concentrer (priorités de soutenance)

Le jury ne vous demandera pas de réciter tout le code. Il attend que vous **maîtrisiez 4 piliers**. Voici l'ordre de priorité recommandé :

| Priorité | Partie | Fichiers | Pourquoi c'est le cœur du projet | Ce que vous devez savoir dire |
|---|---|---|---|---|
| ⭐⭐⭐ **1** | **Le pont Odoo ↔ Big Data** | `controllers/controllers.py` (`_connector`, `fleet_live`), `connector/main.py`, `spark/stream_job.py`, `fleet.sync.log` | C'est la réponse directe au problème « comment lier l'ERP au Big Data » | `VEH-001` est la clé commune ; GPS brut → Kafka → Spark → MongoDB → FastAPI → Odoo ; **aucune position brute dans PostgreSQL** |
| ⭐⭐⭐ **2** | **Carte temps réel + Chatbot** | `fleet_live_map.js`, `fleet_assistant.js`, `controllers.py` (`_answer`) | Ce sont les deux fonctionnalités « visibles » à démontrer | Carte = polling 10 s + Leaflet + historique MongoDB ; Chatbot = règles déterministes, **pas de ML**, pas d'API externe |
| ⭐⭐⭐ **3** | **Règles métier Odoo** | `models.py` (`_compute_operational_state`, `_compute_stock_qty`, facturation) | Preuve que l'ERP n'est pas une simple base de données : il porte la logique | Priorité `immobilisé > en mission > disponible` ; stock = Σ entrées − Σ sorties ; facture numérotée avant impression |
| ⭐⭐ **4** | **API dashboard & synchronisation** | `get_dashboard_data`, `sync_status`, `sync_run`, `fleet_sync_center.js` | Montre la séparation des responsabilités et la traçabilité | Une seule méthode Python sert tout le dashboard ; `fleet.sync.log` journalise avec `event_id` unique |

**Ce qui est secondaire en soutenance (à connaître mais ne pas détailler)** : les détails de mise en page SCSS, la liste exhaustive des 25 champs KPI, la syntaxe des vues XML.

### Ordre de démonstration conseillé (5 minutes)
1. **Odoo → Missions / Véhicules** : montrer `vehicle_ref = VEH-001` et le statut opérationnel.
2. **Dashboard** : KPI + graphiques issus de `get_dashboard_data`.
3. **Carte temps réel** : positions live, clic sur `VEH-001`, tracé du trajet → expliquer la chaîne Kafka/Spark/MongoDB.
4. **Assistant** : poser « Où est VEH-001 ? » puis « Combien de missions en retard ? » → expliquer les deux sources (MongoDB + ORM).
5. **Centre de synchronisation** : journal `fleet.sync.log` + bouton « Synchroniser maintenant » → `fleet_references`.
6. **Facture PDF** : bouton « Facturer & imprimer » → numéro `FAC/AAAA/NNNN` garanti.

> **Astuce démo :** le bouton **« Démarrer la simulation live »** de la carte lance de vraies positions GPS dans Kafka (voir [`SIMULATION_LIVE.md`](SIMULATION_LIVE.md)) : aucun terminal n'est nécessaire pendant la soutenance.

---

## 2. Analyse détaillée des fonctions importantes

## A. Règles métier dans les modèles (`models.py`)

### A.1 `FleetVehicleExtended._compute_operational_state()`
**Fichier :** `odoo/addons/fleet_equipment/models/models.py`

```python
@api.depends("immobilized")
def _compute_operational_state(self):
```

**Rôle :** calculer le statut opérationnel d'un véhicule, stocké en base (`store=True`).

**Algorithme (règle de priorité déterministe) :**
1. Si `immobilized == True` → `"immobilized"` (panne/maintenance : prioritaire sur tout).
2. Sinon, `Mission.search_count([("vehicle_id", "=", rec.id), ("state", "in", ["ongoing", "late"])], limit=1)` :
   - ≥ 1 → `"on_mission"` ;
   - 0 → `"available"`.

**Points à expliquer au jury :**
- `limit=1` suffit : on teste l'**existence** d'une mission active, pas le nombre.
- Le champ est **stocké** pour filtrer rapidement dans les vues, le dashboard et le chatbot.
- `@api.depends("immobilized")` ne couvre que le drapeau véhicule : le recalcul lié aux missions est déclenché **explicitement** par `FleetMissionExtended.create/write/unlink` (voir A.2). C'est un choix volontaire à justifier : Odoo ne propage pas automatiquement un calcul à travers un `search_count` sur un autre modèle.

---

### A.2 `FleetMissionExtended.create / write / unlink` et `_vehicles_to_recompute()`
**Fichier :** `odoo/addons/fleet_equipment/models/models.py`

**Rôle :** maintenir cohérent `fleet.vehicle.operational_state` à chaque événement sur les missions.

| Méthode | Déclenchement | Traitement |
|---|---|---|
| `create(vals_list)` | création d'une mission | récupère les véhicules via `_vehicles_to_recompute()` = `mapped("vehicle_id")`, puis appelle `_compute_operational_state()` |
| `write(vals)` | modification | si `"state"` ou `"vehicle_id"` est modifié, recalcule **l'union** des véhicules avant et après : `(vehicles \| self._vehicles_to_recompute())` |
| `unlink()` | suppression | recalcule les véhicules encore existants (`vehicles.exists()`) |

**Point fort à mettre en avant :** l'union avant/après dans `write()` gère la **réaffectation** d'une mission d'un véhicule A vers un véhicule B : A redevient disponible, B passe en mission. Oublier l'ancien véhicule serait un bug classique.

---

### A.3 `FleetConsumable._compute_stock_qty()` et `FleetConsumableMove`
**Fichier :** `odoo/addons/fleet_equipment/models/models.py`

**Formule :** `stock_qty = Σ(quantité des "in") − Σ(quantité des "out")`, dépendance sur `move_ids.quantity` et `move_ids.move_type`.

**Méthodes associées :**
- `_compute_total_cost()` : `quantity * unit_cost` (stocké, sert aux KPI de coûts).
- `_onchange_consumable_id()` : pré-remplit `unit_cost` depuis le catalogue à la saisie.
- `_check_quantity()` : `ValidationError` si `quantity <= 0` (le sens est porté par `move_type`, pas par un signe négatif).
- `_compute_name()` : libellé `REF — AAAA-MM-JJ`.

**Points à expliquer :**
- Le stock est **dérivé**, jamais saisi manuellement : une seule source de vérité = les mouvements.
- Le stock peut être négatif : l'alerte est affichée (liste en rouge, KPI « Alertes stock ») mais **non bloquée**, afin de permettre la reprise d'historiques.
- Chaque mouvement peut être rattaché à un véhicule, un matériel, une mission **et/ou** une intervention : le coût est imputé sans double saisie.

---

### A.4 Facturation : `action_generate_invoice`, `action_print_invoice`, `IrActionsReport`
**Fichier :** `odoo/addons/fleet_equipment/models/models.py` + `data/sequence.xml` + `report/report_mission_invoice.xml`

**Calculs :**
```
amount_untaxed = distance_km * unit_price      (modifiable manuellement : readonly=False)
amount_tax     = amount_untaxed * tax_rate / 100   (19 % par défaut)
amount_total   = amount_untaxed + amount_tax
```

**`action_generate_invoice()` :** idempotente — si `invoice_ref` existe déjà, elle conserve le numéro ; sinon `ir.sequence.next_by_code("fleet.mission.invoice")` → `FAC/AAAA/NNNN`, date du jour, `invoice_state = "validated"`.

**`IrActionsReport` (surcharge de `ir.actions.report`) :**
- `_ensure_mission_invoice_number(report_ref, res_ids)` : résout le rapport, accepte chaîne ou recordset, appelle `action_generate_invoice()` ;
- `report_action()`, `_render_qweb_pdf()`, `_render_qweb_html()` : trois points d'entrée couverts.

**Pourquoi c'est un bon argument en soutenance :** un utilisateur peut imprimer via le menu standard « Imprimer → Facture de mission » sans passer par le bouton métier. La surcharge du moteur QWeb **garantit** qu'aucun PDF ne part sans numéro de facture (contrainte d'audit / facturation).

---

### A.5 `FleetDashboard.get_dashboard_data(months=6)` et `_compute_kpis()`
**Fichier :** `odoo/addons/fleet_equipment/models/models.py`

**Rôle :** fournir en **un seul appel RPC** (`orm.call("fleet.dashboard", "get_dashboard_data", [months])`) tout ce dont le composant OWL a besoin.

**Structure du dictionnaire retourné :**
| Clé | Contenu |
|---|---|
| `currency`, `period_months`, `vehicles` | devise, fenêtre temporelle, liste de filtres `VEH-xxx` |
| `kpis` | 7 cartes (véhicules, missions, CA, coûts, incidents, alertes stock, erreurs synchro) avec `value`, `format`, `icon`, `tone`, `hint` |
| `charts` | répartitions par état (`fleet`, `missions`, `incidents`, `equipment`, `sync`), séries mensuelles (`costs`, `revenue`), `top_vehicles` |
| `recent_missions` | 8 dernières missions avec `vehicle_ref` pour le filtre |

**Détails techniques à retenir :**
- `months` borné entre 1 et 12 (repli sur 6 si invalide).
- Génération des mois avec `relativedelta` ; agrégation des sorties de consommables et des factures validées par clé `"AAAA-MM"`.
- **100 % descriptif** : aucun modèle prédictif, uniquement comptages et sommes réelles.
- Les compteurs Big Data (GPS, latence) **ne sont pas dupliqués** ici : ils viennent du connecteur.

---

### A.6 Contraintes d'intégrité (à citer rapidement)
| Modèle | Contrainte | Rôle dans l'architecture |
|---|---|---|
| `fleet.vehicle` | `unique(vehicle_ref)` | clé de jointure Odoo ↔ Kafka ↔ MongoDB |
| `fleet.equipment` | `unique(ref)` | `EQ-xxx` stable |
| `fleet.consumable` | `unique(ref)` | `CONS-xxx` stable |
| `fleet.mission` | `unique(invoice_ref)` | unicité des factures |
| `fleet.sync.log` | `unique(event_id)` | anti-doublon des événements (cohérent avec MongoDB/Spark) |

---

## B. Contrôleurs HTTP (`controllers/controllers.py`)

### B.1 `_connector(path, method="GET", payload=None)` — **LA fonction la plus importante du pont**
**Rôle :** unique point de sortie HTTP vers le connecteur FastAPI.

**Étapes :**
1. Résolution de l'URL : `os.getenv("CONNECTOR_URL")` → paramètre système `fleet_iq.connector_url` → défaut `http://connector:8000`.
2. Résolution de la clé : `CONNECTOR_API_KEY` → paramètre `fleet_iq.connector_api_key`.
3. Ajout de l'en-tête `X-API-Key` (authentification exigée par le connecteur).
4. `urllib.request.urlopen(..., timeout=8)` puis `json.loads`.
5. En cas d'échec (connecteur arrêté, clé invalide, timeout) : `_logger.warning(...)` et retour `None`.

**À dire au jury :**
- Un seul endroit centralise la configuration et la sécurité : pas d'URL en dur ailleurs.
- Le timeout et le retour `None` permettent une **dégradation gracieuse** : la carte ou le chat affichent « Connecteur Big Data indisponible » au lieu de faire planter Odoo.
- Les secrets viennent de `.env` (docker-compose), jamais du code.

---

### B.2 `fleet_live()` et `fleet_history(ref, limit=120)`
| Route | Appel connecteur | Sécurité / validation | Consommateur |
|---|---|---|---|
| `/fleet_iq/live` | `GET /fleet/live` | `auth="user"` | `FleetLiveMap.load()` (toutes les 10 s) |
| `/fleet_iq/history` | `GET /vehicles/{ref}/history?limit=...` | `VEHICLE_RE.fullmatch(ref)` + `limit` borné `[1, 500]` | `FleetLiveMap.selectVehicle()` |

**Point clé :** `fullmatch` sur `VEH-\d{3}` empêche toute injection dans l'URL du connecteur (bonne pratique de validation d'entrée à citer).

---

### B.3 `fleet_chat(message)` et `_answer(text)` — le moteur du chatbot
**Rôle :** répondre à une question en langage naturel par **détection d'intention** (mots-clés) puis requête sur la bonne source.

**Ordre des règles (du plus spécifique au plus général) :**

| Intention | Mots-clés | Source de données |
|---|---|---|
| Salutations | bonjour, salut, hello | aucune |
| Aide | aide, help, capacités | `_help_answer()` |
| **Position GPS** | `VEH-xxx` + où / position / localiser / carte | **connecteur → MongoDB** |
| Retards | retard | ORM `fleet.mission` (`state = late`) |
| Missions | mission, trajet | ORM `fleet.mission` (comptes par état) |
| Incidents | incident, panne, accident | ORM `fleet.incident` (comptes par type) |
| Stock | stock, consommable, alerte | ORM `fleet.consumable` (`stock_qty < min_stock`) |
| **Synchronisation** | sync, kafka, mongo, big data | **hybride : `fleet.sync.log` + `/sync/status` (MongoDB)** |
| Facturation | chiffre, facture, CA | ORM `fleet.mission` (`invoice_state = validated`) |
| Coûts | coût, dépense, consommation | ORM `fleet.consumable.move` (mois courant) |
| Flotte | véhicule, flotte | ORM `fleet.vehicle.operational_state` |
| Fallback | sinon | message d'aide |

**Points à défendre :**
- **Pas de LLM, pas de ML** : conforms au cahier des charges ; réponses déterministes et vérifiables.
- **Aucun appel externe** : toutes les données restent dans la stack locale.
- La règle « synchronisation » illustre parfaitement la **jonction des deux mondes** dans une seule phrase : compteurs PostgreSQL + volume GPS MongoDB.
- Limite assumée : compréhension limitée aux formulations prévues (perspective : NLU/LLM local sans changer l'API `/fleet_iq/chat`).

---

### B.4 `sync_status()` et `sync_run()`
| Route | Rôle | Sortie |
|---|---|---|
| `/fleet_iq/sync/status` | agrège `fleet.sync.log` + appelle `GET /sync/status` | `counts`, `total`, `recent` (8 lignes), `connector`, `connector_ok` |
| `/fleet_iq/sync/run` | appelle `POST /sync/run`, crée une ligne de journal | `ok`, `result`, `log_id` |

**`sync_run()` détaillé :**
1. `POST /sync/run` → le connecteur lit Odoo en XML-RPC et fait un `bulk_write` upsert dans MongoDB `fleet_references`.
2. Création d'une ligne `fleet.sync.log` avec `event_id = "manual-<uuid12>"`, `record_ref = "MANUAL-SYNC"`, `payload` JSON.
3. Statut `"sent"` si succès, `"error"` + message sinon.

**À préciser au jury :** cette synchronisation pousse des **références**, pas des positions GPS ; le flux GPS suit son propre chemin Kafka → Spark → MongoDB.

---

## C. Composants frontend OWL (`static/src/js/`)

### C.1 `FleetLiveMap` (`fleet_live_map.js`)
| Méthode | Rôle |
|---|---|
| `initMap()` | crée la carte Leaflet (centre Tunis, tuiles OSM, `preferCanvas`) |
| `startTimer()` / `stopTimer()` | polling `REFRESH_MS = 10000` si `autoRefresh` et pas déjà en chargement |
| `load()` | RPC `/fleet_iq/live`, met à jour `state.vehicles`, `lastUpdated`, puis `draw()` |
| `draw()` | **mise à jour incrémentale** des `circleMarker` : `setLatLng`, `setStyle`, `setRadius`, suppression des marqueurs disparus ; `fitBounds` au premier chargement |
| `selectVehicle(ref)` | RPC `/fleet_iq/history` (120 points) puis `drawTrail()` |
| `drawTrail(points)` | inverse l'ordre (plus récent → plus ancien), polyligne rouge + contour, marqueur « A » départ, marqueur « en direct », `fitBounds` |
| `popupHtml(vehicle)` | popup avec échappement HTML (`escapeHtml`) : référence, plaque, chauffeur, vitesse, niveau, âge |

**Points techniques à valoriser :**
- Mise à jour **incrémentale** (pas de recreating complet des marqueurs toutes les 10 s) = fluidité.
- `escapeHtml()` protège contre l'injection XSS dans les popups.
- `onWillUnmount` / `cleanup()` nettoie timer, tracé et carte (pas de fuite mémoire).

---

### C.2 `FleetAssistant` (`fleet_assistant.js`)
- `send(text)` : ajoute le message utilisateur, bloque les envois simultanés (`state.loading`), appelle `this.rpc("/fleet_iq/chat", { message })`, ajoute la réponse ou un message d'erreur, puis scroll automatique.
- `onKeydown()` : `Entrée` envoie, `Maj+Entrée` permet une nouvelle ligne.
- `clearConversation()` : réinitialise l'historique.
- **Aucune logique métier côté navigateur** : tout est décidé côté serveur.

---

### C.3 `FleetSyncCenter` (`fleet_sync_center.js`)
- `load()` : polling 20 s sur `/fleet_iq/sync/status` (compteurs + santé connecteur + journal récent).
- `runSync()` : bouton « Synchroniser maintenant » → `/fleet_iq/sync/run`, notification de succès avec `references_upserted`, puis rechargement.

---

### C.4 `FleetDashboard` (`fleet_dashboard.js`)
- `loadData()` : `orm.call("fleet.dashboard", "get_dashboard_data", [months])`.
- `useEffect` : (re)dessine les graphiques quand les données ou l'onglet actif changent ; `destroyCharts()` libère les instances Chart.js.
- `renderCharts()`, `doughnut()`, `lineChart()`, `barChart()` : visualisations des séries.
- Orchestre `FleetLiveMap`, `FleetAssistant`, `FleetSyncCenter`, `FleetDetailDialog`.

---

## D. Les deux fonctions Big Data à connaître (hors module Odoo)

Même si elles ne sont pas dans le module Odoo, le jury vous demandera comment la carte reçoit ses données :

| Fichier | Fonction | Explication courte |
|---|---|---|
| `spark/stream_job.py` | `process_batch(batch_df, batch_id)` | lit un micro-batch Kafka (trigger 5 s), valide chaque champ, sépare `valid` / `invalid`, déduplique sur `event_id`, écrit via `foreachPartition` |
| `spark/stream_job.py` | `write_valid` / `write_invalid` | `UpdateOne(..., upsert=True)` dans `gps_events` (GeoJSON `[lon, lat]`) ; `_id` déterministe (SHA-256) pour `rejected_events` → idempotence |
| `connector/main.py` | `fleet_live()` | croise Odoo XML-RPC (`vehicle_ref`) + dernière position MongoDB, calcule `level` (`moving/idle/stopped/stale/unknown`) |
| `connector/main.py` | `sync_run()` | upsert `fleet_references` depuis Odoo ; `check_key()` protège toutes les routes par `X-API-Key` |

---

## 3. Questions probables du jury et réponses courtes

| Question | Réponse à retenir |
|---|---|
| *Pourquoi ne pas stocker le GPS dans Odoo/PostgreSQL ?* | Volume et fréquence élevés : PostgreSQL est optimisé pour les transactions métier, MongoDB pour les documents/événements ; on évite de gonfler l'ERP et on garde une séparation claire des responsabilités. |
| *Comment les deux bases restent-elles cohérentes ?* | Par la clé unique `vehicle_ref` (`VEH-001`) et le journal `fleet.sync.log` avec `event_id` unique. Le connecteur lit Odoo en XML-RPC et MongoDB en natif. |
| *Est-ce de l'IA / du Machine Learning ?* | Non, volontairement : le chatbot est un moteur de règles (mots-clés + requêtes), les alertes sont des comparaisons de seuils/dates, les KPI sont des agrégats. |
| *Que se passe-t-il si le connecteur tombe ?* | `_connector` capture l'erreur après timeout 8 s et retourne `None` ; les routes Odoo renvoient `ok: False` + message convivial, le dashboard/ERP reste utilisable. |
| *Comment évitez-vous les doublons d'événements ?* | `event_id` unique dans Spark (déduplication + upsert MongoDB), index unique `event_id` dans `gps_events`, contrainte `unique(event_id)` dans `fleet.sync.log`. |
| *Pourquoi un `X-API-Key` ?* | Toutes les routes du connecteur sauf `/health` exigent la clé issue de `.env` : l'API Big Data n'est pas exposée anonymement. |
| *Comment garantissez-vous qu'une facture a un numéro ?* | `action_generate_invoice()` est appelée par le bouton UI **et** par la surcharge `IrActionsReport` sur `report_action`/`_render_qweb_pdf`/`_render_qweb_html`. |
| *La carte est-elle vraiment temps réel ?* | Flux quasi temps réel : Kafka/Spark traite par micro-batches de 5 s, le frontend interroge toutes les 10 s. Une évolution WebSocket/SSE supprimerait le polling. |

---

## 4. Résumé en une phrase (à retenir)

> **Odoo porte la vérité métier (`VEH/EQ/CONS`, missions, stock, factures), Kafka + Spark + MongoDB portent le flux GPS temps réel, le connecteur FastAPI fait la jonction sécurisée, et la carte + l'assistant rendent cette intégration visible dans l'ERP — sans ML et sans jamais stocker de GPS brut dans PostgreSQL.**
