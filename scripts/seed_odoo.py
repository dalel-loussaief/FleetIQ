# Peuple Odoo avec les données de test FleetIQ (à exécuter dans `odoo shell`).
# Relançable sans risque : ce qui existe déjà n'est pas recréé.
from datetime import datetime, timedelta

Vehicle = env["fleet.vehicle"]
Model = env["fleet.vehicle.model"]
Partner = env["res.partner"]
Mission = env["fleet.mission"]
Incident = env["fleet.incident"]
Users = env["res.users"]

# ---------- 1. Véhicules : références Big Data VEH-001 .. VEH-005 ----------
by_plate = {"123 TU 4567": "VEH-001", "100 TU 5487": "VEH-002", "205 TU 6352": "VEH-003"}
for plate, ref in by_plate.items():
    v = Vehicle.search([("license_plate", "=", plate)], limit=1)
    if v and not v.vehicle_ref and not Vehicle.search([("vehicle_ref", "=", ref)]):
        v.vehicle_ref = ref

extra = [("VEH-004", "456 TUN 7890", "Hilux"), ("VEH-005", "567 TUN 8901", "Master")]
for ref, plate, model_name in extra:
    if Vehicle.search([("vehicle_ref", "=", ref)]):
        continue
    model = (Model.search([("name", "ilike", model_name)], limit=1)
             or Model.search([], limit=1))
    Vehicle.create({"model_id": model.id, "license_plate": plate, "vehicle_ref": ref})

vehicles = Vehicle.search([("vehicle_ref", "!=", False)], order="vehicle_ref")
print("Véhicules avec référence :", [(v.vehicle_ref, v.license_plate) for v in vehicles])

# ---------- 2. Conducteurs ----------
drivers_data = [("Ahmed Ben Salah", "+216 20 111 222"), ("Sami Trabelsi", "+216 21 222 333"),
                ("Nour Gharbi", "+216 22 333 444"), ("Karim Jlassi", "+216 23 444 555"),
                ("Mariem Hamdi", "+216 24 555 666")]
drivers = []
for name, phone in drivers_data:
    p = Partner.search([("name", "=", name)], limit=1) or Partner.create({"name": name, "phone": phone})
    drivers.append(p)
for v, d in zip(vehicles, drivers):
    if not v.driver_id:
        v.driver_id = d.id

# ---------- 3. Missions ----------
now = datetime.now().replace(minute=0, second=0, microsecond=0)
missions_data = [
    ("Livraison Tunis-Sousse", 0, "Tunis", "Sousse", now - timedelta(hours=3), 3, "ongoing"),
    ("Transfert Sfax-Gabès", 1, "Sfax", "Gabès", now + timedelta(days=1), 4, "planned"),
    ("Tournée Nabeul", 2, "Tunis", "Nabeul", now - timedelta(days=1), 3, "done"),
    ("Livraison Bizerte", 3, "Tunis", "Bizerte", now - timedelta(hours=6), 2, "late"),
]
missions = {}
for name, idx, origin, dest, start, hours, state in missions_data:
    m = Mission.search([("name", "=", name)], limit=1)
    if not m and idx < len(vehicles):
        m = Mission.create({
            "name": name, "vehicle_id": vehicles[idx].id, "driver_id": drivers[idx].id,
            "origin": origin, "destination": dest, "planned_start": start,
            "planned_end": start + timedelta(hours=hours), "state": state})
    missions[name] = m

# ---------- 4. Incident ----------
m = missions.get("Livraison Tunis-Sousse")
if m and not Incident.search([("name", "=", "Retard embouteillage A1")]):
    Incident.create({"name": "Retard embouteillage A1", "mission_id": m.id,
                     "vehicle_id": m.vehicle_id.id, "type": "delay",
                     "description": "Retard de 40 minutes à cause d'un accident sur l'autoroute."})

# ---------- 5. Utilisateurs de test ----------
def group(xmlid):
    return env.ref(xmlid).id

users_data = [
    ("Gestionnaire Flotte", "gestionnaire@fleetiq.local", ["base.group_user", "fleet.fleet_group_manager"]),
    ("Responsable Maintenance", "maintenance@fleetiq.local",
     ["base.group_user", "fleet.fleet_group_user", "maintenance.group_equipment_manager"]),
    ("Analyste", "analyste@fleetiq.local", ["base.group_user"]),
]
for name, login, groups in users_data:
    if Users.search([("login", "=", login)]):
        continue
    Users.create({"name": name, "login": login, "email": login, "password": "Fleetiq2026!",
                  "groups_id": [(6, 0, [group(g) for g in groups])]})

env.cr.commit()
print("Terminé. Missions :", Mission.search_count([]), "| Incidents :", Incident.search_count([]),
      "| Utilisateurs :", Users.search_count([("login", "like", "@fleetiq.local")]))