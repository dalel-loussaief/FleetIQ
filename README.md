# FleetIQ

FleetIQ — plateforme de gestion de flotte : Odoo 17 (ERP), Kafka, Spark, MongoDB,
connecteur FastAPI et stack Elastic.

## Démarrage complet (Docker)

```bash
docker compose up -d
docker compose ps
docker compose logs -f odoo
```

Le service `connector` démarre avec le reste de la stack. Swagger est alors
disponible sans commande supplémentaire.

| Service | URL |
|---|---|
| Odoo | http://localhost:8070 |
| Simulation live (bouton carte Odoo) | voir [`SIMULATION_LIVE.md`](SIMULATION_LIVE.md) |
| Swagger (connecteur) | http://localhost:8000/docs |
| ReDoc | http://localhost:8000/redoc |
| OpenAPI JSON | http://localhost:8000/openapi.json |
| Mongo Express | http://localhost:8081 |
| Traccar | http://localhost:8082 |
| Kibana | http://localhost:5602 |
| Elasticsearch | http://localhost:9201 |

Vérification du connecteur :

```bash
docker compose ps connector
curl http://localhost:8000/health
```

## Modules Odoo

- `odoo/addons/fleet_mission` : véhicules (référence Big Data), missions, incidents.
- `odoo/addons/fleet_equipment` : matériel/équipements, consommables, mouvements
  de stock, facturation des missions, journal de synchronisation et tableau de
  bord. Conception détaillée : `docs/conception_materiel_consommables.md`.
  Contexte projet : `context.md`.

Dans Odoo, le menu **FleetIQ** regroupe le tableau de bord, les véhicules, les
missions, les factures, les incidents, les matériels, les consommables, les
mouvements et la synchronisation Big Data.

## Facturation et impression

Une mission peut être facturée depuis sa fiche :

1. ouvrir **FleetIQ → Missions → une mission** ;
2. renseigner le client, la distance et le prix au km dans l'onglet
   **Facturation** ;
3. cliquer sur **Facturer & imprimer**.

Le bouton génère une référence `FAC/AAAA/NNNN`, valide la facture et produit un
PDF A4 avec l'en-tête société, le client, le détail de la mission, la TVA et le
total TTC. Le template a été retravaillé (bandeau facture, bloc client, détails
mission, tableau de ligne, totaux et pied de page) et affiche toujours le numéro
de facture. Une impression lancée depuis **Imprimer → Facture de mission**
attribue aussi automatiquement la référence si nécessaire, afin qu'aucune
facture ne soit imprimée sans identifiant. Les factures sont aussi listées dans
**FleetIQ → Factures**.

## Données de démonstration

Le script `scripts/seed_fleetiq_data.py` est idempotent et fonctionne sur une
base vide. Il crée 8 véhicules, 4 clients, 9 missions facturables, 8 matériels,
5 consommables, 13 mouvements, une intervention et des journaux de synchro. Il
configure aussi la société de démonstration **FleetIQ** (Tunis, TVA et devise
TND) lorsque la base utilise encore la société Odoo par défaut `My Company` en
USD, afin que les en-têtes et montants des factures soient cohérents.

```bash
# Linux / macOS / Git Bash
docker compose run --rm -T odoo odoo shell -d fleetiq --no-http < scripts/seed_fleetiq_data.py

# Windows PowerShell
Get-Content -Raw scripts/seed_fleetiq_data.py |
  docker compose run --rm -T odoo odoo shell -d fleetiq --no-http
```

## Skills OpenCode

Les skills projet sont dans `.opencode/skills/` et sont découverts
automatiquement par OpenCode :

| Skill | Usage |
|---|---|
| `frontend-design` | Direction visuelle, hiérarchie, typographie, couleurs, accessibilité |
| `odoo-ui-design` | Écrans Odoo 17, vues XML, SCSS, dashboards, menus |
| `qweb-report-design` | Rapports PDF QWeb : factures, bons, documents imprimables |

Invocation explicite dans une conversation : `@frontend-design`,
`@odoo-ui-design` ou `@qweb-report-design`.

## Créer la base Odoo

À ne faire que si elle n'existe pas :

```bash
docker compose exec postgres psql -U odoo -d postgres -c "\l"
docker compose run --rm odoo odoo -d fleetiq -i base,fleet,maintenance --without-demo=all --stop-after-init
docker compose up -d odoo
```

Vérifier la base :

```bash
docker compose exec postgres psql -U odoo -d fleetiq -c \
  "SELECT name, state FROM ir_module_module WHERE name IN ('base','fleet','maintenance');"
```

Installer les modules :

```bash
docker compose run --rm odoo odoo -d fleetiq -i fleet_mission --stop-after-init
docker compose run --rm odoo odoo -d fleetiq -i fleet_equipment --stop-after-init
docker compose restart odoo
```

## Commandes utiles

```bash
docker compose exec postgres psql -U odoo -d fleetiq
docker compose exec mongo mongosh -u fleetiq -p TON_MOT_DE_PASSE --authenticationDatabase admin
docker compose logs odoo --tail 60      # erreurs Odoo
docker compose ps                       # état des conteneurs
docker compose restart odoo             # redémarrer Odoo
docker compose stop                     # tout arrêter (données conservées)
docker compose up -d                    # tout redémarrer
```

## Réinitialisation (prudence)

```bash
# Recréer la base Odoo si elle est cassée
docker compose stop odoo
docker compose exec postgres psql -U odoo -d postgres -c "DROP DATABASE fleetiq;"
docker compose run --rm odoo odoo -d fleetiq -i base,fleet,maintenance --without-demo=all --stop-after-init
docker compose up -d odoo

# Repartir de zéro sur MongoDB (efface ses données)
docker compose down
docker volume ls
docker volume rm NOM_DU_VOLUME_MONGO
```
