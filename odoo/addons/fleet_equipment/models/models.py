"""FleetIQ — Matériel / équipements, consommables, facturation et pilotage.

Rôle dans l'architecture (à retenir pour la soutenance) :
    Ce module est l'extension métier principale de l'ERP. Il complète
    ``fleet_mission`` par héritage (``_inherit``) SANS modifier les modules
    standards ``fleet`` et ``maintenance``. Il couvre :

    1. **Matériel** (``fleet.equipment``) : traceurs GPS, pneus, outils,
       identifiés par ``ref = EQ-xxx`` et affectés à un véhicule ``VEH-xxx``.
    2. **Consommables** (``fleet.consumable`` + ``fleet.consumable.move``) :
       catalogue, stock calculé, mouvements d'entrée/sortie rattachés à un
       véhicule, une mission ou une intervention de maintenance.
    3. **Règles métier sur les objets existants** : statut opérationnel du
       véhicule, coûts agrégés, facturation des missions (PDF QWeb).
    4. **Traçabilité Big Data** (``fleet.sync.log``) : journal des échanges
       Odoo ↔ Kafka/MongoDB avec ``event_id`` unique anti-doublons.
    5. **Pilotage** (``fleet.dashboard``) : KPI descriptifs pour le dashboard
       OWL et l'assistant (les routes JSON sont dans ``controllers.py``).

Choix d'ingénierie importants :
    - **Aucune donnée GPS brute dans PostgreSQL** : les positions restent dans
      MongoDB ; Odoo ne stocke que les références et les agrégats métier.
    - **Pas de Machine Learning** : tous les calculs sont déterministes
      (comparaisons de dates/seuils, sommes, comptages).
    - **Unicité des clés métier** : ``VEH-xxx``, ``EQ-xxx``, ``CONS-xxx``,
      ``FAC/AAAA/NNNN`` et ``event_id`` sont garanties par contraintes SQL.

Documentation détaillée : ``docs/conception_materiel_consommables.md``.
"""

from datetime import timedelta

from dateutil.relativedelta import relativedelta

from odoo import _, api, fields, models
from odoo.exceptions import ValidationError


# =====================================================================
# 1. CATÉGORIES ET MATÉRIEL / ÉQUIPEMENTS
# =====================================================================
class FleetEquipmentCategory(models.Model):
    """Catégorie fonctionnelle du matériel (ex. traceurs GPS, pneus).

    Le ``code`` unique (``CAT-GPS``, ``CAT-TIRE``) sert de libellé stable pour
    les échanges futurs avec la plateforme Big Data (topic ``equipment-events``
    proposé dans le cahier des charges).
    """

    _name = "fleet.equipment.category"
    _description = "Catégorie de matériel"
    _order = "name"

    name = fields.Char(string="Nom", required=True)
    code = fields.Char(string="Code", required=True, help="Ex. CAT-GPS, CAT-TIRE")
    description = fields.Text(string="Description")

    _sql_constraints = [
        ("equipment_category_code_unique", "unique(code)",
         "Le code catégorie doit être unique."),
    ]


class FleetEquipment(models.Model):
    """Matériel installé sur la flotte, identifié par ``ref = EQ-xxx``.

    Points clés :
        - ``ref`` est la clé de jointure avec le Big Data (contrainte unique,
          ``copy=False`` pour éviter les doublons à la duplication) ;
        - ``vehicle_id`` est l'affectation *courante* ; l'historique complet est
          porté par ``assignment_ids`` ;
        - ``next_inspection_date`` déclenche une alerte par simple comparaison
          de date (règle déterministe, aucune prédiction ML) ;
        - ``sync_log_ids`` permet d'ouvrir le journal d'échange depuis la fiche.
    """

    _name = "fleet.equipment"
    _description = "Matériel / équipement de flotte"
    _order = "ref"

    # Clé Big Data unique (ex. EQ-001) : ne jamais dupliquer lors d'une copie.
    ref = fields.Char(string="Référence matériel", required=True, copy=False,
                      help="Référence Big Data, ex. EQ-001")
    name = fields.Char(string="Désignation", required=True)
    category_id = fields.Many2one("fleet.equipment.category", string="Catégorie")
    serial_number = fields.Char(string="Numéro de série")
    # Affectation courante : lien vers le véhicule (lui-même lié à VEH-xxx).
    vehicle_id = fields.Many2one("fleet.vehicle", string="Véhicule affecté",
                                 help="Affectation courante (référence VEH-...)")
    # Barre d'état de la fiche : stock -> installed -> maintenance -> scrapped.
    state = fields.Selection([
        ("stock", "En stock"),
        ("installed", "Installé"),
        ("maintenance", "En maintenance"),
        ("scrapped", "Réformé"),
    ], string="État", default="stock", required=True)
    install_date = fields.Date(string="Date d'installation")
    install_odometer = fields.Float(string="Kilométrage à l'installation", digits=(16, 2))
    purchase_date = fields.Date(string="Date d'achat")
    # Alimente la KPI « Valeur d'achat matériel » du tableau de bord.
    purchase_cost = fields.Float(string="Coût d'achat", digits=(16, 2))
    supplier_id = fields.Many2one("res.partner", string="Fournisseur")
    # Rappel par règle simple (comparaison de date), sans prédiction.
    next_inspection_date = fields.Date(
        string="Prochaine inspection",
        help="Rappel par règle simple (comparaison de date), sans prédiction.")
    notes = fields.Text(string="Notes")

    # Relations 1:N : historique, consommations et journal de synchronisation.
    assignment_ids = fields.One2many("fleet.equipment.assignment", "equipment_id",
                                     string="Historique des affectations")
    consumable_move_ids = fields.One2many("fleet.consumable.move", "equipment_id",
                                          string="Consommations liées")
    sync_log_ids = fields.One2many("fleet.sync.log", "equipment_id",
                                   string="Journal de synchronisation")

    _sql_constraints = [
        ("equipment_ref_unique", "unique(ref)",
         "La référence matériel doit être unique."),
    ]


class FleetEquipmentAssignment(models.Model):
    """Historique des affectations d'un équipement aux véhicules (1:N).

    Une ligne sans ``end_date`` représente l'affectation en cours (``active``).
    Les kilométrages de début/fin donnent une traçabilité de pose/dépose sans
    recourir à une quelconque prédiction de durée de vie.
    """

    _name = "fleet.equipment.assignment"
    _description = "Historique d'affectation du matériel"
    _order = "start_date desc"

    equipment_id = fields.Many2one("fleet.equipment", string="Matériel", required=True)
    vehicle_id = fields.Many2one("fleet.vehicle", string="Véhicule", required=True)
    start_date = fields.Datetime(string="Date de début", default=fields.Datetime.now,
                                 required=True)
    end_date = fields.Datetime(string="Date de fin")
    odometer_start = fields.Float(string="Kilométrage départ", digits=(16, 2))
    odometer_end = fields.Float(string="Kilométrage fin", digits=(16, 2))
    reason = fields.Char(string="Motif")
    # Champ calculé et stocké : « affectation encore ouverte » <=> pas de date de fin.
    active = fields.Boolean(string="En cours", compute="_compute_active", store=True)

    @api.depends("end_date")
    def _compute_active(self):
        """Calcule ``active`` : True tant que ``end_date`` n'est pas renseignée.

        Stocké en base pour permettre des filtres/compteurs rapides dans les vues
        et les domaines Odoo.
        """
        for rec in self:
            rec.active = not bool(rec.end_date)

    @api.constrains("start_date", "end_date")
    def _check_dates(self):
        """Garde-fou métier : une affectation ne peut pas se terminer avant de commencer."""
        for rec in self:
            if rec.end_date and rec.start_date and rec.end_date < rec.start_date:
                raise ValidationError(
                    _("La date de fin d'affectation ne peut pas précéder la date de début."))


# =====================================================================
# 2. CONSOMMABLES ET MOUVEMENTS DE STOCK
# =====================================================================
class FleetConsumable(models.Model):
    """Catalogue des matières/consommables, identifiés par ``ref = CONS-xxx``.

    Le stock n'est PAS saisi manuellement : il est dérivé des mouvements
    (``stock_qty = Σ entrées − Σ sorties``). Le seuil ``min_stock`` déclenche
    une alerte visuelle (liste en rouge) et une KPI « Alertes stock », par simple
    comparaison : aucune prévision de consommation (pas de ML).
    """

    _name = "fleet.consumable"
    _description = "Matière / consommable"
    _order = "ref"

    # Clé Big Data unique (ex. CONS-001).
    ref = fields.Char(string="Référence", required=True, copy=False,
                      help="Référence Big Data, ex. CONS-001")
    name = fields.Char(string="Désignation", required=True)
    category = fields.Selection([
        ("fuel", "Carburant"),
        ("oil", "Huile / lubrifiant"),
        ("tire", "Pneu"),
        ("part", "Pièce"),
        ("tool", "Outil"),
        ("other", "Autre"),
    ], string="Catégorie", default="other", required=True)
    uom = fields.Selection([
        ("l", "Litre"),
        ("piece", "Pièce"),
        ("kg", "Kilogramme"),
        ("hour", "Heure"),
    ], string="Unité", default="piece", required=True)
    # Prix de référence repris automatiquement dans un nouveau mouvement.
    unit_cost = fields.Float(string="Coût unitaire", digits=(16, 2))
    # Seuil d'alerte : règle simple stock_qty < min_stock.
    min_stock = fields.Float(string="Stock minimum", digits=(16, 2))
    # Calculé + stocké : recalculé automatiquement à chaque mouvement.
    stock_qty = fields.Float(string="Stock disponible", digits=(16, 2),
                             compute="_compute_stock_qty", store=True)
    supplier_id = fields.Many2one("res.partner", string="Fournisseur")
    active = fields.Boolean(string="Actif", default=True)
    move_ids = fields.One2many("fleet.consumable.move", "consumable_id",
                               string="Mouvements")

    @api.depends("move_ids.quantity", "move_ids.move_type")
    def _compute_stock_qty(self):
        """Recalcule le stock disponible à partir des mouvements.

        Formule : ``Σ(quantité des entrées) − Σ(quantité des sorties)``.
        Le dépendance porte sur ``quantity`` et ``move_type`` : toute création,
        modification ou suppression d'un mouvement déclenche le recalcul.
        Le stock peut devenir négatif : l'alerte est affichée mais l'opération
        n'est pas bloquée (reprise d'historiques).
        """
        for rec in self:
            qty = 0.0
            for move in rec.move_ids:
                qty += move.quantity if move.move_type == "in" else -move.quantity
            rec.stock_qty = qty

    _sql_constraints = [
        ("consumable_ref_unique", "unique(ref)",
         "La référence consommable doit être unique."),
    ]


class FleetConsumableMove(models.Model):
    """Mouvement de stock (entrée ou sortie) d'un consommable.

    C'est le **fait comptable** qui alimente à la fois :
        - le stock du catalogue (``fleet.consumable.stock_qty``),
        - les coûts par véhicule, mission et intervention de maintenance,
        - les séries mensuelles de coûts du tableau de bord,
        - les réponses du chatbot sur les dépenses.

    Un même mouvement peut être rattaché à plusieurs objets métier (véhicule,
    matériel, mission, maintenance) afin d'éviter toute double saisie.
    """

    _name = "fleet.consumable.move"
    _description = "Mouvement de consommable"
    _order = "date desc, id desc"

    name = fields.Char(string="Libellé", compute="_compute_name", store=True)
    consumable_id = fields.Many2one("fleet.consumable", string="Consommable",
                                    required=True)
    # "in" = réapprovisionnement (+), "out" = consommation (−).
    move_type = fields.Selection([
        ("in", "Entrée"),
        ("out", "Sortie"),
    ], string="Type de mouvement", default="out", required=True)
    quantity = fields.Float(string="Quantité", digits=(16, 2), default=1.0,
                            required=True)
    unit_cost = fields.Float(string="Coût unitaire", digits=(16, 2))
    # Calculé : quantity * unit_cost ; sommé dans les KPI de coûts.
    total_cost = fields.Float(string="Coût total", digits=(16, 2),
                              compute="_compute_total_cost", store=True)
    date = fields.Datetime(string="Date", default=fields.Datetime.now, required=True)
    # Rattachements optionnels : permettent d'imputer le coût au bon objet.
    vehicle_id = fields.Many2one("fleet.vehicle", string="Véhicule")
    equipment_id = fields.Many2one("fleet.equipment", string="Matériel")
    maintenance_id = fields.Many2one("maintenance.request", string="Intervention")
    mission_id = fields.Many2one("fleet.mission", string="Mission")
    partner_id = fields.Many2one("res.partner", string="Fournisseur")
    reference = fields.Char(string="Pièce justificative")
    notes = fields.Text(string="Notes")
    sync_log_ids = fields.One2many("fleet.sync.log", "move_id",
                                   string="Journal de synchronisation")

    @api.depends("consumable_id.ref", "consumable_id.name", "date")
    def _compute_name(self):
        """Construit un libellé lisible : ``REF — AAAA-MM-JJ`` (ex. CONS-001 — 2026-10-16)."""
        for rec in self:
            label = rec.consumable_id.ref or rec.consumable_id.name or _("Mouvement")
            day = rec.date.date() if rec.date else fields.Date.today()
            rec.name = f"{label} — {day}"

    @api.depends("quantity", "unit_cost")
    def _compute_total_cost(self):
        """Calcule le coût total du mouvement : quantité × coût unitaire.

        Stocké en base pour permettre des agrégations rapides (``mapped``, ``sum``).
        """
        for rec in self:
            rec.total_cost = rec.quantity * rec.unit_cost

    @api.onchange("consumable_id")
    def _onchange_consumable_id(self):
        """Pré-remplit le coût unitaire depuis le catalogue lors de la saisie UI."""
        for rec in self:
            if rec.consumable_id:
                rec.unit_cost = rec.consumable_id.unit_cost

    @api.constrains("quantity")
    def _check_quantity(self):
        """Interdit les quantités nulles ou négatives (le sens est porté par move_type)."""
        for rec in self:
            if rec.quantity <= 0:
                raise ValidationError(_("La quantité d'un mouvement doit être positive."))


# =====================================================================
# 3. JOURNAL DE SYNCHRONISATION ODOO <-> BIG DATA
# =====================================================================
class FleetSyncLog(models.Model):
    """Journal d'audit des échanges entre l'ERP et la plateforme Big Data.

    Rôle pour la soutenance : c'est la preuve de **traçabilité** du lien Big Data.
    Chaque tentative conserve le sens, la ressource, la référence métier, le
    statut (``pending/sent/ack/error``), la date, le nombre de tentatives et la
    charge utile JSON. ``event_id`` unique assure l'idempotence / anti-doublons,
    exactement comme ``event_id`` dans les collections MongoDB.

    Ce journal est affiché en temps réel par le composant OWL ``FleetSyncCenter``
    et agrégé dans le dashboard / le chatbot.
    """

    _name = "fleet.sync.log"
    _description = "Journal de synchronisation Odoo / Big Data"
    _order = "sent_at desc, id desc"
    _rec_name = "record_ref"

    direction = fields.Selection([
        ("out", "Odoo → Big Data"),
        ("in", "Big Data → Odoo"),
    ], string="Sens", default="out", required=True)
    resource_type = fields.Selection([
        ("vehicle", "Véhicule"),
        ("equipment", "Matériel"),
        ("consumable", "Consommable"),
        ("statistics", "Statistiques"),
    ], string="Ressource", default="vehicle", required=True)
    record_ref = fields.Char(string="Référence enregistrement", required=True)
    # Identifiant unique (Kafka / API) : garantit qu'un événement n'est pas traité 2 fois.
    event_id = fields.Char(string="Identifiant événement", copy=False,
                           help="Identifiant unique Kafka, ex. evt-10001")
    status = fields.Selection([
        ("pending", "En attente"),
        ("sent", "Envoyé"),
        ("error", "Erreur"),
        ("ack", "Confirmé"),
    ], string="Statut", default="pending", required=True)
    sent_at = fields.Datetime(string="Date d'envoi")
    error_message = fields.Text(string="Message d'erreur")
    retry_count = fields.Integer(string="Nombre de tentatives", default=0)
    payload = fields.Text(string="Données transmises (JSON)")

    # Liens vers les objets métier : ouvre le journal depuis une fiche.
    vehicle_id = fields.Many2one("fleet.vehicle", string="Véhicule")
    equipment_id = fields.Many2one("fleet.equipment", string="Matériel")
    consumable_id = fields.Many2one("fleet.consumable", string="Consommable")
    move_id = fields.Many2one("fleet.consumable.move", string="Mouvement")

    _sql_constraints = [
        ("sync_event_id_unique", "unique(event_id)",
         "Cet identifiant d'événement a déjà été synchronisé."),
    ]


# =====================================================================
# 4. EXTENSIONS DES MODÈLES ODOO STANDARDS (_inherit)
# =====================================================================
class FleetVehicleExtended(models.Model):
    """Enrichit ``fleet.vehicle`` du statut opérationnel et des agrégats métier.

    Le statut opérationnel est une **règle de priorité déterministe** :
        ``immobilized`` > ``on_mission`` > ``available``.

    Il est recalculé explicitement depuis ``fleet.mission.create/write/unlink``
    car une mission peut changer l'état d'un véhicule sans que le champ
    ``immobilized`` du véhicule ne change. Le champ est stocké pour servir de
    filtre rapide dans les vues, le dashboard et le chatbot.
    """

    _inherit = "fleet.vehicle"

    # Statut calculé + stocké, alimenté par _compute_operational_state.
    operational_state = fields.Selection([
        ("available", "Disponible"),
        ("on_mission", "En mission"),
        ("immobilized", "Immobilisé"),
    ], string="Statut opérationnel", compute="_compute_operational_state", store=True)
    # Drapeau manuel (panne / maintenance) : prioritaire sur toute mission.
    immobilized = fields.Boolean(string="Immobilisé", default=False,
                                 help="Panne ou maintenance en cours")
    equipment_ids = fields.One2many("fleet.equipment", "vehicle_id",
                                    string="Matériels installés")
    consumable_move_ids = fields.One2many("fleet.consumable.move", "vehicle_id",
                                          string="Consommations")
    sync_log_ids = fields.One2many("fleet.sync.log", "vehicle_id",
                                   string="Journal de synchronisation")
    equipment_count = fields.Integer(string="Nombre de matériels",
                                     compute="_compute_equipment_count")
    consumable_cost_total = fields.Float(string="Coût consommables", digits=(16, 2),
                                         compute="_compute_consumable_cost_total")

    @api.depends("immobilized")
    def _compute_operational_state(self):
        """Détermine le statut opérationnel du véhicule (priorité immobilisé).

        1. Si ``immobilized`` est vrai -> ``immobilized`` (arrêt immédiat).
        2. Sinon, on cherche au moins une mission active (``ongoing`` ou ``late``)
           pour ce véhicule -> ``on_mission``.
        3. Sinon -> ``available``.

        La recherche utilise ``limit=1`` : seul l'existence d'une mission active
        importe, pas leur nombre. Cette méthode est aussi appelée manuellement
        depuis les événements de mission (create/write/unlink).
        """
        Mission = self.env["fleet.mission"]
        for rec in self:
            if rec.immobilized:
                rec.operational_state = "immobilized"
                continue
            active = Mission.search_count([
                ("vehicle_id", "=", rec.id),
                ("state", "in", ["ongoing", "late"]),
            ], limit=1)
            rec.operational_state = "on_mission" if active else "available"

    @api.depends("equipment_ids")
    def _compute_equipment_count(self):
        """Compte les équipements actuellement affectés au véhicule."""
        for rec in self:
            rec.equipment_count = len(rec.equipment_ids)

    @api.depends("consumable_move_ids.total_cost", "consumable_move_ids.move_type")
    def _compute_consumable_cost_total(self):
        """Somme le coût des **sorties** de consommables imputées au véhicule."""
        for rec in self:
            rec.consumable_cost_total = sum(
                move.total_cost for move in rec.consumable_move_ids
                if move.move_type == "out")


class MaintenanceRequestExtended(models.Model):
    """Ajoute le matériel Fleet et le coût des pièces/consommables d'une intervention.

    Attention au piège Odoo : ``maintenance.request`` possède déjà un champ
    standard ``equipment_id`` (objet ``maintenance.equipment``). Le matériel de
    notre extension vit donc dans ``fleet_equipment_id`` pour éviter tout conflit.
    """

    _inherit = "maintenance.request"

    fleet_equipment_id = fields.Many2one("fleet.equipment", string="Matériel Fleet")
    consumable_move_ids = fields.One2many("fleet.consumable.move", "maintenance_id",
                                          string="Consommables utilisés")
    consumable_cost_total = fields.Float(string="Coût consommables", digits=(16, 2),
                                         compute="_compute_consumable_cost_total")

    @api.depends("consumable_move_ids.total_cost")
    def _compute_consumable_cost_total(self):
        """Agrège le coût total des consommables utilisés pendant l'intervention."""
        for rec in self:
            rec.consumable_cost_total = sum(rec.consumable_move_ids.mapped("total_cost"))


class FleetMissionExtended(models.Model):
    """Extension de ``fleet.mission`` : consommations, facturation et cohérence d'état.

    Trois responsabilités :
        1. Imputer les consommables d'une mission (``consumable_move_ids``).
        2. Calculer et valider une facture (HT / TVA / TTC) avec numéro unique.
        3. Recalculer le statut opérationnel des véhicules à chaque changement
           de mission (create / write / unlink).
    """

    _inherit = "fleet.mission"

    consumable_move_ids = fields.One2many("fleet.consumable.move", "mission_id",
                                          string="Consommations de la mission")

    # ------------------------------------------------------------- facturation
    client_id = fields.Many2one("res.partner", string="Client")
    company_id = fields.Many2one("res.company", string="Société",
                                 default=lambda self: self.env.company)
    currency_id = fields.Many2one("res.currency", string="Devise",
                                  default=lambda self: self.env.company.currency_id)
    invoice_ref = fields.Char(string="N° facture", copy=False)
    invoice_date = fields.Date(string="Date facture",
                               default=fields.Date.context_today)
    invoice_state = fields.Selection([
        ("draft", "Brouillon"),
        ("validated", "Validée"),
    ], string="État facture", default="draft", required=True)
    distance_km = fields.Float(string="Distance (km)", digits=(16, 2))
    unit_price = fields.Monetary(string="Prix au km", currency_field="currency_id")
    amount_untaxed = fields.Monetary(string="Montant HT", currency_field="currency_id",
                                     compute="_compute_amount_untaxed",
                                     store=True, readonly=False)
    tax_rate = fields.Float(string="TVA (%)", default=19.0)
    amount_tax = fields.Monetary(string="TVA", currency_field="currency_id",
                                 compute="_compute_amount_tax_total", store=True)
    amount_total = fields.Monetary(string="Total TTC", currency_field="currency_id",
                                   compute="_compute_amount_tax_total", store=True)

    _sql_constraints = [
        ("mission_invoice_ref_unique", "unique(invoice_ref)",
         "La référence de facture doit être unique."),
    ]

    @api.depends("distance_km", "unit_price")
    def _compute_amount_untaxed(self):
        """Calcule le montant HT : distance (km) × prix au km.

        ``readonly=False`` sur le champ : l'utilisateur peut ajuster manuellement
        le HT (ex. forfait ou remise) ; dans ce cas la valeur n'est pas écrasée
        tant que ``distance_km`` ou ``unit_price`` ne changent pas.
        """
        for mission in self:
            if mission.distance_km and mission.unit_price:
                mission.amount_untaxed = mission.distance_km * mission.unit_price
            else:
                mission.amount_untaxed = mission.amount_untaxed or 0.0

    @api.depends("amount_untaxed", "tax_rate")
    def _compute_amount_tax_total(self):
        """Calcule TVA et total TTC à partir du HT et du taux de TVA (19 % par défaut)."""
        for mission in self:
            mission.amount_tax = mission.amount_untaxed * (mission.tax_rate or 0.0) / 100.0
            mission.amount_total = mission.amount_untaxed + mission.amount_tax

    def action_generate_invoice(self):
        """Attribue un numéro ``FAC/AAAA/NNNN`` et valide la facture de la mission.

        Idempotent : une mission déjà numérotée garde son numéro et sa date.
        La séquence ``fleet.mission.invoice`` (``data/sequence.xml``) est alignée
        sur la plus grande référence existante pour éviter les doublons.
        Cette méthode est appelée aussi bien par le bouton UI que par le
        mécanisme d'impression QWeb (voir ``IrActionsReport`` plus bas).
        """
        today = fields.Date.context_today(self)
        for mission in self:
            values = {}
            if not mission.invoice_ref:
                values["invoice_ref"] = (
                    self.env["ir.sequence"].next_by_code("fleet.mission.invoice")
                    or "/")
            if not mission.invoice_date:
                values["invoice_date"] = today
            if mission.invoice_state != "validated":
                values["invoice_state"] = "validated"
            if values:
                mission.write(values)
        return True

    def action_print_invoice(self):
        """Bouton « Facturer & imprimer » : numérote, valide puis lance le PDF QWeb."""
        self.action_generate_invoice()
        report = self.env.ref("fleet_equipment.action_report_mission_invoice")
        return report.report_action(self)

    def _vehicles_to_recompute(self):
        """Retourne les véhicules impactés par un changement sur ces missions."""
        return self.mapped("vehicle_id")

    @api.model_create_multi
    def create(self, vals_list):
        """Après création d'une mission, recalcule le statut des véhicules concernés."""
        missions = super().create(vals_list)
        missions._vehicles_to_recompute()._compute_operational_state()
        return missions

    def write(self, vals):
        """Recalcule le statut opérationnel si l'état ou le véhicule change.

        On garde les véhicules *avant* et *après* écriture (``vehicles | ...``)
        pour couvrir le cas d'une mission réaffectée d'un véhicule à un autre :
        l'ancien véhicule peut redevenir disponible et le nouveau devenir occupé.
        """
        vehicles = self._vehicles_to_recompute()
        res = super().write(vals)
        if "state" in vals or "vehicle_id" in vals:
            (vehicles | self._vehicles_to_recompute())._compute_operational_state()
        return res

    def unlink(self):
        """Après suppression, recalcule le statut des véhicules encore existants."""
        vehicles = self._vehicles_to_recompute()
        res = super().unlink()
        vehicles.exists()._compute_operational_state()
        return res


# =====================================================================
# 5. TABLEAU DE BORD (KPI DESCRIPTIFS) — API DU DASHBOARD OWL
# =====================================================================
class FleetDashboard(models.Model):
    """Indicateurs métier calculés à la lecture, sans prédiction.

    Deux façons de consommer ces indicateurs :
        - les champs calculés ``_compute_kpis`` (fiche Odoo classique) ;
        - ``get_dashboard_data(months)`` : une seule méthode ``@api.model``
          qui renvoie un dictionnaire complet (KPI + séries + missions récentes)
          consommé par le composant OWL ``FleetDashboard`` via ``orm.call``.

    Important : les compteurs liés au Big Data (événements GPS, latence, débit)
    ne sont PAS dupliqués ici ; ils viennent du connecteur FastAPI / MongoDB.
    """

    _name = "fleet.dashboard"
    _description = "Tableau de bord FleetIQ (indicateurs descriptifs)"
    _rec_name = "name"

    name = fields.Char(string="Nom", default="Tableau de bord FleetIQ", required=True)
    currency_id = fields.Many2one("res.currency", string="Devise",
                                  default=lambda self: self.env.company.currency_id)
    vehicle_total = fields.Integer(string="Véhicules", compute="_compute_kpis")
    vehicle_available = fields.Integer(string="Disponibles", compute="_compute_kpis")
    vehicle_on_mission = fields.Integer(string="En mission", compute="_compute_kpis")
    vehicle_immobilized = fields.Integer(string="Immobilisés", compute="_compute_kpis")
    mission_total = fields.Integer(string="Missions (total)", compute="_compute_kpis")
    mission_active = fields.Integer(string="Missions en cours", compute="_compute_kpis")
    mission_done = fields.Integer(string="Missions terminées", compute="_compute_kpis")
    mission_late = fields.Integer(string="Missions en retard", compute="_compute_kpis")
    mission_revenue_total = fields.Monetary(string="CA missions facturé",
                                            currency_field="currency_id",
                                            compute="_compute_kpis")
    invoice_draft_count = fields.Integer(string="Missions à facturer",
                                         compute="_compute_kpis")
    invoice_validated_count = fields.Integer(string="Factures validées",
                                             compute="_compute_kpis")
    incident_total = fields.Integer(string="Incidents", compute="_compute_kpis")
    equipment_total = fields.Integer(string="Matériels", compute="_compute_kpis")
    equipment_installed = fields.Integer(string="Matériels installés", compute="_compute_kpis")
    equipment_in_stock = fields.Integer(string="Matériels en stock", compute="_compute_kpis")
    equipment_purchase_total = fields.Float(string="Valeur d'achat matériel",
                                            digits=(16, 2), compute="_compute_kpis")
    consumable_low_stock_count = fields.Integer(string="Articles sous le seuil",
                                                compute="_compute_kpis")
    consumable_stock_value = fields.Float(string="Valeur du stock", digits=(16, 2),
                                          compute="_compute_kpis")
    consumable_month_cost = fields.Float(string="Coût consommables (30 j)", digits=(16, 2),
                                         compute="_compute_kpis")
    consumable_cost_total = fields.Float(string="Coût consommables (total)",
                                         digits=(16, 2), compute="_compute_kpis")
    sync_pending_count = fields.Integer(string="Échanges en attente", compute="_compute_kpis")
    sync_sent_count = fields.Integer(string="Échanges envoyés", compute="_compute_kpis")
    sync_ack_count = fields.Integer(string="Échanges confirmés", compute="_compute_kpis")
    sync_error_count = fields.Integer(string="Échanges en erreur", compute="_compute_kpis")

    def _compute_kpis(self):
        """Calcule tous les champs KPI de la fiche Odoo (compteurs et sommes).

        Les requêtes communes (mouvements des 30 derniers jours, équipements,
        consommables actifs) sont chargées une seule fois avant la boucle pour
        limiter les accès à la base. Aucune donnée GPS brute n'est lue ici.
        """
        Vehicle = self.env["fleet.vehicle"]
        Mission = self.env["fleet.mission"]
        Incident = self.env["fleet.incident"]
        Equipment = self.env["fleet.equipment"]
        Consumable = self.env["fleet.consumable"]
        Move = self.env["fleet.consumable.move"]
        Sync = self.env["fleet.sync.log"]

        since = fields.Datetime.now() - timedelta(days=30)
        month_moves = Move.search([
            ("move_type", "=", "out"),
            ("date", ">=", fields.Datetime.to_string(since)),
        ])
        all_out_moves = Move.search([("move_type", "=", "out")])
        equipment = Equipment.search([])
        consumables = Consumable.search([("active", "=", True)])

        for rec in self:
            rec.vehicle_total = Vehicle.search_count([])
            rec.vehicle_available = Vehicle.search_count(
                [("operational_state", "=", "available")])
            rec.vehicle_on_mission = Vehicle.search_count(
                [("operational_state", "=", "on_mission")])
            rec.vehicle_immobilized = Vehicle.search_count(
                [("operational_state", "=", "immobilized")])
            rec.mission_total = Mission.search_count([])
            rec.mission_active = Mission.search_count(
                [("state", "in", ["ongoing", "late"])])
            rec.mission_done = Mission.search_count([("state", "=", "done")])
            rec.mission_late = Mission.search_count([("state", "=", "late")])
            rec.mission_revenue_total = sum(
                Mission.search([("invoice_state", "=", "validated")]).mapped("amount_total"))
            rec.invoice_draft_count = Mission.search_count(
                [("invoice_state", "=", "draft")])
            rec.invoice_validated_count = Mission.search_count(
                [("invoice_state", "=", "validated")])
            rec.incident_total = Incident.search_count([])
            rec.equipment_total = Equipment.search_count([])
            rec.equipment_installed = Equipment.search_count([("state", "=", "installed")])
            rec.equipment_in_stock = Equipment.search_count([("state", "=", "stock")])
            rec.equipment_purchase_total = sum(equipment.mapped("purchase_cost"))
            rec.consumable_low_stock_count = sum(
                1 for item in consumables if item.stock_qty < item.min_stock)
            rec.consumable_stock_value = sum(
                item.stock_qty * item.unit_cost for item in consumables)
            rec.consumable_month_cost = sum(month_moves.mapped("total_cost"))
            rec.consumable_cost_total = sum(all_out_moves.mapped("total_cost"))
            rec.sync_pending_count = Sync.search_count([("status", "=", "pending")])
            rec.sync_sent_count = Sync.search_count([("status", "=", "sent")])
            rec.sync_ack_count = Sync.search_count([("status", "=", "ack")])
            rec.sync_error_count = Sync.search_count([("status", "=", "error")])

    # ------------------------------------------------------ API graphiques
    @api.model
    def get_dashboard_data(self, months=6):
        """API JSON du tableau de bord OWL : KPI + séries + missions récentes.

        Paramètre :
            months (int) : nombre de mois d'historique, borné entre 1 et 12
                           (défaut 6). Valeur invalidée -> repli sur 6.

        Retour (dict) :
            ``currency``, ``period_months``, ``vehicles`` (options de filtre),
            ``kpis`` (liste de 7 cartes : valeur, format, icône, tonalité, aide),
            ``charts`` (répartitions par état + séries mensuelles coûts/CA + top 5),
            ``recent_missions`` (8 dernières missions avec référence Big Data).

        Pourquoi cette méthode est importante en soutenance :
            elle montre que l'ERP expose une **API de lecture agrégée** au
            frontend Odoo, au lieu de laisser le navigateur interroger chaque
            modèle un par un. Tout est strictement descriptif (aucun ML).
        """
        try:
            months = max(1, min(int(months or 6), 12))
        except (TypeError, ValueError):
            months = 6
        Vehicle = self.env["fleet.vehicle"]
        Mission = self.env["fleet.mission"]
        Incident = self.env["fleet.incident"]
        Equipment = self.env["fleet.equipment"]
        Consumable = self.env["fleet.consumable"]
        Move = self.env["fleet.consumable.move"]
        Sync = self.env["fleet.sync.log"]

        today = fields.Date.context_today(self)
        month_starts = [
            today.replace(day=1) - relativedelta(months=offset)
            for offset in range(months - 1, -1, -1)
        ]
        month_labels = [day.strftime("%m/%Y") for day in month_starts]
        cost_by_month = {day.strftime("%Y-%m"): 0.0 for day in month_starts}
        revenue_by_month = {day.strftime("%Y-%m"): 0.0 for day in month_starts}

        period_start = fields.Datetime.to_string(
            fields.Datetime.to_datetime(month_starts[0]))
        out_moves = Move.search([
            ("move_type", "=", "out"),
            ("date", ">=", period_start),
        ])
        for move in out_moves:
            key = move.date.strftime("%Y-%m") if move.date else False
            if key in cost_by_month:
                cost_by_month[key] += move.total_cost

        invoiced = Mission.search([
            ("invoice_state", "=", "validated"),
            ("invoice_date", ">=", month_starts[0]),
        ])
        for mission in invoiced:
            if mission.invoice_date:
                key = mission.invoice_date.strftime("%Y-%m")
                if key in revenue_by_month:
                    revenue_by_month[key] += mission.amount_total

        # ---- comptages par état
        fleet_keys = ["available", "on_mission", "immobilized"]
        fleet_values = [Vehicle.search_count([("operational_state", "=", key)])
                        for key in fleet_keys]

        mission_keys = ["planned", "ongoing", "late", "done", "cancelled"]
        mission_labels = dict(Mission._fields["state"].selection)
        mission_values = [Mission.search_count([("state", "=", key)])
                          for key in mission_keys]

        incident_keys = ["delay", "breakdown", "accident", "other"]
        incident_labels = dict(Incident._fields["type"].selection)
        incident_values = [Incident.search_count([("type", "=", key)])
                           for key in incident_keys]

        equipment_keys = ["stock", "installed", "maintenance", "scrapped"]
        equipment_labels = dict(Equipment._fields["state"].selection)
        equipment_values = [Equipment.search_count([("state", "=", key)])
                            for key in equipment_keys]

        sync_keys = ["pending", "sent", "ack", "error"]
        sync_labels = dict(Sync._fields["status"].selection)
        sync_values = [Sync.search_count([("status", "=", key)])
                       for key in sync_keys]

        # ---- top 5 véhicules par coût de consommables
        vehicle_costs = {}
        for move in Move.search([("move_type", "=", "out"),
                                 ("vehicle_id", "!=", False)]):
            vehicle_costs[move.vehicle_id] = (
                vehicle_costs.get(move.vehicle_id, 0.0) + move.total_cost)
        top_vehicles = sorted(vehicle_costs.items(), key=lambda item: item[1],
                              reverse=True)[:5]

        # ---- dernières missions
        recent = Mission.search([], order="planned_start desc", limit=8)
        recent_missions = []
        for mission in recent:
            recent_missions.append({
                "id": mission.id,
                "name": mission.name,
                "vehicle": mission.vehicle_id.display_name or "",
                "vehicle_id": mission.vehicle_id.id or False,
                "vehicle_ref": mission.vehicle_id.vehicle_ref or "",
                "vehicle_plate": mission.vehicle_id.license_plate or "",
                "destination": mission.destination or "",
                "client": mission.client_id.display_name or "",
                "state_key": mission.state,
                "state_label": mission_labels.get(mission.state, mission.state),
                "amount": mission.amount_total,
            })

        currency = self.env.company.currency_id
        month_cost_values = [round(cost_by_month[d.strftime("%Y-%m")], 2)
                             for d in month_starts]
        month_revenue_values = [round(revenue_by_month[d.strftime("%Y-%m")], 2)
                                for d in month_starts]

        vehicle_total = sum(fleet_values)
        mission_total = sum(mission_values)
        revenue_total = round(sum(
            Mission.search([("invoice_state", "=", "validated")]).mapped("amount_total")), 2)
        invoiced_count = Mission.search_count([("invoice_state", "=", "validated")])
        pending_invoice = Mission.search_count([("invoice_state", "=", "draft")])
        low_stock = sum(1 for item in Consumable.search([("active", "=", True)])
                        if item.stock_qty < item.min_stock)
        stock_value = sum(
            item.stock_qty * item.unit_cost
            for item in Consumable.search([("active", "=", True)]))
        month_cost = month_cost_values[-1] if month_cost_values else 0.0

        kpis = [
            {"key": "vehicles", "label": _("Véhicules"), "value": vehicle_total,
             "format": "int", "icon": "fa-truck", "tone": "primary",
             "hint": _("%(a)s disponibles · %(b)s en mission") % {
                 "a": fleet_values[0], "b": fleet_values[1]}},
            {"key": "missions", "label": _("Missions"), "value": mission_total,
             "format": "int", "icon": "fa-road", "tone": "info",
             "hint": _("%(a)s en cours · %(b)s en retard") % {
                 "a": mission_values[1], "b": mission_values[2]}},
            {"key": "revenue", "label": _("CA facturé"), "value": revenue_total,
             "format": "money", "icon": "fa-line-chart", "tone": "success",
             "hint": _("%(a)s factures validées · %(b)s à facturer") % {
                 "a": invoiced_count, "b": pending_invoice}},
            {"key": "costs", "label": _("Coûts consommables"), "value": month_cost,
             "format": "money", "icon": "fa-cubes", "tone": "warning",
             "hint": _("Consommations du mois en cours")},
            {"key": "incidents", "label": _("Incidents"), "value": sum(incident_values),
             "format": "int", "icon": "fa-exclamation-triangle", "tone": "danger",
             "hint": _("%(a)s pannes · %(b)s accidents") % {
                 "a": incident_values[1], "b": incident_values[2]}},
            {"key": "low_stock", "label": _("Alertes stock"), "value": low_stock,
             "format": "int", "icon": "fa-archive", "tone": "warning",
             "hint": _("Valeur du stock : %s") % self._format_money(stock_value, currency)},
            {"key": "sync_errors", "label": _("Erreurs de synchro"), "value": sync_values[3],
             "format": "int", "icon": "fa-refresh", "tone": "danger",
             "hint": _("%(a)s en attente · %(b)s confirmées") % {
                 "a": sync_values[0], "b": sync_values[2]}},
        ]

        vehicles = Vehicle.search([("vehicle_ref", "!=", False)],
                                  order="vehicle_ref")
        vehicle_options = [{
            "ref": vehicle.vehicle_ref,
            "label": vehicle.vehicle_ref,
            "plate": vehicle.license_plate or vehicle.name or "",
            "state": vehicle.operational_state,
        } for vehicle in vehicles]

        return {
            "currency": currency.symbol or "",
            "period_months": months,
            "vehicles": vehicle_options,
            "kpis": kpis,
            "charts": {
                "fleet": {
                    "keys": fleet_keys,
                    "labels": [_("Disponibles"), _("En mission"), _("Immobilisés")],
                    "values": fleet_values,
                },
                "missions": {
                    "keys": mission_keys,
                    "labels": [mission_labels.get(key, key) for key in mission_keys],
                    "values": mission_values,
                },
                "incidents": {
                    "keys": incident_keys,
                    "labels": [incident_labels.get(key, key) for key in incident_keys],
                    "values": incident_values,
                },
                "equipment": {
                    "keys": equipment_keys,
                    "labels": [equipment_labels.get(key, key) for key in equipment_keys],
                    "values": equipment_values,
                },
                "sync": {
                    "keys": sync_keys,
                    "labels": [sync_labels.get(key, key) for key in sync_keys],
                    "values": sync_values,
                },
                "costs": {
                    "labels": month_labels,
                    "values": month_cost_values,
                },
                "revenue": {
                    "labels": month_labels,
                    "values": month_revenue_values,
                },
                "top_vehicles": {
                    "labels": [vehicle.name for vehicle, _cost in top_vehicles],
                    "values": [round(cost, 2) for _vehicle, cost in top_vehicles],
                },
            },
            "recent_missions": recent_missions,
        }

    @api.model
    def _format_money(self, value, currency):
        """Formate un montant selon la devise pour les textes d'aide des KPI."""
        try:
            from odoo.tools.misc import formatLang
            return formatLang(self.env, value, currency_obj=currency)
        except Exception:  # pragma: no cover - garde-fou d'affichage
            return ("%.2f %s" % (value or 0.0, currency.symbol or "")).strip()

    def action_refresh(self):
        """Bouton « Rafraîchir les indicateurs » : invalide le cache et rouvre la fiche."""
        self.invalidate_recordset()
        return {
            "type": "ir.actions.act_window",
            "res_model": "fleet.dashboard",
            "res_id": self.id,
            "view_mode": "form",
            "target": "current",
        }


# =====================================================================
# 6. GARDE-FOU SUR L'IMPRESSION DES FACTURES (QWEB)
# =====================================================================
class IrActionsReport(models.Model):
    """Garantit qu'aucune facture de mission ne soit imprimée sans numéro.

    Problème résolu : un utilisateur peut lancer « Imprimer → Facture de mission »
    sans passer par le bouton « Facturer & imprimer ». En surchargeant les points
    d'entrée du moteur de rapport (``report_action``, ``_render_qweb_pdf``,
    ``_render_qweb_html``), on numérote et valide systématiquement la mission
    avant le rendu QWeb. Le PDF contient donc toujours ``FAC/AAAA/NNNN``.
    """

    _inherit = "ir.actions.report"

    def _ensure_mission_invoice_number(self, report_ref, res_ids):
        """Vérifie le rapport ciblé puis appelle ``action_generate_invoice``.

        Accepte ``report_ref`` sous forme de chaîne ou d'enregistrement, et
        ``res_ids`` sous forme de recordset ou de liste d'identifiants.
        """
        report = self._get_report(report_ref) if isinstance(report_ref, str) else report_ref
        if report and report.report_name == "fleet_equipment.report_mission_invoice" and res_ids:
            if isinstance(res_ids, models.Model):
                res_ids = res_ids.ids
            self.env["fleet.mission"].browse(res_ids).action_generate_invoice()

    def report_action(self, docids, data=None, config=True):
        """Point d'entrée depuis un bouton/balise : numérote avant d'ouvrir le rapport."""
        if self.report_name == "fleet_equipment.report_mission_invoice" and docids:
            if isinstance(docids, models.Model):
                missions = docids
            else:
                missions = self.env["fleet.mission"].browse(docids)
            missions.action_generate_invoice()
        return super().report_action(docids, data=data, config=config)

    def _render_qweb_pdf(self, report_ref, res_ids=None, data=None):
        """Sécurité au rendu PDF (impression directe / programme)."""
        self._ensure_mission_invoice_number(report_ref, res_ids)
        return super()._render_qweb_pdf(report_ref, res_ids=res_ids, data=data)

    def _render_qweb_html(self, report_ref, docids, data=None):
        """Sécurité au rendu HTML (aperçu / export)."""
        self._ensure_mission_invoice_number(report_ref, docids)
        return super()._render_qweb_html(report_ref, docids, data=data)
