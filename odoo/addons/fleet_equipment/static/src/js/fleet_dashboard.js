/** @odoo-module **/

/**
 * Tableau de bord FleetIQ (composant OWL principal).
 *
 * Responsabilités :
 *   - charger les KPI et séries en un seul appel ORM vers
 *     ``fleet.dashboard.get_dashboard_data(months)`` (côté Python) ;
 *   - orchestrer les sous-composants : carte temps réel (FleetLiveMap),
 *     assistant (FleetAssistant), centre de synchro (FleetSyncCenter),
 *     dialogue de détails (FleetDetailDialog) ;
 *   - dessiner les graphiques Chart.js (palette sémantique STATUS_COLORS) et
 *     permettre le filtrage des missions récentes par référence Big Data.
 *
 * Note : ce dashboard est 100 % descriptif (compteurs et coûts réels), sans
 * prédiction ni apprentissage automatique.
 */

/* global Chart */

import { Component, onWillStart, onWillUnmount, useEffect, useRef, useState } from "@odoo/owl";
import { loadBundle } from "@web/core/assets";
import { _t } from "@web/core/l10n/translation";
import { registry } from "@web/core/registry";
import { useService } from "@web/core/utils/hooks";
import { FleetAssistant } from "./fleet_assistant";
import { FleetDetailDialog } from "./fleet_detail_dialog";
import { FleetLiveMap } from "./fleet_live_map";
import { FleetSyncCenter } from "./fleet_sync_center";

// Palette alignée sur les couleurs sémantiques d'Odoo / Bootstrap.
const STATUS_COLORS = {
    available: "#2e7d6f",
    on_mission: "#3b6fb6",
    immobilized: "#c0442f",
    planned: "#8a94a6",
    ongoing: "#3b6fb6",
    late: "#c0442f",
    done: "#2e7d6f",
    cancelled: "#98a2b3",
    maintenance: "#c98a1a",
    stock: "#3b6fb6",
    installed: "#2e7d6f",
    scrapped: "#98a2b3",
    pending: "#c98a1a",
    sent: "#3b6fb6",
    ack: "#2e7d6f",
    error: "#c0442f",
    delay: "#c98a1a",
    breakdown: "#c0442f",
    accident: "#7a3b8f",
    other: "#7a8b99",
};

const FALLBACK_COLORS = ["#3b6fb6", "#2e7d6f", "#c98a1a", "#c0442f", "#7a3b8f", "#7a8b99"];
const ACCENT = "#3b6fb6";

function colorsFor(keys) {
    return (keys || []).map((key, index) =>
        STATUS_COLORS[key] || FALLBACK_COLORS[index % FALLBACK_COLORS.length]
    );
}

function hexToRgba(hex, alpha) {
    const value = (hex || "").replace("#", "");
    const bigint = parseInt(value.length === 3
        ? value.split("").map((c) => c + c).join("")
        : value, 16);
    const r = (bigint >> 16) & 255;
    const g = (bigint >> 8) & 255;
    const b = bigint & 255;
    return `rgba(${r}, ${g}, ${b}, ${alpha})`;
}

export class FleetDashboard extends Component {
    setup() {
        this.orm = useService("orm");
        this.notification = useService("notification");
        this.dialog = useService("dialog");
        this.state = useState({
            loading: true,
            data: null,
            error: null,
            refreshedAt: "",
            activeTab: "overview",
            filters: { months: "6", vehicle: "" },
        });
        this.charts = {};
        this.chartRefs = {
            fleet: useRef("fleetChart"),
            missions: useRef("missionsChart"),
            costs: useRef("costsChart"),
            incidents: useRef("incidentsChart"),
            equipment: useRef("equipmentChart"),
            sync: useRef("syncChart"),
            topVehicles: useRef("topVehiclesChart"),
            revenue: useRef("revenueChart"),
        };

        // Les canvas ne sont montés que sur l'onglet « Analyses » : on (re)dessine
        // les graphes lorsque cet onglet devient actif ou que les données changent.
        useEffect(
            () => {
                if (this.state.data && this.state.activeTab === "overview") {
                    this.renderCharts();
                }
                return () => this.destroyCharts();
            },
            () => [this.state.data, this.state.activeTab]
        );

        onWillStart(async () => {
            await loadBundle("web.chartjs_lib");
            await this.loadData();
        });
        onWillUnmount(() => this.destroyCharts());
    }

    /** Appelle l'API agrégée Python get_dashboard_data(months) via l'ORM Odoo. */
    async loadData() {
        this.state.loading = true;
        this.state.error = null;
        try {
            const data = await this.orm.call(
                "fleet.dashboard",
                "get_dashboard_data",
                [Number(this.state.filters.months) || 6]
            );
            this.state.refreshedAt = new Date().toLocaleTimeString([], {
                hour: "2-digit",
                minute: "2-digit",
            });
            this.state.data = data;
        } catch (error) {
            this.state.error = error.message || String(error);
        } finally {
            this.state.loading = false;
        }
    }

    async refresh() {
        if (this.state.loading) {
            return;
        }
        await this.loadData();
        if (!this.state.error) {
            this.notification.add(_t("Tableau de bord actualisé"), { type: "success" });
        }
    }

    // ------------------------------------------------------- filtres et dialogues
    setTab(tab) {
        this.state.activeTab = tab;
    }

    clearVehicleFilter() {
        this.state.filters.vehicle = "";
    }

    onMonthsChange(event) {
        const months = event.target.value || "6";
        this.state.filters.months = months;
        this.loadData();
    }

    get filteredMissions() {
        if (!this.state.data) {
            return [];
        }
        const missions = this.state.data.recent_missions || [];
        const ref = this.state.filters.vehicle;
        return ref ? missions.filter((mission) => mission.vehicle_ref === ref) : missions;
    }

    openDetails() {
        if (this.state.data) {
            this.dialog.add(FleetDetailDialog, { data: this.state.data });
        }
    }

    destroyCharts() {
        for (const chart of Object.values(this.charts)) {
            chart.destroy();
        }
        this.charts = {};
    }

    // ------------------------------------------------------------- formatage
    formatValue(value, format) {
        const number = Number(value || 0);
        if (format === "money") {
            return `${number.toLocaleString("fr-FR", {
                minimumFractionDigits: 2,
                maximumFractionDigits: 2,
            })} ${this.state.data ? this.state.data.currency : ""}`.trim();
        }
        return number.toLocaleString("fr-FR");
    }

    formatMoneyTooltip(value) {
        const currency = this.state.data ? this.state.data.currency : "";
        return `${Number(value || 0).toLocaleString("fr-FR", {
            minimumFractionDigits: 2,
            maximumFractionDigits: 2,
        })} ${currency}`.trim();
    }

    // --------------------------------------------------------------- graphes
    baseOptions(extra = {}) {
        return Object.assign(
            {
                responsive: true,
                maintainAspectRatio: false,
                animation: { duration: 450 },
                plugins: {
                    legend: {
                        display: true,
                        position: "bottom",
                        labels: {
                            usePointStyle: true,
                            boxWidth: 8,
                            padding: 14,
                            color: "#5b6572",
                            font: { size: 12 },
                        },
                    },
                    tooltip: {
                        backgroundColor: "rgba(32, 38, 48, 0.92)",
                        padding: 10,
                        cornerRadius: 6,
                    },
                },
            },
            extra
        );
    }

    doughnut(refName, chart, centerLabel) {
        const el = this.chartRefs[refName] && this.chartRefs[refName].el;
        if (!el) {
            return;
        }
        const total = (chart.values || []).reduce((sum, value) => sum + Number(value || 0), 0);
        this.charts[refName] = new Chart(el, {
            type: "doughnut",
            data: {
                labels: chart.labels,
                datasets: [
                    {
                        data: chart.values,
                        backgroundColor: colorsFor(chart.keys),
                        borderColor: "#ffffff",
                        borderWidth: 2,
                        hoverOffset: 6,
                    },
                ],
            },
            options: this.baseOptions({
                cutout: "62%",
                plugins: {
                    legend: {
                        display: true,
                        position: "bottom",
                        labels: {
                            usePointStyle: true,
                            boxWidth: 8,
                            padding: 12,
                            color: "#5b6572",
                            font: { size: 12 },
                        },
                    },
                    tooltip: {
                        backgroundColor: "rgba(32, 38, 48, 0.92)",
                        padding: 10,
                        cornerRadius: 6,
                        callbacks: {
                            label: (context) =>
                                ` ${context.label}: ${context.parsed} (${total
                                    ? Math.round((context.parsed / total) * 100)
                                    : 0}%)`,
                        },
                    },
                },
            }),
        });
        // Petit libellé central pour rendre le total immédiatement lisible.
        if (centerLabel && el.parentElement) {
            el.parentElement.dataset.total = `${total} ${centerLabel}`;
        }
    }

    lineChart(refName, chart) {
        const el = this.chartRefs[refName] && this.chartRefs[refName].el;
        if (!el) {
            return;
        }
        this.charts[refName] = new Chart(el, {
            type: "line",
            data: {
                labels: chart.labels,
                datasets: [
                    {
                        data: chart.values,
                        borderColor: ACCENT,
                        backgroundColor: hexToRgba(ACCENT, 0.16),
                        fill: true,
                        tension: 0.35,
                        pointRadius: 3,
                        pointHoverRadius: 5,
                        pointBackgroundColor: ACCENT,
                        borderWidth: 2,
                    },
                ],
            },
            options: this.baseOptions({
                plugins: {
                    legend: { display: false },
                    tooltip: {
                        backgroundColor: "rgba(32, 38, 48, 0.92)",
                        padding: 10,
                        cornerRadius: 6,
                        callbacks: {
                            label: (context) => ` ${this.formatMoneyTooltip(context.parsed.y)}`,
                        },
                    },
                },
                scales: {
                    x: {
                        grid: { display: false },
                        ticks: { color: "#8a94a6", font: { size: 11 } },
                    },
                    y: {
                        beginAtZero: true,
                        grid: { color: "rgba(120, 130, 145, 0.16)" },
                        ticks: {
                            color: "#8a94a6",
                            font: { size: 11 },
                            callback: (value) => Number(value).toLocaleString("fr-FR"),
                        },
                    },
                },
            }),
        });
    }

    barChart(refName, chart, { horizontal = false } = {}) {
        const el = this.chartRefs[refName] && this.chartRefs[refName].el;
        if (!el) {
            return;
        }
        const colors = chart.keys ? colorsFor(chart.keys) : ACCENT;
        const valueAxis = {
            beginAtZero: true,
            grid: { color: "rgba(120, 130, 145, 0.16)" },
            ticks: {
                color: "#8a94a6",
                font: { size: 11 },
                callback: (value) => Number(value).toLocaleString("fr-FR"),
            },
        };
        const categoryAxis = {
            grid: { display: false },
            ticks: { color: "#8a94a6", font: { size: 11 } },
        };
        this.charts[refName] = new Chart(el, {
            type: "bar",
            data: {
                labels: chart.labels,
                datasets: [
                    {
                        data: chart.values,
                        backgroundColor: colors,
                        borderRadius: 6,
                        maxBarThickness: horizontal ? 22 : 34,
                    },
                ],
            },
            options: this.baseOptions({
                indexAxis: horizontal ? "y" : "x",
                plugins: {
                    legend: { display: false },
                    tooltip: {
                        backgroundColor: "rgba(32, 38, 48, 0.92)",
                        padding: 10,
                        cornerRadius: 6,
                    },
                },
                scales: horizontal
                    ? { x: valueAxis, y: categoryAxis }
                    : { x: categoryAxis, y: valueAxis },
            }),
        });
    }

    renderCharts() {
        this.destroyCharts();
        if (!this.state.data) {
            return;
        }
        const charts = this.state.data.charts;
        this.doughnut("fleet", charts.fleet, "véh.");
        this.doughnut("missions", charts.missions, "missions");
        this.doughnut("sync", charts.sync, "échanges");
        this.lineChart("costs", charts.costs);
        this.lineChart("revenue", charts.revenue);
        this.barChart("incidents", charts.incidents);
        this.barChart("equipment", charts.equipment);
        this.barChart("topVehicles", charts.top_vehicles, { horizontal: true });
    }
}

FleetDashboard.template = "fleet_equipment.Dashboard";
FleetDashboard.components = {
    FleetLiveMap,
    FleetSyncCenter,
    FleetAssistant,
};
registry.category("actions").add("fleet_equipment.dashboard", FleetDashboard);
