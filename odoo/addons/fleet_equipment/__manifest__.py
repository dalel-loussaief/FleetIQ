# Manifeste du module applicatif principal FleetIQ (Odoo 17).
#
# Dépendances :
#   - fleet / maintenance : objets standards étendus par _inherit (sans les modifier) ;
#   - fleet_mission : socle métier (vehicle_ref, missions, incidents) ;
#   - web : chargement des assets OWL/JS/SCSS du backend.
#
# Données installées (data) : droits d'accès, fiche dashboard, séquence de
# facturation FAC/AAAA/NNNN, vues XML, rapport QWeb PDF.
#
# Assets frontend (web.assets_backend) : Leaflet (carte temps réel), feuilles
# SCSS, templates XML OWL, puis les composants JS dans leur ordre de chargement
# (librairie -> composants -> dashboard qui les orchestre).
{
    "name": "Fleet Equipment & Consumables",
    "version": "17.0.1.0.0",
    "summary": "Matériel, équipements et consommables pour FleetIQ",
    "description": """
Extension du module fleet_mission : gestion du matériel installé sur les
véhicules, du catalogue de consommables, des mouvements de stock, du journal
de synchronisation Big Data et d'un tableau de bord opérationnel.

Conforme au cahier des charges FleetIQ : pas de Machine Learning, les données
GPS brutes restent dans MongoDB, les références VEH-/EQ-/CONS- restent cohérentes.
    """,
    "author": "FleetIQ",
    "license": "LGPL-3",
    "depends": ["fleet", "maintenance", "fleet_mission", "web"],
    "data": [
        "security/ir.model.access.csv",
        "data/dashboard_data.xml",
        "data/sequence.xml",
        "views/views.xml",
        "report/report_mission_invoice.xml",
    ],
    "assets": {
        "web.assets_backend": [
            "fleet_equipment/static/src/lib/leaflet/leaflet.css",
            "fleet_equipment/static/src/scss/fleet_dashboard.scss",
            "fleet_equipment/static/src/scss/fleet_components.scss",
            "fleet_equipment/static/src/xml/fleet_dashboard.xml",
            "fleet_equipment/static/src/xml/fleet_components.xml",
            "fleet_equipment/static/src/lib/leaflet/leaflet.js",
            "fleet_equipment/static/src/js/fleet_live_map.js",
            "fleet_equipment/static/src/js/fleet_sync_center.js",
            "fleet_equipment/static/src/js/fleet_assistant.js",
            "fleet_equipment/static/src/js/fleet_detail_dialog.js",
            "fleet_equipment/static/src/js/fleet_dashboard.js",
        ],
    },
    "installable": True,
    "application": True,
}
