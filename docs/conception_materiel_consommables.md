# Conception — Extension Odoo « Matériel & Consommables » (FleetIQ)

**Version :** 1.0 — **Date :** 2026-12-04
**Module Odoo :** `odoo/addons/fleet_equipment/` (Odoo 17)
**Dépendances :** `fleet`, `maintenance`, `fleet_mission`
**Contexte :** voir [`../context.md`](../context.md) et le cahier des charges FleetIQ.

---

## 1. Objectif de l'extension

L'ERP couvre déjà les véhicules, la référence Big Data `vehicle_ref`, les missions et les incidents (`fleet_mission`). Cette extension ajoute les **fonctions manquantes demandées** sans remplacer les modules standard :

1. **Matériel / équipements** : traceurs GPS, pneus, outils, accessoires — avec référence unique, catégorie, état, affectation au véhicule, historique des affectations, coût d'achat et date de contrôle.
2. **Matières / consommables** : carburant, huile, pneus, pièces — catalogue avec stock calculé et mouvements (entrées/sorties) rattachés à un véhicule, un matériel, une mission ou une intervention de maintenance.
3. **Améliorations ERP** : statut opérationnel calculé du véhicule (disponible / en mission / immobilisé), coût consommable par véhicule et par intervention, tableau de bord descriptif.
4. **Traçabilité Big Data** : journal de synchronisation `fleet.sync.log` avec identifiant d'événement unique, statut, erreurs et nombre de tentatives.

**Contraintes respectées :** pas de Machine Learning, pas de données GPS brutes dans PostgreSQL, références cohérentes `VEH-001` / `EQ-001` / `CONS-001`, secrets uniquement dans `.env`.

---

## 2. Modèle conceptuel (relations)

```mermaid
erDiagram
    fleet_vehicle ||--o{ fleet_equipment : "équipements affectés"
    fleet_vehicle ||--o{ fleet_mission : "missions"
    fleet_vehicle ||--o{ fleet_consumable_move : "consommations"
    fleet_equipment ||--o{ fleet_equipment_assignment : "historique"
    fleet_equipment ||--o{ fleet_consumable_move : "consommations"
    fleet_consumable ||--o{ fleet_consumable_move : "mouvements"
    fleet_mission ||--o{ fleet_consumable_move : "consommations"
    maintenance_request ||--o{ fleet_consumable_move : "pièces utilisées"
    fleet_sync_log }o--|| fleet_vehicle : "optionnel"
    fleet_sync_log }o--|| fleet_equipment : "optionnel"
    fleet_sync_log }o--|| fleet_consumable : "optionnel"
```

```
fleet.vehicle (standard + extension)
 ├── equipment_ids        -> fleet.equipment            (1:N)
 ├── consumable_move_ids  -> fleet.consumable.move      (1:N)
 ├── mission_ids          -> fleet.mission              (1:N, déjà présent)
 └── sync_log_ids         -> fleet.sync.log             (1:N)

fleet.consumable ──< fleet.consumable.move ──> {vehicle, equipment, mission, maintenance.request}
fleet.dashboard (TransientModel) : indicateurs calculés à la lecture
```

---

## 3. Dictionnaire des champs

Légende : **O** = obligatoire, **D** = défaut, **M2O** = Many2one, **O2M** = One2many, **Sync** = champ échangé avec la chaîne Big Data.

### 3.1 `fleet.equipment.category` — Catégories de matériel

| Champ technique | Libellé | Type | O | D | Description | Sync |
|---|---|---|---|---|---|---|
| `name` | Nom | Char | ✔ | — | Ex. « Traceurs GPS », « Pneus » | — |
| `code` | Code | Char | ✔ | — | `CAT-GPS`, `CAT-TIRE` — unique | — |
| `description` | Description | Text | — | — | Précisions sur la catégorie | — |

### 3.2 `fleet.equipment` — Matériel / équipements

| Champ technique | Libellé | Type | O | D | Description | Sync |
|---|---|---|---|---|---|---|
| `ref` | Référence matériel | Char | ✔ | — | `EQ-001` — unique, clé d'identification Big Data | ✔ |
| `name` | Désignation | Char | ✔ | — | Ex. « Traceur GPS-01 » | ✔ |
| `category_id` | Catégorie | M2O `fleet.equipment.category` | — | — | Regroupement fonctionnel | ✔ |
| `serial_number` | Numéro de série | Char | — | — | Numéro constructeur | ✔ |
| `vehicle_id` | Véhicule affecté | M2O `fleet.vehicle` | — | — | Affectation courante (référence `VEH-...`) | ✔ |
| `state` | État | Selection `stock`, `installed`, `maintenance`, `scrapped` | ✔ | `stock` | Barre d'état : En stock / Installé / En maintenance / Réformé | ✔ |
| `install_date` | Date d'installation | Date | — | — | Date de pose sur le véhicule | ✔ |
| `install_odometer` | Kilométrage à l'installation | Float (km) | — | 0 | Repère pour la maintenance | ✔ |
| `purchase_date` | Date d'achat | Date | — | — | — | — |
| `purchase_cost` | Coût d'achat | Float (16,2) | — | 0 | Alimente les coûts d'immobilisation | ✔ |
| `supplier_id` | Fournisseur | M2O `res.partner` | — | — | — | — |
| `next_inspection_date` | Prochaine inspection | Date | — | — | Rappel par règle simple (date), **pas** de prédiction | ✔ |
| `notes` | Notes | Text | — | — | — | — |
| `assignment_ids` | Historique des affectations | O2M `fleet.equipment.assignment` | — | — | — | — |
| `consumable_move_ids` | Consommations liées | O2M `fleet.consumable.move` | — | — | — | — |
| `sync_log_ids` | Journal de synchronisation | O2M `fleet.sync.log` | — | — | — | — |

**Contrainte SQL :** `unique(ref)` — message : « La référence matériel doit être unique. »

### 3.3 `fleet.equipment.assignment` — Historique des affectations

| Champ technique | Libellé | Type | O | D | Description |
|---|---|---|---|---|---|
| `equipment_id` | Matériel | M2O `fleet.equipment` | ✔ | — | — |
| `vehicle_id` | Véhicule | M2O `fleet.vehicle` | ✔ | — | — |
| `start_date` | Date de début | Datetime | ✔ | `now()` | — |
| `end_date` | Date de fin | Datetime | — | — | Vide = affectation en cours |
| `odometer_start` | Kilométrage départ | Float (km) | — | 0 | — |
| `odometer_end` | Kilométrage fin | Float (km) | — | 0 | — |
| `reason` | Motif | Char | — | — | Ex. « Installation initiale », « Mutation » |
| `active` | En cours | Boolean (calculé) | — | `True` | `True` si `end_date` est vide |

### 3.4 `fleet.consumable` — Matières / consommables (catalogue)

| Champ technique | Libellé | Type | O | D | Description | Sync |
|---|---|---|---|---|---|---|
| `ref` | Référence | Char | ✔ | — | `CONS-001` — unique | ✔ |
| `name` | Désignation | Char | ✔ | — | Ex. « Huile moteur 5W30 » | ✔ |
| `category` | Catégorie | Selection `fuel`, `oil`, `tire`, `part`, `tool`, `other` | ✔ | `other` | Carburant / Huile / Pneu / Pièce / Outil / Autre | ✔ |
| `uom` | Unité | Selection `l`, `piece`, `kg`, `hour` | ✔ | `piece` | Litre / Pièce / Kg / Heure | ✔ |
| `unit_cost` | Coût unitaire | Float (16,2) | — | 0 | Prix de référence, repris dans les mouvements | ✔ |
| `min_stock` | Stock minimum | Float | — | 0 | Seuil d'alerte (règle simple) | — |
| `stock_qty` | Stock disponible | Float (calculé, stocké) | — | 0 | `Σ entrées − Σ sorties` | ✔ |
| `supplier_id` | Fournisseur | M2O `res.partner` | — | — | — | — |
| `active` | Actif | Boolean | ✔ | `True` | Permet de masquer un article obsolète | — |
| `move_ids` | Mouvements | O2M `fleet.consumable.move` | — | — | — | — |

**Contrainte SQL :** `unique(ref)`.

### 3.5 `fleet.consumable.move` — Mouvements de stock / consommation

| Champ technique | Libellé | Type | O | D | Description | Sync |
|---|---|---|---|---|---|---|
| `name` | Libellé | Char (calculé, stocké) | — | — | `CONS-001 — 2026-10-16` | ✔ |
| `consumable_id` | Consommable | M2O `fleet.consumable` | ✔ | — | — | ✔ |
| `move_type` | Type de mouvement | Selection `in`, `out` | ✔ | `out` | Entrée (réapprovisionnement) / Sortie (consommation) | ✔ |
| `quantity` | Quantité | Float | ✔ | 1 | Doit être > 0 | ✔ |
| `unit_cost` | Coût unitaire | Float (16,2) | — | 0 | Rempli automatiquement depuis le catalogue, modifiable | ✔ |
| `total_cost` | Coût total | Float (calculé, stocké) | — | 0 | `quantité × coût unitaire` | ✔ |
| `date` | Date | Datetime | ✔ | `now()` | Horodatage de l'opération | ✔ |
| `vehicle_id` | Véhicule | M2O `fleet.vehicle` | — | — | Ex. `VEH-001` | ✔ |
| `equipment_id` | Matériel | M2O `fleet.equipment` | — | — | Ex. `EQ-001` | ✔ |
| `maintenance_id` | Intervention | M2O `maintenance.request` | — | — | Pièces utilisées lors d'une maintenance | ✔ |
| `mission_id` | Mission | M2O `fleet.mission` | — | — | Consommation pendant une mission | ✔ |
| `partner_id` | Fournisseur | M2O `res.partner` | — | — | Pour une entrée de stock | — |
| `reference` | Pièce justificative | Char | — | — | Bon de livraison, facture, plein | — |
| `notes` | Notes | Text | — | — | — | — |
| `sync_log_ids` | Journal de synchronisation | O2M `fleet.sync.log` | — | — | — | — |

### 3.6 `fleet.sync.log` — Journal Odoo ↔ Big Data

| Champ technique | Libellé | Type | O | D | Description |
|---|---|---|---|---|---|
| `direction` | Sens | Selection `out`, `in` | ✔ | `out` | Odoo → Big Data / Big Data → Odoo |
| `resource_type` | Ressource | Selection `vehicle`, `equipment`, `consumable`, `statistics` | ✔ | `vehicle` | Type de donnée échangée |
| `record_ref` | Référence enregistrement | Char | ✔ | — | `VEH-001`, `EQ-001`, `CONS-001`, … |
| `event_id` | Identifiant événement | Char | — | — | `evt-10001`, unique → anti-doublons |
| `status` | Statut | Selection `pending`, `sent`, `error`, `ack` | ✔ | `pending` | En attente / Envoyé / Erreur / Confirmé |
| `sent_at` | Date d'envoi | Datetime | — | — | — |
| `error_message` | Message d'erreur | Text | — | — | Journalisation des erreurs |
| `retry_count` | Nombre de tentatives | Integer | ✔ | 0 | Reprise après erreur |
| `payload` | Données transmises | Text (JSON) | — | — | Charge utile documentée |
| `vehicle_id` / `equipment_id` / `consumable_id` / `move_id` | Lien métier | M2O | — | — | Permet d'ouvrir le journal depuis la fiche |

**Contrainte SQL :** `unique(event_id)` (les valeurs vides sont autorisées par PostgreSQL).

### 3.7 Extension `fleet.vehicle` (héritage `_inherit`)

| Champ technique | Libellé | Type | Calcul / règle |
|---|---|---|---|
| `operational_state` | Statut opérationnel | Selection calculée, stockée | `immobilized` → `immobilized` ; sinon mission `ongoing`/`late` → `on_mission` ; sinon `available` |
| `immobilized` | Immobilisé | Boolean, défaut `False` | Panne / maintenance en cours |
| `equipment_ids` | Matériels installés | O2M `fleet.equipment` | — |
| `consumable_move_ids` | Consommations | O2M `fleet.consumable.move` | — |
| `sync_log_ids` | Journal de synchronisation | O2M `fleet.sync.log` | — |
| `equipment_count` | Nombre de matériels | Integer calculé | `len(equipment_ids)` |
| `consumable_cost_total` | Coût consommables | Float calculé | `Σ total_cost` des sorties du véhicule |

> Le champ standard `vehicle_ref` (`fleet_mission`) reste la cléprimère Big Data. Les données GPS brutes restent dans MongoDB.

### 3.8 Extension `maintenance.request` (héritage `_inherit`)

| Champ technique | Libellé | Type | Règle |
|---|---|---|---|
| `fleet_equipment_id` | Matériel Fleet concerné | M2O `fleet.equipment` | Ne pas confondre avec le champ standard `equipment_id` de `maintenance` |
| `consumable_move_ids` | Consommables utilisés | O2M `fleet.consumable.move` | — |
| `consumable_cost_total` | Coût consommables | Float calculé | `Σ total_cost` des mouvements liés |

### 3.9 Extension `fleet.mission` (héritage `_inherit`)

| Champ technique | Libellé | Type | Règle |
|---|---|---|---|
| `consumable_move_ids` | Consommations de la mission | O2M `fleet.consumable.move` | Alimente le coût par mission |
| `client_id` | Client | M2O `res.partner` | Destinataire de la facture |
| `company_id` | Société | M2O `res.company` | Défaut = société courante |
| `currency_id` | Devise | M2O `res.currency` | Défaut = devise de la société |
| `invoice_ref` | N° facture | Char | Séquence `FAC/AAAA/NNNN`, unique |
| `invoice_date` | Date facture | Date | Défaut = date du jour |
| `invoice_state` | État facture | Selection `draft/validated` | Valide le document imprimé |
| `distance_km` | Distance | Float | Base du calcul HT |
| `unit_price` | Prix au km | Monetary | `amount_untaxed = distance_km × unit_price` |
| `amount_untaxed` | Montant HT | Monetary | Calculé, modifiable manuellement |
| `tax_rate` | TVA (%) | Float | Défaut 19 %, paramétrable |
| `amount_tax` | TVA | Monetary | `amount_untaxed × tax_rate / 100` |
| `amount_total` | Total TTC | Monetary | `amount_untaxed + amount_tax` |

#### 3.9.1 Facturation et impression

- La séquence `fleet.mission.invoice` produit `FAC/AAAA/NNNN` et reste alignée
  sur la plus grande référence existante pour éviter tout doublon.
- Le bouton **Facturer & imprimer** attribue la référence si nécessaire, passe
  `invoice_state` à `validated` puis lance le rapport QWeb
  `fleet_equipment.report_mission_invoice`.
- Toute impression du rapport passe par `_render_qweb_pdf`/`_render_qweb_html`
  sur `ir.actions.report` : si la mission n'a pas encore de numéro, la référence
  est générée et la facture validée avant le rendu. Une facture ne peut donc
  plus être imprimée sans identifiant, même depuis **Imprimer → Facture de
  mission**.
- Le PDF A4 a été redessiné : en-tête société, titre **FACTURE** avec badge
  d'état, bandeau de métadonnées (n° facture, date, mission, montant TTC), bloc
  **Facturé à**, détails de mission (trajet, véhicule, conducteur, période),
  tableau de ligne, conditions de paiement, totaux HT/TVA/TTC et pied de page
  légal. Le numéro `FAC/AAAA/NNNN` est visible en permanence.
- Le rapport est aussi disponible dans **Imprimer → Facture de mission** et
  depuis le menu **FleetIQ → Factures**.
- La société de démonstration est renommée **FleetIQ** (Tunis) et passe en TND
  si la base utilise encore `My Company`/USD, afin que l'en-tête et les montants
  de la facture soient cohérents.
- Aucune donnée GPS brute n'entre dans la facture : seules les données métier
  Odoo sont imprimées.

### 3.10 `fleet.dashboard` (Model, fiche unique) — indicateurs

Une fiche unique `fleet_dashboard_main` est créée par les données du module ; le bouton **Rafraîchir les indicateurs** force le recalcul.

| Champ technique | Libellé | Source |
|---|---|---|
| `name` | Nom de la fiche | `Tableau de bord FleetIQ` |
| `vehicle_total` | Véhicules | `fleet.vehicle` |
| `vehicle_available` | Disponibles | `operational_state = available` |
| `vehicle_on_mission` | En mission | `operational_state = on_mission` |
| `vehicle_immobilized` | Immobilisés | `operational_state = immobilized` |
| `mission_total` | Missions (total) | `fleet.mission` |
| `mission_active` | Missions en cours | `state in (ongoing, late)` |
| `mission_done` | Missions terminées | `state = done` |
| `mission_late` | Missions en retard | `state = late` |
| `mission_revenue_total` | CA missions facturé | `Σ amount_total` des missions `validated` |
| `invoice_draft_count` | Missions à facturer | `invoice_state = draft` |
| `invoice_validated_count` | Factures validées | `invoice_state = validated` |
| `incident_total` | Incidents | `fleet.incident` |
| `equipment_total` | Matériels | `fleet.equipment` |
| `equipment_installed` | Matériels installés | `state = installed` |
| `equipment_in_stock` | Matériels en stock | `state = stock` |
| `equipment_purchase_total` | Valeur d'achat matériel | `Σ purchase_cost` |
| `consumable_low_stock_count` | Articles sous le seuil | `stock_qty < min_stock` |
| `consumable_stock_value` | Valeur du stock | `Σ stock_qty × unit_cost` |
| `consumable_month_cost` | Coût consommables (30 j) | `Σ total_cost` des sorties |
| `consumable_cost_total` | Coût consommables (total) | `Σ total_cost` de toutes les sorties |
| `sync_pending_count` | Échanges en attente | `status = pending` |
| `sync_sent_count` | Échanges envoyés | `status = sent` |
| `sync_ack_count` | Échanges confirmés | `status = ack` |
| `sync_error_count` | Échanges en erreur | `status = error` |

> Les compteurs **Big Data** (événements reçus/traités/rejetés, débit, latence, volume) restent servis par le connecteur MongoDB : ils ne sont pas dupliqués dans PostgreSQL.

---

## 4. Règles de gestion et calculs

1. **Unicité des références** : `VEH-001`, `EQ-001`, `CONS-001` sont uniques et servent de clés de jointure Odoo ↔ Kafka ↔ MongoDB.
2. **Stock** : `stock_qty = Σ(entrées) − Σ(sorties)`, recalculé et stocké. Une sortie peut rendre le stock négatif : l'information est visible (couleur d'alerte) mais pas bloquée afin de permettre la reprise d'historiques.
3. **Statut opérationnel du véhicule** : priorité `immobilisé` > `en mission` > `disponible`. Il est recalculé automatiquement quand une mission change d'état ou quand le drapeau `immobilized` change.
4. **Coûts** : `total_cost = quantity × unit_cost` ; les totaux par véhicule, mission et intervention dérivent des mouvements, sans double saisie.
5. **Rappels** : `next_inspection_date` et `min_stock` déclenchent des alertes par comparaison simple — aucune prédiction, conformément au cahier des charges.
6. **Synchronisation** : chaque échange peut être tracé dans `fleet.sync.log` ; `event_id` unique évite les doublons ; `retry_count` et `error_message` permettent la reprise après erreur.
7. **Facturation** : `amount_untaxed = distance_km × unit_price` (modifiable), `amount_tax = amount_untaxed × tax_rate / 100`, `amount_total = amount_untaxed + amount_tax`. La référence `invoice_ref` est unique et générée par séquence ; le bouton d'impression valide la facture.
8. **Sécurité** : aucune donnée GPS brute, aucun secret, aucun mot de passe dans le code ou dans ces champs.

---

## 5. Vues, actions et menus

| Vue | Modèle | Description |
|---|---|---|
| `view_equipment_tree` / `view_equipment_form` | `fleet.equipment` | Liste + barre d'état, onglets Affectations / Consommations / Synchronisation / Notes |
| `view_equipment_category_tree` / `_form` | `fleet.equipment.category` | Catégories |
| `view_assignment_tree` / `_form` | `fleet.equipment.assignment` | Historique des affectations |
| `view_consumable_tree` / `_form` | `fleet.consumable` | Catalogue, stock en rouge sous le seuil |
| `view_consumable_move_tree` / `_form` | `fleet.consumable.move` | Entrées/sorties avec coût calculé |
| `view_sync_log_tree` / `_form` | `fleet.sync.log` | Journal des échanges |
| `view_dashboard_form` | `fleet.dashboard` | Indicateurs de flotte, d'atelier et de facturation |
| Héritage `fleet.fleet_vehicle_view_form` | `fleet.vehicle` | Statut opérationnel + onglet Matériel & consommables |
| Héritage `fleet_mission.view_mission_form` | `fleet.mission` | Onglet Facturation + bouton **Facturer & imprimer** |
| Héritage `fleet_mission.view_mission_tree` | `fleet.mission` | Client, total TTC, état facture |
| `view_mission_invoice_tree` | `fleet.mission` | Liste dédiée des factures |
| `report_mission_invoice` | `fleet.mission` | PDF A4 « Facture de mission » |

Menu racine **« Matériel & Consommables »** (séquence 50) : Équipements, Catégories, Affectations, Consommables, Mouvements, Synchronisation, Tableau de bord.

Le menu racine **« FleetIQ »** (séquence 1) regroupe : Tableau de bord, Véhicules, Missions, Factures, Incidents, Matériels, Consommables, Mouvements, Synchronisation Big Data.

---

## 6. Matrice des droits (rôles du cahier des charges)

| Rôle (groupe Odoo) | Équipements / Affectations | Consommables / Mouvements | Journal synchro | Tableau de bord |
|---|---|---|---|---|
| Administrateur (`base.group_system`) | Lecture + écriture + création + suppression | idem | idem | Lecture |
| Gestionnaire de flotte (`fleet.fleet_group_manager`) | Tout | Tout | Tout | Lecture |
| Responsable maintenance (`maintenance.group_equipment_manager`) | Lecture + écriture | Lecture + écriture | Lecture | Lecture |
| Analyste (`base.group_user`) | Lecture seule | Lecture seule | Lecture seule | Lecture |

> Le module utilise les groupes Odoo existants afin de rester compatible avec l'organisation actuelle du projet. Les droits fins sont définis dans `security/ir.model.access.csv`.

---

## 7. Intégration Big Data — points d'extension

Les topics actuels sont `vehicle-gps`, `vehicle-trips`, `fuel-events`, `mission-events`, `maintenance-events`, `invalid-events`. Pour activer la synchronisation des nouveaux objets, le projet pourra ajouter :

| Topic proposé | Événement | Collection MongoDB proposée |
|---|---|---|
| `equipment-events` | Installation, changement d'état, inspection | `equipment_events` |
| `consumable-events` | Entrée/sortie de stock, consommation | `consumable_events` |

Exemple d'événement (format cohérent avec le cahier des charges) :

```json
{
  "event_id": "evt-20001",
  "vehicle_id": "VEH-001",
  "equipment_id": "EQ-001",
  "event_type": "equipment_installed",
  "timestamp": "2026-10-16T08:30:00Z",
  "data": {"odometer_km": 42500, "install_date": "2026-10-16"},
  "source": "odoo"
}
```

```json
{
  "event_id": "evt-20002",
  "vehicle_id": "VEH-001",
  "event_type": "consumable_out",
  "timestamp": "2026-10-16T09:05:00Z",
  "data": {"consumable_id": "CONS-001", "quantity": 32.5,
           "unit": "l", "unit_cost": 1.75, "total_cost": 56.88,
           "mission_id": "MIS-014"},
  "source": "odoo"
}
```

**Décision :** ces topics/collections ne sont pas créés dans cette étape ; le module Odoo fournit les références, les champs et le journal (`fleet.sync.log`) nécessaires. Le connecteur et `kafka-init` pourront être étendus dans une étape suivante.

---

## 8. Tests d'acceptation

| # | Test | Résultat attendu |
|---|---|---|
| 1 | Créer deux équipements avec la même référence `EQ-001` | Le second est refusé (contrainte unique) |
| 2 | Affecter `EQ-001` à `VEH-001`, puis consulter la fiche véhicule | L'équipement apparaît dans l'onglet Matériel |
| 3 | Créer une mission `ongoing` pour `VEH-001` | `operational_state` passe à `on_mission` |
| 4 | Cocher `immobilized` sur `VEH-001` | `operational_state` passe à `immobilized` (priorité) |
| 5 | Entrée de 20 L puis sortie de 32,5 L pour `CONS-001` | `stock_qty = -12,5` et alerte visuelle |
| 6 | Sortie avec `unit_cost = 1,75` et `quantity = 32,5` | `total_cost = 56,88` |
| 7 | Lier un mouvement à une maintenance | `consumable_cost_total` de l'intervention est mis à jour |
| 8 | Deux lignes `fleet.sync.log` avec le même `event_id` | La seconde est refusée |
| 9 | Ouvrir le tableau de bord | Les compteurs reflètent les données de test |
| 10 | Installer le module sur une base existante | Aucune erreur, `fleet_mission` reste fonctionnel |

---

## 9. Installation

```bash
docker compose run --rm odoo odoo -d fleetiq -i fleet_equipment --stop-after-init
docker compose restart odoo
```

Vérification :

```bash
docker compose exec postgres psql -U odoo -d fleetiq -c \
  "SELECT model,name FROM ir_model WHERE model LIKE 'fleet.%' ORDER BY model;"
```

### 9.1 Données de démonstration

Le script `scripts/seed_fleetiq_data.py` crée un jeu de données complet et idempotent : 8 véhicules (`VEH-001` à `VEH-008`), 6 conducteurs, 4 clients, 9 missions facturables, 3 incidents, 8 matériels, 5 consommables, 13 mouvements, 1 intervention et 5 journaux de synchronisation.

```bash
# Linux / macOS / Git Bash
docker compose run --rm -T odoo odoo shell -d fleetiq --no-http < scripts/seed_fleetiq_data.py

# Windows PowerShell
Get-Content -Raw scripts/seed_fleetiq_data.py |
  docker compose run --rm -T odoo odoo shell -d fleetiq --no-http
```

Le menu racine **FleetIQ** regroupe ensuite : Tableau de bord, Véhicules, Missions, Factures, Incidents, Matériels, Consommables, Mouvements et Synchronisation Big Data.

---

## 10. Validation effectuée (2026-12-04)

Le module a été installé et mis à jour sur la base `fleetiq` (Odoo 17 en Docker), puis vérifié avec un scénario exécuté dans une transaction annulée (`rollback`, aucune donnée de test conservée) :

| Vérification | Résultat |
|---|---|
| Installation `-i fleet_equipment` / mise à jour `-u fleet_equipment` | OK (aucune erreur) |
| Création d'un véhicule avec marque + modèle | OK |
| Création de `EQ-TEST-1` affecté au véhicule | `equipment_count = 1` |
| Mission `ongoing` sur le véhicule | `operational_state = on_mission` |
| Drapeau `immobilized = True` | `operational_state = immobilized` (priorité respectée) |
| Sortie de 32,5 unités à 1,75 | `stock_qty = -32,5`, `total_cost = 56,88`, `vehicle.consumable_cost_total = 56,88` |
| Tableau de bord | `vehicle_total = 1`, `mission_active = 1`, `equipment_installed = 1`, `consumable_month_cost = 56,88` |
| Facture de mission | `amount_total = 267,75` pour `FAC/2026/0001` (225,00 HT + 42,75 TVA) |
| Facture redesignée | numéro visible sous le titre et dans le bandeau, bloc client, détails mission, tableau de ligne, totaux et pied de page |
| Rendu PDF QWeb | `%PDF` généré (29 127 octets), aucune erreur de template |
| Impression d'un brouillon | `FAC/2026/0009` attribué automatiquement, état `validated`, PDF généré, séquence restaurée à 9 |

Les contraintes d'unicité (`ref`, `event_id`, `invoice_ref`) et la validation `quantity > 0` sont déclarées au niveau Odoo/SQL. La séquence de facture est alignée sur la plus grande référence existante pour éviter les doublons.

### 10.1 Données réelles chargées

Le script de démonstration a ensuite été exécuté et **commité** sur la base `fleetiq`. Indicateurs obtenus :

| Indicateur | Valeur |
|---|---|
| Véhicules | 8 (6 disponibles, 2 en mission) |
| Missions | 9 (3 actives) |
| Incidents | 3 |
| Matériels | 8 (3 en stock, valeur d'achat 2 585,00) |
| Consommables | 5 (valeur du stock 5 092,75) |
| Mouvements | 13 (coût consommables 792,25) |
| Journal de synchronisation | 5 (1 pending, 1 sent, 2 ack, 1 error) |
| Factures | 5 validées (CA 966,88 TTC), 4 missions à facturer |

## 11. Fichiers produits

- `odoo/addons/fleet_equipment/__manifest__.py`
- `odoo/addons/fleet_equipment/__init__.py`
- `odoo/addons/fleet_equipment/models/__init__.py`
- `odoo/addons/fleet_equipment/models/models.py`
- `odoo/addons/fleet_equipment/views/views.xml`
- `odoo/addons/fleet_equipment/security/ir.model.access.csv`
- `odoo/addons/fleet_equipment/data/dashboard_data.xml`
- `odoo/addons/fleet_equipment/data/sequence.xml`
- `odoo/addons/fleet_equipment/report/report_mission_invoice.xml`
- `odoo/addons/fleet_equipment/README.md`
- `scripts/seed_fleetiq_data.py` (données de démonstration)
- `.opencode/skills/frontend-design/SKILL.md`
- `.opencode/skills/odoo-ui-design/SKILL.md`
- `.opencode/skills/qweb-report-design/SKILL.md`
