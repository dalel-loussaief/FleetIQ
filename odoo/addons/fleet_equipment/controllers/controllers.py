"""Contrôleurs FleetIQ : carte temps réel, assistant local et centre de synchro.

Les données GPS restent dans MongoDB : Odoo ne fait que relayer les agrégats
exposés par le connecteur FastAPI (aucune donnée brute n'est copiée en
PostgreSQL).
"""
import json
import logging
import os
import re
import urllib.request
import uuid
from datetime import datetime

from odoo import _, fields, http
from odoo.http import request
from odoo.tools.misc import formatLang

_logger = logging.getLogger(__name__)

VEHICLE_RE = re.compile(r"\bVEH-\d{3}\b", re.IGNORECASE)

SUGGESTIONS = [
    "Combien de missions en retard ?",
    "Où est VEH-001 ?",
    "Alertes de stock",
    "État de la synchronisation",
    "Chiffre d'affaires facturé",
]


class FleetIQController(http.Controller):
    # ------------------------------------------------------------ connecteur
    def _connector(self, path, method="GET", payload=None):
        params = request.env["ir.config_parameter"].sudo()
        base = (os.getenv("CONNECTOR_URL")
                or params.get_param("fleet_iq.connector_url", "http://connector:8000"))
        key = (os.getenv("CONNECTOR_API_KEY")
               or params.get_param("fleet_iq.connector_api_key", ""))
        data = json.dumps(payload).encode("utf-8") if payload is not None else None
        headers = {"Content-Type": "application/json"}
        if key:
            headers["X-API-Key"] = key
        request_obj = urllib.request.Request(base.rstrip("/") + path, data=data,
                                             headers=headers, method=method)
        try:
            with urllib.request.urlopen(request_obj, timeout=8) as response:
                return json.loads(response.read().decode("utf-8"))
        except Exception as exc:  # connecteur arrêté, clé invalide, timeout…
            _logger.warning("FleetIQ connector %s failed: %s", path, exc)
            return None

    def _money(self, value):
        return formatLang(request.env, value or 0.0,
                          currency_obj=request.env.company.currency_id)

    # ------------------------------------------------------------ carte live
    @http.route("/fleet_iq/live", type="json", auth="user")
    def fleet_live(self, **kwargs):
        vehicles = self._connector("/fleet/live")
        if vehicles is None:
            return {"ok": False, "vehicles": [],
                    "error": _("Connecteur Big Data indisponible.")}
        return {
            "ok": True,
            "vehicles": vehicles,
            "fetched_at": fields.Datetime.to_string(fields.Datetime.now()),
        }

    @http.route("/fleet_iq/history", type="json", auth="user")
    def fleet_history(self, ref="", limit=120, **kwargs):
        ref = (ref or "").upper()
        if not VEHICLE_RE.fullmatch(ref):
            return {"ok": False, "points": [],
                    "error": _("Référence véhicule invalide.")}
        try:
            limit = max(1, min(int(limit), 500))
        except (TypeError, ValueError):
            limit = 120
        points = self._connector(f"/vehicles/{ref}/history?limit={limit}")
        if points is None:
            return {"ok": False, "points": [],
                    "error": _("Historique GPS indisponible.")}
        return {"ok": True, "points": points}

    # ------------------------------------------------------------ assistant
    @http.route("/fleet_iq/chat", type="json", auth="user")
    def fleet_chat(self, message="", **kwargs):
        text = (message or "").strip()
        if not text:
            return {"ok": True, "answer": self._help_answer(), "suggestions": SUGGESTIONS}
        answer = self._answer(text)
        return {"ok": True, "answer": answer, "suggestions": SUGGESTIONS}

    def _help_answer(self):
        return _(
            "Je suis l'assistant FleetIQ. Je réponds à partir des données Odoo "
            "et du connecteur Big Data : missions, retards, incidents, stock, "
            "facturation, synchronisation et position des véhicules.\n\n"
            "Exemples : « Combien de missions en retard ? », « Où est VEH-001 ? », "
            "« Alertes de stock », « État de la synchronisation »."
        )

    def _answer(self, text):
        raw = text.strip()
        lowered = raw.lower()
        Mission = request.env["fleet.mission"]
        Incident = request.env["fleet.incident"]
        Vehicle = request.env["fleet.vehicle"]
        Consumable = request.env["fleet.consumable"]
        Move = request.env["fleet.consumable.move"]
        Sync = request.env["fleet.sync.log"]

        if any(word in lowered for word in ("bonjour", "salut", "hello", "bonsoir")):
            return _("Bonjour ! Posez-moi une question sur la flotte, les missions, "
                     "le stock, la facturation ou la synchronisation Big Data.")

        if any(word in lowered for word in ("aide", "help", "capacit", "que peux-tu",
                                            "que sais-tu", "commandes")):
            return self._help_answer()

        ref_match = VEHICLE_RE.search(raw.upper())
        if ref_match and any(word in lowered for word in
                             ("où", "ou est", "position", "localis", "track", "carte")):
            ref = ref_match.group(0)
            position = self._connector(f"/vehicles/{ref}/last-position")
            if not position:
                return _("Aucune position GPS récente pour %s dans la plateforme "
                         "Big Data.") % ref
            seen = position.get("timestamp")
            try:
                seen = datetime.fromisoformat(seen.replace("Z", "+00:00")).strftime(
                    "%d/%m/%Y à %H:%M")
            except (AttributeError, ValueError):
                seen = seen or "—"
            return _("%(ref)s se trouve à %(lat).5f, %(lon).5f. Vitesse : %(speed)s km/h. "
                     "Dernière position : %(seen)s.") % {
                "ref": ref,
                "lat": position.get("latitude") or 0.0,
                "lon": position.get("longitude") or 0.0,
                "speed": position.get("speed_kmh") or 0.0,
                "seen": seen,
            }

        if "retard" in lowered:
            late = Mission.search([("state", "=", "late")])
            if not late:
                return _("Aucune mission en retard actuellement.")
            names = ", ".join(late[:5].mapped("name"))
            return _("%(count)s mission(s) en retard : %(names)s.") % {
                "count": len(late), "names": names}

        if any(word in lowered for word in ("mission", "trajet", "course")):
            values = {key: Mission.search_count([("state", "=", key)])
                      for key in ("planned", "ongoing", "done", "late", "cancelled")}
            return _("Missions — planifiées : %(planned)s, en cours : %(ongoing)s, "
                     "terminées : %(done)s, en retard : %(late)s, annulées : "
                     "%(cancelled)s.") % values

        if any(word in lowered for word in ("incident", "panne", "accident", "retard terrain")):
            values = {key: Incident.search_count([("type", "=", key)])
                      for key in ("delay", "breakdown", "accident", "other")}
            return _("Incidents — retards : %(delay)s, pannes : %(breakdown)s, "
                     "accidents : %(accident)s, autres : %(other)s.") % values

        if any(word in lowered for word in ("stock", "consommable", "rupture", "alerte")):
            low = Consumable.search([("active", "=", True)])
            low = low.filtered(lambda item: item.stock_qty < item.min_stock)
            if not low:
                return _("Aucune alerte de stock : tous les consommables actifs sont "
                         "au-dessus de leur seuil minimum.")
            details = ", ".join("%s (%s)" % (item.name, item.stock_qty) for item in low[:6])
            return _("%(count)s consommable(s) sous le stock minimum : %(details)s.") % {
                "count": len(low), "details": details}

        if any(word in lowered for word in ("synchron", "sync", "kafka", "mongo",
                                            "big data", "connecteur")):
            counts = {key: Sync.search_count([("status", "=", key)])
                      for key in ("pending", "sent", "ack", "error")}
            status = self._connector("/sync/status")
            gps = status.get("gps_events", "—") if status else "—"
            return _("Synchronisation — en attente : %(pending)s, envoyés : %(sent)s, "
                     "confirmés : %(ack)s, erreurs : %(error)s. Événements GPS dans "
                     "MongoDB : %(gps)s.") % {**counts, "gps": gps}

        if any(word in lowered for word in ("chiffre", " ca ", "facture", "revenu",
                                            "montant", "encaiss")):
            validated = Mission.search([("invoice_state", "=", "validated")])
            draft = Mission.search_count([("invoice_state", "=", "draft")])
            return _("Chiffre d'affaires facturé : %(total)s. Factures validées : "
                     "%(validated)s, brouillons à traiter : %(draft)s.") % {
                "total": self._money(sum(validated.mapped("amount_total"))),
                "validated": len(validated),
                "draft": draft,
            }

        if any(word in lowered for word in ("coût", "cout", "dépense", "depense",
                                            "consommation")):
            month_start = fields.Date.context_today(request.env.user).replace(day=1)
            moves = Move.search([("move_type", "=", "out"),
                                 ("date", ">=", fields.Datetime.to_string(
                                     fields.Datetime.to_datetime(month_start)))])
            return _("Coût des consommables sortis ce mois : %s.") % self._money(
                sum(moves.mapped("total_cost")))

        if any(word in lowered for word in ("véhicule", "vehicule", "flotte", "voiture")):
            available = Vehicle.search_count([("operational_state", "=", "available")])
            on_mission = Vehicle.search_count([("operational_state", "=", "on_mission")])
            immobilized = Vehicle.search_count([("operational_state", "=", "immobilized")])
            return _("Flotte : %(available)s véhicule(s) disponible(s), %(on_mission)s "
                     "en mission, %(immobilized)s immobilisé(s).") % {
                "available": available, "on_mission": on_mission,
                "immobilized": immobilized}

        return _("Je n'ai pas identifié la question. %s") % self._help_answer()

    # ------------------------------------------------------------ synchro
    @http.route("/fleet_iq/sync/status", type="json", auth="user")
    def sync_status(self, **kwargs):
        Sync = request.env["fleet.sync.log"]
        counts = {key: Sync.search_count([("status", "=", key)])
                  for key in ("pending", "sent", "ack", "error")}
        recent = Sync.search_read(
            [],
            ["sent_at", "direction", "resource_type", "record_ref", "status",
             "retry_count", "error_message"],
            limit=8, order="sent_at desc, id desc")
        connector = self._connector("/sync/status")
        return {
            "ok": True,
            "counts": counts,
            "total": sum(counts.values()),
            "recent": recent,
            "connector": connector or {},
            "connector_ok": connector is not None,
            "fetched_at": fields.Datetime.to_string(fields.Datetime.now()),
        }

    @http.route("/fleet_iq/sync/run", type="json", auth="user")
    def sync_run(self, **kwargs):
        Sync = request.env["fleet.sync.log"]
        result = self._connector("/sync/run", method="POST", payload={})
        values = {
            "direction": "out",
            "resource_type": "statistics",
            "record_ref": "MANUAL-SYNC",
            "event_id": "manual-%s" % uuid.uuid4().hex[:12],
            "sent_at": fields.Datetime.now(),
            "payload": json.dumps(result, ensure_ascii=False) if result else False,
        }
        if result is None:
            values.update({
                "status": "error",
                "error_message": _("Connecteur Big Data indisponible."),
            })
            Sync.create(values)
            return {"ok": False, "error": _("Connecteur Big Data indisponible.")}
        values.update({"status": "sent"})
        log = Sync.create(values)
        return {"ok": True, "result": result, "log_id": log.id}
