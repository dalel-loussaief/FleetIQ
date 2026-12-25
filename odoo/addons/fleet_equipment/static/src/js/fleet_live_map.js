/** @odoo-module **/

/**
 * Carte temps réel FleetIQ (composant OWL + Leaflet).
 *
 * Chaîne complète :
 *   Simulateur GPS -> Kafka (vehicle-gps) -> Spark -> MongoDB (gps_events)
 *   -> Connecteur FastAPI (/fleet/live) -> Odoo (/fleet_iq/live) -> cette vue.
 *
 * Points clés pour la soutenance :
 *   - rafraîchissement automatique toutes les 10 s (REFRESH_MS) ;
 *   - marqueurs mis à jour « en place » (setLatLng/setStyle) sans recréer
 *     tout le layer : évite les clignotements ;
 *   - niveau d'activité coloré selon la vitesse/ancienneté (LEVEL_META) ;
 *   - clic sur un véhicule -> /fleet_iq/history -> tracé du trajet (polyligne,
 *     marqueur « A » de départ et marqueur « en direct ») ;
 *   - aucune position brute n'est stockée côté Odoo/PostgreSQL.
 */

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

// Légende et couleurs sémantiques : ces niveaux sont calculés par le connecteur
// (/fleet/live : level_from_speed + âge du dernier point), pas par le navigateur.
const LEVEL_META = {
    moving: { label: "En mouvement", color: "#2e7d6f" },
    idle: { label: "Ralenti", color: "#c98a1a" },
    stopped: { label: "À l'arrêt", color: "#c0442f" },
    stale: { label: "Donnée ancienne", color: "#7b8797" },
    unknown: { label: "Sans position", color: "#98a2b3" },
};

// Centre initial de la carte (Tunis) et période de polling temps réel (10 s).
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
            // État du simulateur GPS pilotable depuis la carte (démo temps réel).
            simRunning: false,
            simBusy: false,
            simError: null,
            simInfo: "",
        });
        this.map = null;
        this.markers = {};
        this.trail = null;
        this.startMarker = null;
        this.liveMarker = null;
        this.timer = null;
        this._fitted = false;

        onWillStart(async () => {
            await this.load();
            await this.loadSimStatus();
        });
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
    /** Initialise Leaflet avec les tuiles OpenStreetMap (preferCanvas = perf). */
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

    /** Polling temps réel : recharge les positions toutes les 10 s si actif.
     *  Note d'architecture : polling simple ici ; une évolution possible est
     *  WebSocket/SSE pour supprimer la latence et le trafic inutile.
     */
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
        this.clearTrail();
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
    /** Récupère la vue « flotte live » via /fleet_iq/live puis redessine la carte. */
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

    /** Sélectionne un véhicule : charge son historique GPS (120 points max)
     *  puis trace son parcours avec la méthode drawTrail().
     */
    // ------------------------------------------------------ simulateur live
    /** Interroge le connecteur pour refléter l'état réel du simulateur GPS. */
    async loadSimStatus() {
        try {
            const result = await this.rpc("/fleet_iq/sim/status");
            if (result.ok && result.status) {
                this.state.simRunning = Boolean(result.status.running);
                this.state.simInfo = result.status.running
                    ? `${(result.status.vehicles || []).join(", ")} · ${result.status.interval_seconds} s`
                    : "";
            }
        } catch (error) {
            this.state.simError = error.message || String(error);
        }
    }

    /** Bouton « Démarrer / Arrêter la simulation » : pilote le vrai flux Kafka.
     *
     * Si un véhicule est sélectionné, seul celui-ci se déplace ; sinon toute la
     * flotte Odoo est simulée. Le déplacement passe par :
     *   Kafka (vehicle-gps) -> Spark -> MongoDB -> /fleet_iq/live -> cette carte.
     */
    async toggleSimulation() {
        if (this.state.simBusy) {
            return;
        }
        this.state.simBusy = true;
        this.state.simError = null;
        try {
            const route = this.state.simRunning ? "/fleet_iq/sim/stop" : "/fleet_iq/sim/start";
            const payload = this.state.simRunning ? {} : { ref: this.state.selected || "" };
            const result = await this.rpc(route, payload);
            if (!result.ok) {
                throw new Error(result.error || _t("Simulation indisponible."));
            }
            await this.loadSimStatus();
            await this.load();
        } catch (error) {
            this.state.simError = error.message || String(error);
        } finally {
            this.state.simBusy = false;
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

    /** Met à jour les marqueurs de la carte de façon incrémentale.
     *
     * Parcours les véhicules visibles :
     *   - création d'un circleMarker s'il n'existe pas encore ;
     *   - sinon mise à jour de sa position, couleur et taille (sans clignotement) ;
     *   - suppression des marqueurs qui ne sont plus présents dans la réponse.
     * Le premier chargement ajuste l'emprise (fitBounds) sur tous les points.
     */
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
        this.updateLiveMarker();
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

    currentVehicle() {
        return this.state.vehicles.find(
            (item) => item.vehicle_ref === this.state.selected
        );
    }

    clearTrail() {
        if (this.trail) {
            this.trail.remove();
            this.trail = null;
        }
        if (this.startMarker) {
            this.startMarker.remove();
            this.startMarker = null;
        }
        if (this.liveMarker) {
            this.liveMarker.remove();
            this.liveMarker = null;
        }
    }

    updateLiveMarker() {
        if (!this.liveMarker) {
            return;
        }
        const vehicle = this.currentVehicle();
        if (vehicle && vehicle.latitude != null && vehicle.longitude != null) {
            this.liveMarker.setLatLng([vehicle.latitude, vehicle.longitude]);
            this.liveMarker.setTooltipContent(
                `${escapeHtml(vehicle.vehicle_ref)} · en direct`
            );
        } else if (vehicle) {
            this.liveMarker.setTooltipContent(
                `${escapeHtml(vehicle.vehicle_ref)} · dernière position`
            );
        }
    }

    /** Dessine le trajet GPS d'un véhicule sélectionné.
     *
     * Le connecteur renvoie l'historique du plus récent au plus ancien :
     * on inverse le tableau pour obtenir l'ordre chronologique, puis on trace :
     *   - une polyligne rouge (avec contour clair pour la lisibilité),
     *   - un marqueur « A » au départ,
     *   - un marqueur « en direct » à la dernière position connue,
     *   - enfin fitBounds pour cadrer tout le trajet.
     */
    drawTrail(points) {
        const L = globalThis.L;
        if (!this.map || !L) {
            return;
        }
        this.clearTrail();

        // Le connecteur renvoie l'historique du plus récent au plus ancien :
        // on le remet dans l'ordre chronologique pour placer le départ au bon endroit.
        const ordered = (points || [])
            .slice()
            .reverse()
            .filter((point) => point.latitude != null && point.longitude != null);
        const coords = ordered.map((point) => [point.latitude, point.longitude]);
        const vehicle = this.currentVehicle();
        const hasLivePosition =
            vehicle && vehicle.latitude != null && vehicle.longitude != null;
        const liveLatLng = hasLivePosition
            ? [vehicle.latitude, vehicle.longitude]
            : coords[coords.length - 1] || null;

        if (coords.length > 1) {
            const casing = L.polyline(coords, {
                color: "#d93025",
                weight: 14,
                opacity: 0.2,
                lineCap: "round",
                lineJoin: "round",
                interactive: false,
            });
            const route = L.polyline(coords, {
                color: "#e53935",
                weight: 5,
                opacity: 0.92,
                lineCap: "round",
                lineJoin: "round",
                interactive: false,
            });
            this.trail = L.layerGroup([casing, route]).addTo(this.map);
        }

        if (coords.length > 1) {
            const startIcon = L.divIcon({
                className: "o_fq_route_icon",
                html: '<div class="o_fq_route_pin o_fq_route_pin--start">A</div>',
                iconSize: [26, 26],
                iconAnchor: [13, 13],
            });
            this.startMarker = L.marker(coords[0], {
                icon: startIcon,
                interactive: false,
                zIndexOffset: 400,
            })
                .addTo(this.map)
                .bindTooltip(_t("Départ"), {
                    permanent: true,
                    direction: "bottom",
                    offset: [0, 9],
                    className: "o_fq_map_label",
                });
        }

        if (liveLatLng) {
            const liveIcon = L.divIcon({
                className: "o_fq_route_icon",
                html:
                    '<div class="o_fq_live_pin">' +
                    '<span class="o_fq_live_pin_dot">' +
                    '<i class="fa fa-location-arrow"></i>' +
                    "</span>" +
                    "</div>",
                iconSize: [34, 34],
                iconAnchor: [17, 17],
            });
            const liveLabel = hasLivePosition
                ? "en direct"
                : "dernière position";
            this.liveMarker = L.marker(liveLatLng, {
                icon: liveIcon,
                interactive: false,
                zIndexOffset: 700,
            })
                .addTo(this.map)
                .bindTooltip(
                    `${escapeHtml(this.state.selected || "")} · ${liveLabel}`,
                    {
                        permanent: true,
                        direction: "top",
                        offset: [0, -12],
                        className: "o_fq_map_label o_fq_map_label--live",
                    }
                );
            this.updateLiveMarker();
        }

        if (coords.length) {
            const bounds = coords.slice();
            if (liveLatLng) {
                bounds.push(liveLatLng);
            }
            this.map.fitBounds(bounds, { padding: [42, 42], maxZoom: 15 });
        } else if (liveLatLng) {
            this.map.setView(liveLatLng, Math.max(this.map.getZoom(), 14));
        }
    }

    clearSelection() {
        this.state.selected = null;
        this.state.trailError = null;
        this.clearTrail();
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
