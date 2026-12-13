"""Peuple Odoo avec des données FleetIQ complètes (à exécuter dans `odoo shell`).

Contrairement à `seed_odoo.py`, ce script fonctionne sur une base vide : il crée
les marques, modèles, véhicules, conducteurs, missions, incidents, catégories,
matériels, consommables, mouvements, une intervention et des journaux de synchro.

Idempotent : chaque enregistrement est recherché avant création.

Usage :
    docker compose run --rm -T odoo odoo shell -d fleetiq --no-http < scripts/seed_fleetiq_data.py
"""

import re
from datetime import datetime, timedelta

now = datetime.now().replace(minute=0, second=0, microsecond=0)

# ---------------------------------------------------------------- société démo
company = env.company
demo_company_details = (
    "<p>FleetIQ<br/>"
    "12 rue du Lac<br/>"
    "1000 Tunis</p>"
)
if company.name == "My Company":
    country = env.ref("base.tn", raise_if_not_found=False)
    company_values = {
        "name": "FleetIQ",
        "street": "12 rue du Lac",
        "zip": "1000",
        "city": "Tunis",
        "vat": "TN123456789",
        "email": "contact@fleetiq.tn",
        "phone": "+216 70 000 000",
        "website": "https://fleetiq.tn",
        "company_details": demo_company_details,
    }
    if country:
        company_values["country_id"] = country.id
    company.write(company_values)
    if company.currency_id.name == "USD":
        tnd = env.ref("base.TND", raise_if_not_found=False)
        usd = env.ref("base.USD", raise_if_not_found=False)
        if tnd:
            tnd.active = True
            company.currency_id = tnd
            if usd:
                env["fleet.mission"].search(
                    [("currency_id", "=", usd.id)]).write({"currency_id": tnd.id})
                env["fleet.dashboard"].search(
                    [("currency_id", "=", usd.id)]).write({"currency_id": tnd.id})
elif company.name == "FleetIQ" and any(
        marker in str(company.company_details or "")
        for marker in ("My Company", "Tunisie")):
    # Répare les bases créées avant la mise à jour de l'en-tête société.
    company.company_details = demo_company_details


def find_or_create(model, domain, vals):
    rec = env[model].search(domain, limit=1)
    if rec:
        return rec
    return env[model].create(vals)


# ---------------------------------------------------------------- réparation UTF-8
# Les premiers imports via PowerShell pouvaient remplacer les accents par "??".
# On répare les données de démonstration par leurs identifiants stables.
tunisia = env.ref("base.tn", raise_if_not_found=False)

clients_data = [
    ("Société Alpha", "Tunis", "1000", "12 rue du Lac", "TN123456789",
     "+216 71 123 456", "contact@societe-alpha.tn"),
    ("Société Beta", "Sfax", "3000", "8 avenue Habib Bourguiba", "TN987654321",
     "+216 74 234 567", "contact@societe-beta.tn"),
    ("Société Gamma", "Sousse", "4000", "25 rue de la Corniche", "TN456789123",
     "+216 73 345 678", "contact@societe-gamma.tn"),
    ("Société Delta", "Bizerte", "7000", "3 rue du Port", "TN321654987",
     "+216 72 456 789", "contact@societe-delta.tn"),
]

for name, city, zip_code, street, vat, phone, email in clients_data:
    partner = env["res.partner"].search([("vat", "=", vat)], limit=1)
    if partner:
        values = {
            "name": name,
            "is_company": True,
            "street": street,
            "city": city,
            "zip": zip_code,
            "phone": phone,
            "email": email,
        }
        if tunisia:
            values["country_id"] = tunisia.id
        partner.write(values)

mission_name_repairs = {
    "Transfert Sfax-Gab??s": ("Transfert Sfax-Gabès", "Gabès"),
    "Tourn??e Nabeul": ("Tournée Nabeul", None),
    "Tourn??e Cap Bon": ("Tournée Cap Bon", None),
}
for old_name, (new_name, destination) in mission_name_repairs.items():
    mission = env["fleet.mission"].search([("name", "=", old_name)], limit=1)
    if mission:
        values = {"name": new_name}
        if destination:
            values["destination"] = destination
        mission.write(values)

for mission in env["fleet.mission"].search([("origin", "=", "Gab??s")]):
    mission.origin = "Gabès"
for mission in env["fleet.mission"].search([("destination", "=", "Gab??s")]):
    mission.destination = "Gabès"

category_repairs = {
    "CAT-GPS": {"description": "Boîtiers de géolocalisation et télématique."},
    "CAT-TOOL": {"description": "Outillage embarqué et kits de sécurité."},
    "CAT-ACCESS": {"description": "Accessoires véhicule et équipements divers."},
}
for code, values in category_repairs.items():
    category = env["fleet.equipment.category"].search([("code", "=", code)], limit=1)
    if category:
        category.write(values)

equipment_repairs = {
    "EQ-005": {"name": "Kit sécurité-01"},
    "EQ-008": {"name": "Support téléphone-01"},
}
for ref, values in equipment_repairs.items():
    equipment = env["fleet.equipment"].search([("ref", "=", ref)], limit=1)
    if equipment:
        equipment.write(values)

consumable_repairs = {
    "CONS-004": {"name": "Filtre à huile"},
}
for ref, values in consumable_repairs.items():
    consumable = env["fleet.consumable"].search([("ref", "=", ref)], limit=1)
    if consumable:
        consumable.write(values)

incident_repairs = {
    "Panne climatisation": {
        "description": "Climatisation hors service pendant la tournée.",
    },
    "Accrochage parking": {
        "description": "Rayure légère sur le pare-chocs arrière.",
    },
}
for name, values in incident_repairs.items():
    incident = env["fleet.incident"].search([("name", "=", name)], limit=1)
    if incident:
        incident.write(values)

maintenance_repairs = {
    "Vidange VEH-001": {
        "description": "Vidange et remplacement du filtre à huile.",
    },
}
for name, values in maintenance_repairs.items():
    request = env["maintenance.request"].search([("name", "=", name)], limit=1)
    if request:
        request.write(values)

plate_repairs = {
    "VEH-001": "123 TUN 4567",
    "VEH-002": "100 TUN 5487",
    "VEH-003": "205 TUN 6352",
    "VEH-004": "456 TUN 7890",
    "VEH-005": "567 TUN 8901",
    "VEH-006": "678 TUN 9012",
    "VEH-007": "789 TUN 0123",
    "VEH-008": "890 TUN 1234",
}
for ref, plate in plate_repairs.items():
    vehicle = env["fleet.vehicle"].search([("vehicle_ref", "=", ref)], limit=1)
    if vehicle:
        vehicle.license_plate = plate


# ---------------------------------------------------------------- marques/modèles
brand_models = {
    "Renault": ["Clio", "Master"],
    "Peugeot": ["208", "Partner"],
    "Toyota": ["Hilux", "Corolla"],
    "Ford": ["Transit", "Ranger"],
    "Mercedes": ["Sprinter"],
}
models = {}
for brand_name, model_names in brand_models.items():
    brand = find_or_create("fleet.vehicle.model.brand",
                           [("name", "=", brand_name)], {"name": brand_name})
    for model_name in model_names:
        models[f"{brand_name} {model_name}"] = find_or_create(
            "fleet.vehicle.model",
            [("name", "=", model_name), ("brand_id", "=", brand.id)],
            {"name": model_name, "brand_id": brand.id},
        )

# ---------------------------------------------------------------- conducteurs
drivers_data = [
    ("Ahmed Ben Salah", "+216 20 111 222"),
    ("Sami Trabelsi", "+216 21 222 333"),
    ("Nour Gharbi", "+216 22 333 444"),
    ("Karim Jlassi", "+216 23 444 555"),
    ("Mariem Hamdi", "+216 24 555 666"),
    ("Yassine Ayari", "+216 25 666 777"),
]
drivers = [
    find_or_create("res.partner", [("name", "=", name)],
                   {"name": name, "phone": phone, "is_company": False})
    for name, phone in drivers_data
]

# ---------------------------------------------------------------- clients
clients = {}
for name, city, zip_code, street, vat, phone, email in clients_data:
    client_values = {
        "name": name,
        "is_company": True,
        "street": street,
        "city": city,
        "zip": zip_code,
        "vat": vat,
        "phone": phone,
        "email": email,
    }
    if tunisia:
        client_values["country_id"] = tunisia.id
    clients[name] = find_or_create(
        "res.partner", [("vat", "=", vat)], client_values)

# ---------------------------------------------------------------- véhicules
vehicles_data = [
    ("VEH-001", "123 TUN 4567", "Renault Clio", 0),
    ("VEH-002", "100 TUN 5487", "Peugeot 208", 1),
    ("VEH-003", "205 TUN 6352", "Toyota Hilux", 2),
    ("VEH-004", "456 TUN 7890", "Ford Transit", 3),
    ("VEH-005", "567 TUN 8901", "Renault Master", 4),
    ("VEH-006", "678 TUN 9012", "Peugeot Partner", 5),
    ("VEH-007", "789 TUN 0123", "Toyota Corolla", 0),
    ("VEH-008", "890 TUN 1234", "Mercedes Sprinter", 1),
]
vehicles = {}
for ref, plate, model_key, driver_idx in vehicles_data:
    vehicle = find_or_create(
        "fleet.vehicle",
        [("vehicle_ref", "=", ref)],
        {
            "vehicle_ref": ref,
            "license_plate": plate,
            "model_id": models[model_key].id,
            "driver_id": drivers[driver_idx].id,
        },
    )
    vehicles[ref] = vehicle

# ---------------------------------------------------------------- missions
missions_data = [
    ("MIS-001", "Livraison Tunis-Sousse", "VEH-001", "Tunis", "Sousse", -4, 4, "ongoing"),
    ("MIS-002", "Transfert Sfax-Gabès", "VEH-002", "Sfax", "Gabès", 20, 5, "planned"),
    ("MIS-003", "Tournée Nabeul", "VEH-003", "Tunis", "Nabeul", -30, 6, "done"),
    ("MIS-004", "Livraison Bizerte", "VEH-004", "Tunis", "Bizerte", -8, 3, "late"),
    ("MIS-005", "Approvisionnement Sousse", "VEH-005", "Sousse", "Tunis", -52, 4, "done"),
    ("MIS-006", "Livraison Kairouan", "VEH-001", "Tunis", "Kairouan", -2, 3, "ongoing"),
    ("MIS-007", "Transfert Djerba", "VEH-006", "Gabès", "Djerba", 48, 4, "planned"),
    ("MIS-008", "Tournée Cap Bon", "VEH-007", "Tunis", "Nabeul", -24, 5, "done"),
    ("MIS-009", "Livraison Gafsa", "VEH-008", "Sfax", "Gafsa", -12, 5, "cancelled"),
]
missions = {}
for code, name, ref, origin, dest, start_h, duration, state in missions_data:
    start = now + timedelta(hours=start_h)
    mission = find_or_create(
        "fleet.mission", [("name", "=", name)],
        {
            "name": name,
            "vehicle_id": vehicles[ref].id,
            "driver_id": vehicles[ref].driver_id.id,
            "origin": origin,
            "destination": dest,
            "planned_start": start,
            "planned_end": start + timedelta(hours=duration),
            "actual_start": start if state in ("ongoing", "done", "late") else False,
            "actual_end": start + timedelta(hours=duration) if state == "done" else False,
            "state": state,
        },
    )
    missions[code] = mission

# ---------------------------------------------------------------- facturation
mission_billing = {
    "MIS-001": ("Société Alpha", 180.0, 1.250, "validated"),
    "MIS-002": ("Société Beta", 320.0, 1.100, "draft"),
    "MIS-003": ("Société Gamma", 95.0, 1.400, "validated"),
    "MIS-004": ("Société Delta", 65.0, 1.600, "validated"),
    "MIS-005": ("Société Alpha", 145.0, 1.300, "validated"),
    "MIS-006": ("Société Beta", 160.0, 1.200, "draft"),
    "MIS-007": ("Société Gamma", 290.0, 1.150, "draft"),
    "MIS-008": ("Société Delta", 120.0, 1.350, "validated"),
    "MIS-009": ("Société Alpha", 350.0, 1.050, "draft"),
}
for code, (client_name, distance, unit_price, invoice_state) in mission_billing.items():
    mission = missions[code]
    values = {}
    if not mission.company_id:
        values["company_id"] = env.company.id
    if not mission.currency_id:
        values["currency_id"] = env.company.currency_id.id
    if not mission.invoice_date:
        values["invoice_date"] = now.date()
    if not mission.invoice_state:
        values["invoice_state"] = "draft"
    if not mission.client_id:
        values.update({
            "client_id": clients[client_name].id,
            "distance_km": distance,
            "unit_price": unit_price,
            "tax_rate": 19.0,
        })
    if invoice_state == "validated" and not mission.invoice_ref:
        values["invoice_ref"] = (
            env["ir.sequence"].next_by_code("fleet.mission.invoice") or "/")
        values["invoice_state"] = "validated"
    if values:
        mission.write(values)

# Aligne la séquence sur la plus grande référence existante afin qu'une
# nouvelle facture ne réutilise jamais un numéro déjà présent.
max_invoice_number = 0
for ref in env["fleet.mission"].search([("invoice_ref", "!=", False)]).mapped("invoice_ref"):
    match = re.search(r"(\d+)$", ref or "")
    if match:
        max_invoice_number = max(max_invoice_number, int(match.group(1)))
sequence = env.ref("fleet_equipment.seq_fleet_mission_invoice")
if max_invoice_number and sequence.number_next_actual <= max_invoice_number:
    sequence.number_next_actual = max_invoice_number + 1

# ---------------------------------------------------------------- incidents
incidents_data = [
    ("Incident A1 - embouteillage", "MIS-001", "VEH-001", "delay",
     "Retard de 40 minutes sur l'autoroute A1."),
    ("Panne climatisation", "MIS-003", "VEH-003", "breakdown",
     "Climatisation hors service pendant la tournée."),
    ("Accrochage parking", "MIS-005", "VEH-005", "accident",
     "Rayure légère sur le pare-chocs arrière."),
]
for name, mission_code, ref, type_, description in incidents_data:
    find_or_create(
        "fleet.incident", [("name", "=", name)],
        {
            "name": name,
            "mission_id": missions[mission_code].id,
            "vehicle_id": vehicles[ref].id,
            "type": type_,
            "description": description,
            "date": now - timedelta(hours=2),
        },
    )

# ---------------------------------------------------------------- catégories matériel
categories_data = [
    ("CAT-GPS", "Traceurs GPS", "Boîtiers de géolocalisation et télématique."),
    ("CAT-TIRE", "Pneus", "Pneus et roues de secours."),
    ("CAT-TOOL", "Outils", "Outillage embarqué et kits de sécurité."),
    ("CAT-ACCESS", "Accessoires", "Accessoires véhicule et équipements divers."),
]
categories = {}
for code, name, description in categories_data:
    categories[code] = find_or_create(
        "fleet.equipment.category", [("code", "=", code)],
        {"code": code, "name": name, "description": description},
    )

# ---------------------------------------------------------------- matériel
equipment_data = [
    ("EQ-001", "Traceur GPS-01", "CAT-GPS", "installed", "VEH-001", "GPS-TR-001", 450.0),
    ("EQ-002", "Traceur GPS-02", "CAT-GPS", "installed", "VEH-002", "GPS-TR-002", 450.0),
    ("EQ-003", "Traceur GPS-03", "CAT-GPS", "stock", None, "GPS-TR-003", 450.0),
    ("EQ-004", "Traceur GPS-04", "CAT-GPS", "maintenance", "VEH-003", "GPS-TR-004", 450.0),
    ("EQ-005", "Kit sécurité-01", "CAT-TOOL", "installed", "VEH-004", "KIT-SEC-001", 120.0),
    ("EQ-006", "Pneu de secours-01", "CAT-TIRE", "stock", None, "TIRE-SP-001", 180.0),
    ("EQ-007", "Traceur GPS-05", "CAT-GPS", "installed", "VEH-005", "GPS-TR-005", 450.0),
    ("EQ-008", "Support téléphone-01", "CAT-ACCESS", "stock", None, "ACC-SUP-001", 35.0),
]
equipment = {}
for ref, name, cat_code, state, vehicle_ref, serial, cost in equipment_data:
    rec = find_or_create(
        "fleet.equipment", [("ref", "=", ref)],
        {
            "ref": ref,
            "name": name,
            "category_id": categories[cat_code].id,
            "state": state,
            "vehicle_id": vehicles[vehicle_ref].id if vehicle_ref else False,
            "serial_number": serial,
            "purchase_cost": cost,
            "purchase_date": (now - timedelta(days=120)).date(),
            "install_date": (now - timedelta(days=90)).date() if state == "installed" else False,
            "next_inspection_date": (now + timedelta(days=90)).date(),
        },
    )
    equipment[ref] = rec
    if state == "installed" and vehicle_ref:
        find_or_create(
            "fleet.equipment.assignment",
            [("equipment_id", "=", rec.id), ("vehicle_id", "=", vehicles[vehicle_ref].id),
             ("end_date", "=", False)],
            {
                "equipment_id": rec.id,
                "vehicle_id": vehicles[vehicle_ref].id,
                "start_date": now - timedelta(days=90),
                "odometer_start": 15000.0,
                "reason": "Installation initiale",
            },
        )

# ---------------------------------------------------------------- consommables
consumables_data = [
    ("CONS-001", "Gasoil", "fuel", "l", 1.90, 200.0),
    ("CONS-002", "Huile moteur 5W30", "oil", "l", 8.50, 20.0),
    ("CONS-003", "Pneu 205/55 R16", "tire", "piece", 180.0, 4.0),
    ("CONS-004", "Filtre à huile", "part", "piece", 25.0, 10.0),
    ("CONS-005", "Kit sécurité", "tool", "piece", 45.0, 2.0),
]
consumables = {}
for ref, name, category, uom, unit_cost, min_stock in consumables_data:
    consumables[ref] = find_or_create(
        "fleet.consumable", [("ref", "=", ref)],
        {
            "ref": ref,
            "name": name,
            "category": category,
            "uom": uom,
            "unit_cost": unit_cost,
            "min_stock": min_stock,
        },
    )

# ---------------------------------------------------------------- mouvements
def move(ref, move_type, qty, unit_cost, days_ago, vehicle_ref=None,
         equipment_ref=None, mission_code=None, reference=None):
    return find_or_create(
        "fleet.consumable.move",
        [("consumable_id", "=", consumables[ref].id),
         ("reference", "=", reference), ("move_type", "=", move_type)],
        {
            "consumable_id": consumables[ref].id,
            "move_type": move_type,
            "quantity": qty,
            "unit_cost": unit_cost,
            "date": now - timedelta(days=days_ago),
            "vehicle_id": vehicles[vehicle_ref].id if vehicle_ref else False,
            "equipment_id": equipment[equipment_ref].id if equipment_ref else False,
            "mission_id": missions[mission_code].id if mission_code else False,
            "reference": reference,
        },
    )


# Entrées de stock (réapprovisionnements)
move("CONS-001", "in", 1000.0, 1.85, 30, reference="BL-2026-001")
move("CONS-002", "in", 100.0, 8.20, 30, reference="BL-2026-002")
move("CONS-003", "in", 12.0, 175.0, 30, reference="BL-2026-003")
move("CONS-004", "in", 30.0, 24.0, 30, reference="BL-2026-004")
move("CONS-005", "in", 5.0, 42.0, 30, reference="BL-2026-005")

# Sorties (consommations liées aux véhicules/missions)
move("CONS-001", "out", 45.0, 1.90, 1, "VEH-001", None, "MIS-001", "PLEIN-001")
move("CONS-001", "out", 38.0, 1.90, 2, "VEH-002", None, "MIS-002", "PLEIN-002")
move("CONS-001", "out", 52.0, 1.90, 3, "VEH-003", None, "MIS-003", "PLEIN-003")
move("CONS-002", "out", 5.0, 8.50, 1, "VEH-001", "EQ-001", None, "VIDANGE-001")
move("CONS-003", "out", 2.0, 180.0, 5, "VEH-003", "EQ-004", "MIS-003", "PNEU-001")
move("CONS-004", "out", 2.0, 25.0, 1, "VEH-002", None, None, "FILTRE-001")
move("CONS-005", "out", 1.0, 45.0, 4, "VEH-004", "EQ-005", "MIS-004", "KIT-001")

# ---------------------------------------------------------------- maintenance
team = find_or_create("maintenance.team", [("name", "=", "Atelier FleetIQ")],
                      {"name": "Atelier FleetIQ"})
request = find_or_create(
    "maintenance.request", [("name", "=", "Vidange VEH-001")],
    {
        "name": "Vidange VEH-001",
        "maintenance_team_id": team.id,
        "fleet_equipment_id": equipment["EQ-001"].id,
        "request_date": now - timedelta(days=1),
        "schedule_date": now + timedelta(days=2),
        "maintenance_type": "preventive",
        "description": "Vidange et remplacement du filtre à huile.",
    },
)
move("CONS-002", "out", 4.5, 8.50, 1, "VEH-001", "EQ-001", None, "VIDANGE-002")

# ---------------------------------------------------------------- journal synchro
sync_data = [
    ("out", "vehicle", "VEH-001", "evt-demo-0001", "ack", 0),
    ("out", "vehicle", "VEH-002", "evt-demo-0002", "sent", 0),
    ("out", "equipment", "EQ-001", "evt-demo-0003", "ack", 0),
    ("out", "consumable", "CONS-001", "evt-demo-0004", "pending", 0),
    ("in", "statistics", "VEH-003", "evt-demo-0005", "error", 2),
]
for direction, resource, record_ref, event_id, status, retries in sync_data:
    find_or_create(
        "fleet.sync.log", [("event_id", "=", event_id)],
        {
            "direction": direction,
            "resource_type": resource,
            "record_ref": record_ref,
            "event_id": event_id,
            "status": status,
            "sent_at": now - timedelta(hours=1) if status != "pending" else False,
            "retry_count": retries,
            "error_message": "Timeout connecteur" if status == "error" else False,
            "payload": '{"source": "seed_fleetiq_data"}',
        },
    )

env.cr.commit()

# ---------------------------------------------------------------- résumé
print("=== FleetIQ : données créées ===")
print("Véhicules        :", env["fleet.vehicle"].search_count([]))
print("Missions         :", env["fleet.mission"].search_count([]))
print("Incidents        :", env["fleet.incident"].search_count([]))
print("Matériels        :", env["fleet.equipment"].search_count([]))
print("Consommables     :", env["fleet.consumable"].search_count([]))
print("Mouvements       :", env["fleet.consumable.move"].search_count([]))
print("Interventions    :", env["maintenance.request"].search_count([("name", "like", "Vidange VEH")]))
print("Journal synchro  :", env["fleet.sync.log"].search_count([]))
dash = env.ref("fleet_equipment.fleet_dashboard_main", raise_if_not_found=False)
if not dash:
    dash = env["fleet.dashboard"].create({})
print("Dashboard        : véhicules=%s disponibles=%s en_mission=%s immobilisés=%s"
      % (dash.vehicle_total, dash.vehicle_available,
         dash.vehicle_on_mission, dash.vehicle_immobilized))
print("                   missions=%s actives=%s incidents=%s"
      % (dash.mission_total, dash.mission_active, dash.incident_total))
print("                   CA_facturé=%.2f missions_à_facturer=%s validées=%s"
      % (dash.mission_revenue_total, dash.invoice_draft_count,
         dash.invoice_validated_count))
print("                   matériels=%s stock=%s valeur_achat=%.2f"
      % (dash.equipment_total, dash.equipment_in_stock, dash.equipment_purchase_total))
print("                   stock_consommables=%.2f coût_30j=%.2f coût_total=%.2f"
      % (dash.consumable_stock_value, dash.consumable_month_cost,
         dash.consumable_cost_total))
print("                   synchro pending=%s sent=%s ack=%s error=%s"
      % (dash.sync_pending_count, dash.sync_sent_count,
         dash.sync_ack_count, dash.sync_error_count))
env.cr.rollback()
