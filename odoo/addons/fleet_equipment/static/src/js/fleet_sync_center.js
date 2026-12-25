/** @odoo-module **/

/**
 * Centre de synchronisation Odoo ↔ Big Data (composant OWL).
 *
 * Affiche côte à côte deux réalités complémentaires :
 *   - le journal transactionnel ``fleet.sync.log`` stocké dans PostgreSQL ;
 *   - la santé de la plateforme Big Data (MongoDB, volume GPS, références)
 *     obtenue via ``/fleet_iq/sync/status`` -> connecteur FastAPI.
 *
 * Le bouton « Synchroniser maintenant » déclenche ``/fleet_iq/sync/run`` qui
 * pousse les références véhicules Odoo dans MongoDB (``fleet_references``)
 * sans jamais copier les positions GPS brutes dans l'ERP.
 */

import { Component, onWillStart, onWillUnmount, useState } from "@odoo/owl";
import { _t } from "@web/core/l10n/translation";
import { useService } from "@web/core/utils/hooks";

const STATUS_META = {
    pending: { label: "En attente", icon: "fa-hourglass-half", tone: "warning" },
    sent: { label: "Envoyé", icon: "fa-paper-plane", tone: "info" },
    ack: { label: "Confirmé", icon: "fa-check-circle", tone: "success" },
    error: { label: "Erreur", icon: "fa-exclamation-circle", tone: "danger" },
};

const DIRECTION_LABELS = {
    out: "Odoo → Big Data",
    in: "Big Data → Odoo",
};

const RESOURCE_LABELS = {
    mission: "Mission",
    incident: "Incident",
    consumable_move: "Mouvement stock",
    equipment: "Matériel",
    vehicle: "Véhicule",
    statistics: "Statistiques",
    consumable: "Consommable",
};

const REFRESH_MS = 20000;

export class FleetSyncCenter extends Component {
    setup() {
        this.rpc = useService("rpc");
        this.notification = useService("notification");
        this.state = useState({
            loading: true,
            running: false,
            error: null,
            data: null,
        });
        this.timer = null;
        onWillStart(() => this.load());
        this.timer = setInterval(() => {
            if (!this.state.running && !this.state.loading) {
                this.load();
            }
        }, REFRESH_MS);
        onWillUnmount(() => {
            if (this.timer) {
                clearInterval(this.timer);
            }
        });
    }

    /** Charge périodiquement (20 s) l'état du journal et du connecteur. */
    async load() {
        try {
            const result = await this.rpc("/fleet_iq/sync/status");
            if (!result.ok) {
                throw new Error(result.error || _t("Erreur inconnue"));
            }
            this.state.data = result;
            this.state.error = null;
        } catch (error) {
            this.state.error = error.message || String(error);
        } finally {
            this.state.loading = false;
        }
    }

    /** Déclenche une synchronisation manuelle et affiche le nombre de
     *  références véhicules mises à jour dans MongoDB.
     */
    async runSync() {
        if (this.state.running) {
            return;
        }
        this.state.running = true;
        try {
            const result = await this.rpc("/fleet_iq/sync/run");
            if (!result.ok) {
                throw new Error(result.error || _t("Échec de la synchronisation"));
            }
            this.notification.add(
                _t("Références synchronisées : %s", result.result.references_upserted),
                { type: "success" }
            );
            await this.load();
        } catch (error) {
            this.notification.add(error.message || String(error), { type: "danger" });
        } finally {
            this.state.running = false;
        }
    }

    // ------------------------------------------------------------------ format
    get counts() {
        return (this.state.data && this.state.data.counts) || {};
    }

    get connector() {
        return (this.state.data && this.state.data.connector) || {};
    }

    get connectorOk() {
        return Boolean(this.state.data && this.state.data.connector_ok);
    }

    get recent() {
        return (this.state.data && this.state.data.recent) || [];
    }

    statusLabel(status) {
        return (STATUS_META[status] || { label: status }).label;
    }

    directionLabel(direction) {
        return DIRECTION_LABELS[direction] || direction || "—";
    }

    resourceLabel(resource) {
        return RESOURCE_LABELS[resource] || resource || "—";
    }

    formatNumber(value) {
        if (value == null) {
            return "—";
        }
        return Number(value).toLocaleString("fr-FR");
    }

    formatDateTime(value) {
        if (!value) {
            return "—";
        }
        const normalized = String(value).includes("T")
            ? String(value)
            : `${String(value).replace(" ", "T")}Z`;
        const date = new Date(normalized);
        if (Number.isNaN(date.getTime())) {
            return String(value);
        }
        return date.toLocaleString("fr-FR", {
            day: "2-digit",
            month: "2-digit",
            hour: "2-digit",
            minute: "2-digit",
        });
    }
}

FleetSyncCenter.template = "fleet_equipment.SyncCenter";
