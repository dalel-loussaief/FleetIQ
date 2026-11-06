from odoo import models, fields


class FleetVehicle(models.Model):
    _inherit = "fleet.vehicle"

    vehicle_ref = fields.Char(string="Référence Big Data", copy=False)

    _sql_constraints = [
        ("vehicle_ref_unique", "unique(vehicle_ref)",
         "La référence véhicule doit être unique."),
    ]


class FleetMission(models.Model):
    _name = "fleet.mission"
    _description = "Mission"
    _order = "planned_start desc"

    name = fields.Char(required=True)
    vehicle_id = fields.Many2one("fleet.vehicle", required=True)
    driver_id = fields.Many2one("res.partner", string="Conducteur")
    origin = fields.Char(string="Départ")
    destination = fields.Char()
    planned_start = fields.Datetime()
    planned_end = fields.Datetime()
    actual_start = fields.Datetime()
    actual_end = fields.Datetime()
    state = fields.Selection([
        ("planned", "Planifiée"), ("ongoing", "En cours"),
        ("done", "Terminée"), ("cancelled", "Annulée"),
        ("late", "En retard")], default="planned", required=True)
    incident_ids = fields.One2many("fleet.incident", "mission_id")


class FleetIncident(models.Model):
    _name = "fleet.incident"
    _description = "Incident"
    _order = "date desc"

    name = fields.Char(required=True)
    mission_id = fields.Many2one("fleet.mission")
    vehicle_id = fields.Many2one("fleet.vehicle")
    date = fields.Datetime(default=fields.Datetime.now)
    type = fields.Selection([
        ("delay", "Retard"), ("breakdown", "Panne"),
        ("accident", "Accident"), ("other", "Autre")], default="delay")
    description = fields.Text()
