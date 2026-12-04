# FleetIQ
FleetIQ_bigdata_ERP

## Modules Odoo
- `odoo/addons/fleet_mission` : véhicules (référence Big Data), missions, incidents.
- `odoo/addons/fleet_equipment` : matériel/équipements, consommables, mouvements de stock,
  journal de synchronisation et tableau de bord. Conception détaillée :
  `docs/conception_materiel_consommables.md`. Contexte projet : `context.md`.

Dans Odoo, le menu **FleetIQ** regroupe le tableau de bord et toutes les données
(véhicules, missions, incidents, matériels, consommables, mouvements, synchronisation).

## Données de démonstration
Le script `scripts/seed_fleetiq_data.py` est idempotent et fonctionne sur une base vide.

```bash
# Linux / macOS / Git Bash
docker compose run --rm -T odoo odoo shell -d fleetiq --no-http < scripts/seed_fleetiq_data.py

# Windows PowerShell
Get-Content -Raw scripts/seed_fleetiq_data.py |
  docker compose run --rm -T odoo odoo shell -d fleetiq --no-http
```
cd C:\Users\LENOVO\Desktop\3emeGL\FleetIQ
Démarrer l’infrastructure
bash
docker compose up -d postgres mongo kafka kafka-init traccar
docker compose ps
docker compose logs kafka-init
Créer la base Odoo fleetiq

À ne faire que si elle n’existe pas :

bash
docker compose exec postgres psql -U odoo -d postgres -c "\l"
docker compose run --rm odoo odoo -d fleetiq -i base,fleet,maintenance --without-demo=all --stop-after-init
docker compose up -d odoo
La première commande liste les bases. La deuxième crée fleetiq avec Fleet et Maintenance, et prend quelques minutes.

3. Vérifier la base
bash
docker compose exec postgres psql -U odoo -d fleetiq -c "SELECT name, state FROM ir_module_module WHERE name IN ('base','fleet','maintenance');"
Installer le module fleet_mission

Après avoir dézippé fleet_mission dans odoo/addons/ :

bash
docker compose run --rm odoo odoo -d fleetiq -i fleet_mission --stop-after-init
docker compose restart odoo
Accéder aux bases de données
bash
docker compose exec postgres psql -U odoo -d fleetiq
docker compose exec mongo mongosh -u fleetiq -p TON_MOT_DE_PASSE --authenticationDatabase admin


docker compose logs odoo --tail 60      # erreurs Odoo
docker compose ps                       # état des conteneurs
docker compose restart odoo             # redémarrer Odoo
docker compose stop                     # tout arrêter (données conservées)
docker compose up -d                    # tout redémarrer
Commandes de réinitialisation (à utiliser avec précaution) 
# Recréer la base Odoo si elle est cassée
docker compose stop odoo
docker compose exec postgres psql -U odoo -d postgres -c "DROP DATABASE fleetiq;"
docker compose run --rm odoo odoo -d fleetiq -i base,fleet,maintenance --without-demo=all --stop-after-init
docker compose up -d odoo

# Repartir de zéro sur MongoDB (efface ses données)
docker compose down
docker volume ls
docker volume rm NOM_DU_VOLUME_MONGO