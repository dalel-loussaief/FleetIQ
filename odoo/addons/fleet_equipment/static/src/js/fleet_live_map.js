/** @odoo-module **/

import {
    Component,
    onMounted,
    onWillStart,
    onWillUnmount,
    onWillUpdateProps,
    useRef,
    useState,
} from "@odoo/owl";
import { _t } from "@web/core/l10n/translation";
import { useService } from "@web/core/utils/hooks";

const LEVEL_META = {
    moving: { label: "En mouvement", color: "#2e7d6f" },
    idle: { label: "Ralenti", color: "#c98a1a" },
    stopped: { label: "À l'arrêt", color: "#c0442f" },
    stale: { label: "Donnée ancienne", color: "#7b8797" },
    unknown: { label: "Sans position", color: "#98a2b3" },
};

const TUNIS_CENTER = [36.8065, 10.1815];
const REFRESH_MS = 10000;

function escapeHtml(value) {
    return String(value ?? "")
        .replace(/&/g, "&amp;")
        .replace(/</g, "&lt;")
        .replace(/>/g, "&gt;")
        .replace(/"/g, "&quot;")
        .replace(/'/g, "&#39;");
}

export class FleetLiveMap extends Component {
    setup() {
        this.rpc = useService("rpc");
        this.mapRef = useRef("map");
        this.state = useState({
            loading: true,
            error: null,
            vehicles: [],
            lastUpdated: "",
            selected: this.props.selectedVehicle || null,
            trailLoading: false,
            trailError: null,
            autoRefresh: true,
        });
        this.map = null;
        this.markers = {};
        this.trail = null;
        this.timer = null;
        this._fitted = false;

        onWillStart(() => this.load());
        onMounted(() => {
            this.initMap();
            if (this.state.selected) {
                this.selectVehicle(this.state.selected);
            } else {
                this.draw();
            }
            this.startTimer();
        });
        onWillUpdateProps((nextProps) => {
            const ref = nextProps.selectedVehicle || "";
            if (ref && ref !== this.state.selected) {
                this.selectVehicle(ref);
            } else if (!ref && this.state.selected) {
                this.clearSelection();
            }
        });
        onWillUnmount(() => this.cleanup());
    }

    // ------------------------------------------------------------- cycle de vie
    initMap() {
        const L = globalThis.L;
        if (!L || !this.mapRef.el) {
            this.state.error = _t(
                "La bibliothèque cartographique n'a pas pu être chargée."
            );
            return;
        }
        this.map = L.map(this.mapRef.el, {
            zoomControl: true,
            attributionControl: true,
            preferCanvas: true,
        }).setView(TUNIS_CENTER, 11);
        L.tileLayer("https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png", {
            maxZoom: 19,
            attribution:
                '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a>',
        }).addTo(this.map);
    }

    startTimer() {
        this.stopTimer();
        this.timer = setInterval(() => {
            if (this.state.autoRefresh && !this.state.loading) {
                this.load();
            }
        }, REFRESH_MS);
    }

    stopTimer() {
        if (this.timer) {
            clearInterval(this.timer);
            this.timer = null;
        }
    }

    cleanup() {
        this.stopTimer();
        if (this.trail) {
            this.trail.remove();
            this.trail = null;
        }
        for (const marker of Object.values(this.markers)) {
            marker.remove();
        }
        this.markers = {};
        if (this.map) {
            this.map.remove();
            this.map = null;
        }
    }

    // ----------------------------------------------------------------- données
    async load() {
        this.state.loading = true;
        try {
            const result = await this.rpc("/fleet_iq/live");
            if (!result.ok) {
                throw new Error(result.error || _t("Erreur inconnue"));
            }
            this.state.vehicles = result.vehicles || [];
            this.state.error = null;
            this.state.lastUpdated = new Date().toLocaleTimeString([], {
                hour: "2-digit",
                minute: "2-digit",
                second: "2-digit",
            });
        } catch (error) {
            this.state.error = error.message || String(error);
        } finally {
            this.state.loading = false;
            this.draw();
        }
    }

    async selectVehicle(ref) {
        if (!ref) {
            return;
        }
        this.state.selected = ref;
        this.state.trailLoading = true;
        this.state.trailError = null;
        try {
            const result = await this.rpc("/fleet_iq/history", { ref, limit: 120 });
            if (!result.ok) {
                throw new Error(result.error || _t("Historique indisponible"));
            }
            this.drawTrail(result.points || []);
            const vehicle = this.state.vehicles.find((item) => item.vehicle_ref === ref);
            if (vehicle && vehicle.latitude != null && this.map) {
                this.map.panTo([vehicle.latitude, vehicle.longitude], { animate: true });
            }
        } catch (error) {
            this.state.trailError = error.message || String(error);
        } finally {
            this.state.trailLoading = false;
            this.draw();
        }
    }

    // -------------------------------------------------------------------- carte
    get visibleVehicles() {
        const selected = this.state.selected;
        if (!selected) {
            return this.state.vehicles;
        }
        return this.state.vehicles.filter(
            (vehicle) => vehicle.vehicle_ref === selected
        );
    }

    get levelLegend() {
        return Object.entries(LEVEL_META)
            .filter(([key]) => key !== "unknown")
            .map(([key, meta]) => ({ key, ...meta }));
    }

    levelColor(level) {
        return (LEVEL_META[level] || LEVEL_META.unknown).color;
    }

    levelLabel(level) {
        return (LEVEL_META[level] || LEVEL_META.unknown).label;
    }

    formatSpeed(value) {
        if (value == null) {
            return "—";
        }
        return `${Math.round(Number(value))} km/h`;
    }

    formatAge(seconds) {
        if (seconds == null) {
            return "—";
        }
        if (seconds < 60) {
            return `il y a ${seconds} s`;
        }
        if (seconds < 3600) {
            return `il y a ${Math.round(seconds / 60)} min`;
        }
        return `il y a ${Math.round(seconds / 3600)} h`;
    }

    levelPercent(speed) {
        if (speed == null) {
            return 0;
        }
        return Math.max(0, Math.min(100, Math.round((Number(speed) / 120) * 100)));
    }

    popupHtml(vehicle) {
        const speed = vehicle.speed_kmh == null ? 0 : Number(vehicle.speed_kmh);
        return `
            <div class="o_fq_popup">
                <div class="o_fq_popup_head">
                    <strong>${escapeHtml(vehicle.vehicle_ref)}</strong>
                    <span class="o_fq_popup_plate">${escapeHtml(
                        vehicle.license_plate || "—"
                    )}</span>
                </div>
                <div class="o_fq_popup_row">
                    <span>Chauffeur</span><strong>${escapeHtml(
                        vehicle.driver || "—"
                    )}</strong>
                </div>
                <div class="o_fq_popup_row">
                    <span>Vitesse</span><strong>${this.formatSpeed(
                        vehicle.speed_kmh
                    )}</strong>
                </div>
                <div class="o_fq_popup_row">
                    <span>Niveau d'activité</span><strong>${this.levelLabel(
                        vehicle.level
                    )}</strong>
                </div>
                <div class="o_fq_popup_bar">
                    <span style="width:${this.levelPercent(speed)}%;background:${this.levelColor(
                        vehicle.level
                    )}"></span>
                </div>
                <div class="o_fq_popup_row o_fq_popup_muted">
                    <span>Position</span><strong>${this.formatAge(
                        vehicle.age_seconds
                    )}</strong>
                </div>
            </div>`;
    }

    draw() {
        const L = globalThis.L;
        if (!this.map || !L) {
            return;
        }
        const visible = this.visibleVehicles;
        const seen = new Set();
        for (const vehicle of visible) {
            if (vehicle.latitude == null || vehicle.longitude == null) {
                continue;
            }
            seen.add(vehicle.vehicle_ref);
            const latlng = [vehicle.latitude, vehicle.longitude];
            const radius = vehicle.vehicle_ref === this.state.selected ? 11 : 8;
            let marker = this.markers[vehicle.vehicle_ref];
            if (!marker) {
                marker = L.circleMarker(latlng, {
                    radius,
                    color: "#ffffff",
                    weight: 2,
                    fillColor: this.levelColor(vehicle.level),
                    fillOpacity: 0.92,
                }).addTo(this.map);
                marker.on("click", () => this.selectVehicle(vehicle.vehicle_ref));
                this.markers[vehicle.vehicle_ref] = marker;
            } else {
                marker.setLatLng(latlng);
                marker.setStyle({ fillColor: this.levelColor(vehicle.level) });
                marker.setRadius(radius);
            }
            marker.bindPopup(this.popupHtml(vehicle));
        }
        for (const [ref, marker] of Object.entries(this.markers)) {
            if (!seen.has(ref)) {
                marker.remove();
                delete this.markers[ref];
            }
        }
        if (!this._fitted) {
            const points = visible
                .filter((vehicle) => vehicle.latitude != null && vehicle.longitude != null)
                .map((vehicle) => [vehicle.latitude, vehicle.longitude]);
            if (points.length) {
                this.map.fitBounds(points, { padding: [36, 36], maxZoom: 13 });
                this._fitted = true;
            }
        }
    }

    drawTrail(points) {
        const L = globalThis.L;
        if (!this.map || !L) {
            return;
        }
        if (this.trail) {
            this.trail.remove();
            this.trail = null;
        }
        const coords = (points || [])
            .map((point) => [point.latitude, point.longitude])
            .filter(([lat, lng]) => lat != null && lng != null);
        if (coords.length > 1) {
            this.trail = L.polyline(coords, {
                color: "#3b6fb6",
                weight: 3,
                opacity: 0.72,
                dashArray: "6 6",
            }).addTo(this.map);
            this.map.fitBounds(coords, { padding: [36, 36], maxZoom: 14 });
        }
    }

    clearSelection() {
        this.state.selected = null;
        this.state.trailError = null;
        if (this.trail) {
            this.trail.remove();
            this.trail = null;
        }
        this._fitted = false;
        this.draw();
        if (this.props.onClearSelection) {
            this.props.onClearSelection();
        }
    }
}

FleetLiveMap.template = "fleet_equipment.LiveMap";
FleetLiveMap.props = {
    selectedVehicle: { type: String, optional: true },
    onClearSelection: { type: Function, optional: true },
};
