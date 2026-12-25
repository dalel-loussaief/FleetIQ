"""FleetIQ — Module socle métier : référence Big Data, missions et incidents.

Rôle dans l'architecture (à retenir pour la soutenance) :
    Ce module pose les fondations de l'ERP sans toucher aux modules standards
    ``fleet`` et ``maintenance`` d'Odoo. Il apporte trois éléments essentiels :

    1. ``vehicle_ref`` sur ``fleet.vehicle`` : la CLÉ DE JOINTURE entre Odoo
       (PostgreSQL) et la plateforme Big Data (Kafka / MongoDB). Format attendu :
       ``VEH-001``, ``VEH-002``, ... Le connecteur FastAPI et le simulateur GPS
       utilisent exactement cette référence pour retrouver un véhicule.
    2. ``fleet.mission`` : le cycle de vie d'une mission de transport, qui pilote
       ensuite le statut opérationnel du véhicule et la facturation (étendus dans
       ``fleet_equipment``).
    3. ``fleet.incident`` : la traçabilité des anomalies terrain (retard, panne,
       accident), alimentée ensuite par le tableau de bord et le chatbot.

Le module ``fleet_equipment`` vient ensuite enrichir ces objets par héritage
(``_inherit``) : c'est une extension, jamais une modification du standard.
"""

from odoo import models, fields


class FleetVehicle(models.Model):
    """Extension du véhicule standard : ajout de la référence Big Data.

    Pourquoi ``copy=False`` ?
        Lorsqu'on duplique une fiche véhicule dans Odoo (bouton « Dupliquer »),
        on ne doit PAS recopier ``vehicle_ref`` : deux véhicules distincts ne
        peuvent pas partager la même clé dans Kafka/MongoDB (constraint unique).

    Pourquoi une contrainte SQL ``unique`` ?
        La référence sert de clé primaire logique dans la chaîne Big Data. Sans
        unicité au niveau PostgreSQL, les positions GPS seraient ambiguës côté
        connecteur (un ``vehicle_id`` pourrait correspondre à plusieurs fiches).
    """

    _inherit = "fleet.vehicle"

    # Clé de corrélation Odoo <-> Kafka <-> MongoDB (ex. "VEH-001").
    vehicle_ref = fields.Char(string="Référence Big Data", copy=False)

    _sql_constraints = [
        ("vehicle_ref_unique", "unique(vehicle_ref)",
         "La référence véhicule doit être unique."),
    ]


class FleetMission(models.Model):
    """Mission de transport d'un véhicule, avec suivi temporel et état.

    Cycles de vie (état ``state``) :
        planned  -> ongoing -> done
                  -> late   (retard détecté / signalé)
                  -> cancelled

    Rôle dans le reste du projet :
        - ``fleet_equipment`` ajoute la facturation sur ce modèle (``_inherit``) ;
        - le champ calculé ``fleet.vehicle.operational_state`` consulte les
          missions ``ongoing`` et ``late`` pour savoir si un véhicule est occupé ;
        - le chatbot et le dashboard agrègent les missions par état.

    Tri par défaut : les missions les plus récentes (``planned_start desc``)
    apparaissent en tête des listes et du bloc « Dernières missions ».
    """

    _name = "fleet.mission"
    _description = "Mission"
    _order = "planned_start desc"

    # Identification de la mission (ex. "MIS-014").
    name = fields.Char(required=True)
    # Véhicule métier : le lien avec le Big Data passe par vehicle_ref.
    vehicle_id = fields.Many2one("fleet.vehicle", required=True)
    driver_id = fields.Many2one("res.partner", string="Conducteur")
    # Trajet : alimente directement le PDF de facture et le chatbot.
    origin = fields.Char(string="Départ")
    destination = fields.Char()
    # Dates prévues = base de la détection des retards et des statistiques.
    planned_start = fields.Datetime()
    planned_end = fields.Datetime()
    # Dates réelles = comparaison avec les dates prévues (suivi d'exécution).
    actual_start = fields.Datetime()
    actual_end = fields.Datetime()
    # État du workflow ; déclenche le recalcul du statut opérationnel véhicule.
    state = fields.Selection([
        ("planned", "Planifiée"), ("ongoing", "En cours"),
        ("done", "Terminée"), ("cancelled", "Annulée"),
        ("late", "En retard")], default="planned", required=True)
    # Incidents remontés pendant cette mission (relation 1:N).
    incident_ids = fields.One2many("fleet.incident", "mission_id")


class FleetIncident(models.Model):
    """Incident terrain rattaché à une mission et/ou à un véhicule.

    Les types servent aux compteurs du tableau de bord et aux réponses du
    chatbot : « Combien d'incidents ? », « pannes », « accidents ».
    Aucun modèle prédictif : il s'agit uniquement de saisie et de comptage.
    """

    _name = "fleet.incident"
    _description = "Incident"
    _order = "date desc"

    name = fields.Char(required=True)
    # Les deux liens sont optionnels : un incident peut être déclaré hors mission.
    mission_id = fields.Many2one("fleet.mission")
    vehicle_id = fields.Many2one("fleet.vehicle")
    date = fields.Datetime(default=fields.Datetime.now)
    type = fields.Selection([
        ("delay", "Retard"), ("breakdown", "Panne"),
        ("accident", "Accident"), ("other", "Autre")], default="delay")
    description = fields.Text()
