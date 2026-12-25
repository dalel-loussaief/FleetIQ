/** @odoo-module **/

/**
 * Assistant FleetIQ (interface de chat OWL).
 *
 * Ce composant est volontairement « mince » : il ne contient AUCUNE logique
 * métier ni appel à un service IA externe. Il envoie simplement le texte saisi
 * à la route Odoo ``/fleet_iq/chat`` (voir controllers/controllers.py) et
 * affiche la réponse calculée par règles côté serveur.
 *
 * Pour la soutenance : c'est la preuve d'un chatbot déterministe, explicable et
 * sécurisé (aucune donnée transmise hors de la stack, pas de ML).
 */

import { Component, useRef, useState } from "@odoo/owl";
import { _t } from "@web/core/l10n/translation";
import { useService } from "@web/core/utils/hooks";

const WELCOME =
    "Bonjour ! Je suis l'assistant FleetIQ. Posez-moi une question sur la " +
    "flotte, les missions, les incidents, le stock, la facturation, la " +
    "synchronisation Big Data ou la position d'un véhicule (ex. « Où est VEH-001 ? »).";

export class FleetAssistant extends Component {
    setup() {
        this.rpc = useService("rpc");
        this.messagesRef = useRef("messages");
        this.state = useState({
            messages: [{ role: "assistant", text: _t(WELCOME), error: false }],
            input: "",
            loading: false,
            suggestions: [
                "Combien de missions en retard ?",
                "Où est VEH-001 ?",
                "Alertes de stock",
                "État de la synchronisation",
                "Chiffre d'affaires facturé",
            ],
        });
    }

    /** Envoie une question au backend via RPC Odoo (/fleet_iq/chat).
     *  Gère l'état « en cours » (indicateur de frappe), l'historique local des
     *  messages et l'affichage d'une éventuelle erreur réseau.
     */
    async send(text) {
        const message = String(text ?? this.state.input).trim();
        if (!message || this.state.loading) {
            return;
        }
        this.state.messages.push({ role: "user", text: message, error: false });
        this.state.input = "";
        this.state.loading = true;
        this.scrollToBottom();
        try {
            const result = await this.rpc("/fleet_iq/chat", { message });
            this.state.messages.push({
                role: "assistant",
                text: result.answer || _t("Je n'ai pas de réponse pour le moment."),
                error: false,
            });
            if (result.suggestions && result.suggestions.length) {
                this.state.suggestions = result.suggestions;
            }
        } catch (error) {
            this.state.messages.push({
                role: "assistant",
                text: _t("Erreur : %s", error.message || String(error)),
                error: true,
            });
        } finally {
            this.state.loading = false;
            this.scrollToBottom();
        }
    }

    onKeydown(event) {
        if (event.key === "Enter" && !event.shiftKey) {
            event.preventDefault();
            this.send();
        }
    }

    scrollToBottom() {
        requestAnimationFrame(() => {
            const element = this.messagesRef.el;
            if (element) {
                element.scrollTop = element.scrollHeight;
            }
        });
    }

    clearConversation() {
        this.state.messages = [
            { role: "assistant", text: _t(WELCOME), error: false },
        ];
        this.state.input = "";
    }
}

FleetAssistant.template = "fleet_equipment.Assistant";
