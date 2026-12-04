# fleet_equipment — Matériel & Consommables (FleetIQ)

Extension Odoo 17 du module `fleet_mission`.

## Contenu

- `fleet.equipment.category` : catégories de matériel (code unique).
- `fleet.equipment` : matériel/équipements (`EQ-001`), état, affectation véhicule, coût, contrôle.
- `fleet.equipment.assignment` : historique des affectations.
- `fleet.consumable` : matières/consommables (`CONS-001`), unité, coût, stock calculé.
- `fleet.consumable.move` : entrées/sorties rattachées à un véhicule, matériel, mission ou maintenance.
- `fleet.sync.log` : journal Odoo ↔ Big Data avec `event_id` unique, statut, erreurs, tentatives.
- `fleet.dashboard` : indicateurs descriptifs (fiche unique, bouton de rafraîchissement).
- Extensions : `fleet.vehicle` (statut opérationnel, matériels, consommations),
  `fleet.mission` (consommations, client, distance, prix, TVA, facture),
  `maintenance.request` (matériel Fleet, consommables).
- Facturation : séquence `FAC/AAAA/NNNN`, bouton **Facturer & imprimer**,
  rapport PDF A4 `report_mission_invoice.xml` et menu **Factures**.
  Toute impression (bouton ou menu **Imprimer**) garantit l'attribution d'un
  numéro de facture et la validation du document. Le template PDF affiche
  clairement le numéro, le client, la mission, la ligne, la TVA et les totaux.

## Installation

```bash
docker compose run --rm odoo odoo -d fleetiq -i fleet_equipment --stop-after-init
docker compose restart odoo
```

## Dépendances

`fleet`, `maintenance`, `fleet_mission`, `web`.

## Conception détaillée

Voir `docs/conception_materiel_consommables.md` à la racine du dépôt.

## Règles importantes

- Les références `VEH-001` / `EQ-001` / `CONS-001` sont les clés de jointure avec Kafka/MongoDB.
- Les positions GPS brutes restent dans MongoDB : aucun champ brut GPS n'est ajouté à Odoo.
- Aucun Machine Learning n'est utilisé : les rappels et seuils sont des comparaisons simples.
- Aucun secret n'est stocké dans le module.
