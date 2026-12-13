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
