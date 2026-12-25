/** @odoo-module **/

/**
 * Fenêtre de détail du tableau de bord : présentation tabulaire exhaustive des
 * KPI et de toutes les séries renvoyées par ``get_dashboard_data``.
 * Utilise la même devise et les mêmes rules de formatage (fr-FR) que le dashboard.
 */

import { Component } from "@odoo/owl";
import { Dialog } from "@web/core/dialog/dialog";

const CHART_TITLES = {
    fleet: "Répartition de la flotte",
    missions: "Missions par état",
    incidents: "Incidents par type",
    equipment: "Matériel par état",
    sync: "Synchronisation Big Data",
    costs: "Coûts de consommables",
    revenue: "Chiffre d'affaires facturé",
    top_vehicles: "Top véhicules — coût consommables",
};

const MONEY_CHARTS = new Set(["costs", "revenue", "top_vehicles"]);

export class FleetDetailDialog extends Component {
    get currency() {
        return (this.props.data && this.props.data.currency) || "";
    }

    formatNumber(value) {
        return Number(value || 0).toLocaleString("fr-FR");
    }

    formatMoney(value) {
        const amount = Number(value || 0).toLocaleString("fr-FR", {
            minimumFractionDigits: 2,
            maximumFractionDigits: 2,
        });
        return `${amount} ${this.currency}`.trim();
    }

    formatKpi(kpi) {
        return kpi.format === "money"
            ? this.formatMoney(kpi.value)
            : this.formatNumber(kpi.value);
    }

    get chartRows() {
        const charts = (this.props.data && this.props.data.charts) || {};
        return Object.entries(charts).map(([key, chart]) => {
            const money = MONEY_CHARTS.has(key);
            const rows = (chart.labels || []).map((label, index) => ({
                label,
                value: money
                    ? this.formatMoney(chart.values[index])
                    : this.formatNumber(chart.values[index]),
            }));
            return {
                key,
                title: CHART_TITLES[key] || key,
                rows,
            };
        });
    }
}

FleetDetailDialog.components = { Dialog };
FleetDetailDialog.template = "fleet_equipment.DetailDialog";
FleetDetailDialog.props = {
    data: Object,
    close: Function,
};
