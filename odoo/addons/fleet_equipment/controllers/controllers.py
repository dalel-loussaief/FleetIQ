"""Contrôleurs HTTP FleetIQ : pont entre l'interface Odoo et le connecteur Big Data.

Ce fichier est le **point d'entrée côté ERP** de toute la partie temps réel :

    Navigateur Odoo (OWL)  --JSON-RPC-->  /fleet_iq/*  --HTTP REST-->  Connecteur FastAPI
                                                                          |        |
                                                                      Odoo XML-RPC  MongoDB

Routes exposées (toutes ``auth="user"`` : réservées aux utilisateurs connectés) :
    - ``/fleet_iq/live``        : positions agrégées de la flotte (carte Leaflet)
    - ``/fleet_iq/history``     : historique GPS d'un véhicule (tracé du trajet)
    - ``/fleet_iq/chat``        : assistant FleetIQ (réponses par règles)
    - ``/fleet_iq/sync/status`` : état du journal + santé du connecteur
    - ``/fleet_iq/sync/run``    : déclenche la poussée des références vers MongoDB

Principe architectural fondamental :
    Les données GPS brutes restent dans MongoDB. Odoo ne fait que relayer les
    agrégats exposés par le connecteur FastAPI ; aucune trace GPS n'est copiée
    dans PostgreSQL. En cas d'indisponibilité du connecteur, chaque route
    renvoie une réponse dégradée explicite (``ok: False``) au lieu de planter.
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

# Regex stricte pour la clé Big Data d'un véhicule (ex. VEH-001).
# Utilisée à la fois pour valider les entrées de l'historique et pour extraire
# une référence dans une question du chatbot (« Où est VEH-001 ? »).
VEHICLE_RE = re.compile(r"\bVEH-\d{3}\b", re.IGNORECASE)

# Puces proposées sous le champ de saisie de l'assistant (guide l'utilisateur
# vers les intentions réellement prises en charge par le moteur de règles).
SUGGESTIONS = [
    "Combien de missions en retard ?",
    "Où est VEH-001 ?",
    "Alertes de stock",
    "État de la synchronisation",
    "Chiffre d'affaires facturé",
]


class FleetIQController(http.Controller):
    """Contrôleur JSON unique pour les fonctionnalités temps réel et l'assistant.

    Toute communication avec le connecteur passe par ``_connector`` : un seul
    endroit gère l'URL, la clé API, le timeout et la dégradation en cas d'erreur.
    """

    # ------------------------------------------------------------ connecteur
    def _connector(self, path, method="GET", payload=None):
        """Appelle le connecteur FastAPI et retourne le JSON décodé, ou ``None``.

        Configuration (priorité) :
            1. Variables d'environnement ``CONNECTOR_URL`` / ``CONNECTOR_API_KEY``
               (injectées par docker-compose dans le conteneur Odoo) ;
            2. Paramètres système Odoo ``fleet_iq.connector_url`` /
               ``fleet_iq.connector_api_key`` ;
            3. Valeur par défaut ``http://connector:8000``.

        Sécurité : la clé est envoyée dans l'en-tête ``X-API-Key`` exigé par
        toutes les routes du connecteur (sauf ``/health``).
        Robustesse : ``timeout=8`` et capture large des erreurs réseau/HTTP ;
        un échec est journalisé (warning) puis retourné comme ``None`` afin que
        les routes appelantes renvoient un message convivial à l'utilisateur.
        """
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
        """Formate un montant avec la devise de la société Odoo courante."""
        return formatLang(request.env, value or 0.0,
                          currency_obj=request.env.company.currency_id)

    # ------------------------------------------------------------ carte live
    @http.route("/fleet_iq/live", type="json", auth="user")
    def fleet_live(self, **kwargs):
        """Fournit la position agrégée de chaque véhicule pour la carte temps réel.

        Appelé par ``FleetLiveMap.load()`` toutes les 10 s (auto-refresh).
        Délègue au connecteur ``GET /fleet/live`` qui croise :
            - les véhicules Odoo ayant un ``vehicle_ref`` (via XML-RPC),
            - la dernière position de chaque ``vehicle_id`` dans MongoDB.
        Le niveau d'activité (moving/idle/stopped/stale/unknown) est calculé côté
        connecteur à partir de la vitesse et de l'âge du dernier point GPS.
        """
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
        """Fournit l'historique GPS d'un véhicule pour tracer son trajet sur la carte.

        Sécurité/validation :
            - ``ref`` doit correspondre exactement à ``VEH-\\d{3}`` (``fullmatch``)
              avant d'être interpolée dans l'URL du connecteur ;
            - ``limit`` est borné entre 1 et 500 pour protéger MongoDB et l'UI.
        Les points sont renvoyés du plus récent au plus ancien ; le composant
        OWL les remet dans l'ordre chronologique avant de dessiner la polyligne.
        """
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
        """Route JSON de l'assistant FleetIQ : une question -> une réponse + suggestions.

        Ce n'est PAS un LLM : le traitement est deterministe (``_answer``) et
        s'appuie sur l'ORM Odoo + le connecteur Big Data. Aucun appel externe,
        aucune donnée envoyée hors de la stack, conformément au cahier des charges.
        """
        text = (message or "").strip()
        if not text:
            return {"ok": True, "answer": self._help_answer(), "suggestions": SUGGESTIONS}
        answer = self._answer(text)
        return {"ok": True, "answer": answer, "suggestions": SUGGESTIONS}

    def _help_answer(self):
        """Message d'aide présentant les capacités réelles de l'assistant."""
        return _(
            "Je suis l'assistant FleetIQ. Je réponds à partir des données Odoo "
            "et du connecteur Big Data : missions, retards, incidents, stock, "
            "facturation, synchronisation et position des véhicules.\n\n"
            "Exemples : « Combien de missions en retard ? », « Où est VEH-001 ? », "
            "« Alertes de stock », « État de la synchronisation »."
        )

    def _answer(self, text):
        """Moteur de règles NLP : détecte l'intention par mots-clés puis interroge la source.

        Ordre de priorité important (du plus spécifique au plus général) :
            1. salutations et aide ;
            2. position GPS d'une référence ``VEH-xxx`` -> connecteur + MongoDB ;
            3. retards -> missions ``state = late`` (ORM Odoo) ;
            4. missions / incidents / stock / synchronisation / facturation /
               coûts / flotte -> agrégats PostgreSQL via l'ORM ;
            5. fallback : aide avec exemples.

        Deux sources coexistent donc dans une même réponse possible :
            - ``fleet.sync.log`` (PostgreSQL) pour l'état du journal,
            - ``/sync/status`` (MongoDB via connecteur) pour le nombre
              d'événements GPS, illustrant la jonction ERP ↔ Big Data.
        """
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

        # Intention « localisation » : extraction de VEH-xxx + appel Big Data.
        ref_match = VEHICLE_RE.search(raw.upper())
        if ref_match and any(word in lowered for word in
                             ("où", "ou est", "position", "localis", "track", "carte")):
            ref = ref_match.group(0)
            # Dernière position dans MongoDB via le connecteur (jamais PostgreSQL).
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

        # Réponse hybride : compteurs du journal Odoo + volume GPS dans MongoDB.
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
        """État du centre de synchronisation : journal Odoo + santé connecteur.

        Renvoie :
            - ``counts`` / ``total`` : compteurs de ``fleet.sync.log`` par statut ;
            - ``recent`` : 8 derniers échanges (lecture ``search_read``) ;
            - ``connector`` : réponse de ``GET /sync/status`` (MongoDB),
              ou ``{}`` si le connecteur est indisponible ;
            - ``connector_ok`` : booléen de santé utilisé par l'UI OWL.
        """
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
        """Bouton « Synchroniser maintenant » : pousse les références Odoo -> MongoDB.

        Séquence :
            1. ``POST /sync/run`` sur le connecteur (XML-RPC Odoo -> upsert
               ``fleet_references`` dans MongoDB) ;
            2. création systématique d'une ligne ``fleet.sync.log`` avec un
               ``event_id`` unique (``manual-<uuid>``) et le payload JSON ;
            3. statut ``sent`` en cas de succès, ``error`` + message sinon.

        C'est une synchronisation **de références**, pas une copie des positions
        GPS : le flux GPS continue de circuler par Kafka/Spark/MongoDB.
        """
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

    # ------------------------------------------------------- simulateur live
    def _log_sim_action(self, action, result):
        """Trace l'action du simulateur dans ``fleet.sync.log`` (audit soutenance)."""
        refs = (result or {}).get("vehicles") or []
        self.env["fleet.sync.log"].create({
            "direction": "out",
            "resource_type": "vehicle",
            "record_ref": refs[0] if len(refs) == 1 else "FLEET",
            "event_id": "sim-%s" % uuid.uuid4().hex[:12],
            "status": "sent" if result else "error",
            "sent_at": fields.Datetime.now(),
            "error_message": False if result else _("Connecteur Big Data indisponible."),
            "payload": json.dumps({"action": action, **(result or {})},
                                  ensure_ascii=False),
        })

    @http.route("/fleet_iq/sim/status", type="json", auth="user")
    def sim_status(self, **kwargs):
        """État du simulateur GPS exposé par le connecteur (bouton de la carte)."""
        status = self._connector("/simulator/status")
        return {"ok": status is not None, "status": status or {}}

    @http.route("/fleet_iq/sim/start", type="json", auth="user")
    def sim_start(self, ref="", interval=None, **kwargs):
        """Démarre la simulation GPS réelle : un véhicule sélectionné ou toute la flotte.

        Les événements partent dans Kafka (vehicle-gps) puis Spark -> MongoDB :
        la carte les reçoit via le polling normal de ``/fleet_iq/live``.
        """
        ref = (ref or "").upper()
        if ref and not VEHICLE_RE.fullmatch(ref):
            return {"ok": False, "error": _("Référence véhicule invalide.")}
        payload = {}
        if ref:
            payload["vehicle_ref"] = ref
        if interval is not None:
            try:
                payload["interval"] = max(0.2, min(float(interval), 10.0))
            except (TypeError, ValueError):
                pass
        result = self._connector("/simulator/start", method="POST", payload=payload)
        if result is None:
            return {"ok": False, "error": _("Connecteur Big Data indisponible.")}
        self._log_sim_action("start", result)
        return {"ok": True, "status": result}

    @http.route("/fleet_iq/sim/stop", type="json", auth="user")
    def sim_stop(self, **kwargs):
        """Arrête le simulateur GPS via le connecteur."""
        result = self._connector("/simulator/stop", method="POST", payload={})
        if result is None:
            return {"ok": False, "error": _("Connecteur Big Data indisponible.")}
        self._log_sim_action("stop", result)
        return {"ok": True, "status": result}
