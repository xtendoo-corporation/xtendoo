import {onMounted, reactive, useState} from "@odoo/owl";
import {rpc} from "@web/core/network/rpc";
import {user} from "@web/core/user";
import {patch} from "@web/core/utils/patch";
import {xtdAiChatService} from "@xtd_ai/js/chat_service.esm";
import {ChatConversation} from "@xtd_ai/js/chat_conversation.esm";

export const SKILL_RE = /^\/([a-z0-9][a-z0-9-]{1,30})(?:\s+([\s\S]*))?$/;
const PARTIAL_RE = /^\/([a-z0-9-]*)$/;

/**
 * "/command free text" -> {command, text}, only when the command is one of the
 * skills offered to the user (a message that merely starts with a slash stays a
 * plain message). Pure function: tested without the service.
 */
export function parseSkillText(text, skills) {
    const match = SKILL_RE.exec((text || "").trim());
    if (!match || !skills.some((s) => s.command === match[1])) {
        return null;
    }
    return {command: match[1], text: (match[2] || "").trim()};
}

/** Skills whose command starts with what the user typed after the slash. */
export function filterSkills(draft, skills) {
    const match = PARTIAL_RE.exec(draft || "");
    if (!match) {
        return [];
    }
    return skills.filter((s) => s.command.startsWith(match[1]));
}

patch(xtdAiChatService, {
    start() {
        const service = super.start(...arguments);
        const skills = reactive({list: [], loaded: false, loading: null});
        service.skills = skills;
        service.ensureSkills = async () => {
            if (skills.loaded) {
                return;
            }
            if (!skills.loading) {
                skills.loading = rpc("/xtd_ai/chat/skills", {
                    company_ids: user.activeCompanies.map((c) => c.id),
                })
                    .then((list) => {
                        skills.list = Array.isArray(list) ? list : [];
                    })
                    .catch(() => {
                        skills.list = [];
                    })
                    .finally(() => {
                        skills.loaded = true;
                        skills.loading = null;
                    });
            }
            await skills.loading;
        };
        service.parseSkill = (text) => parseSkillText(text, skills.list);
        return service;
    },
});

patch(ChatConversation.prototype, {
    setup() {
        super.setup(...arguments);
        this.skillUi = useState({index: 0, dismissedFor: null});
        onMounted(() => this.chat.ensureSkills());
    },

    get skillSuggestions() {
        const draft = this.state.draft || "";
        if (this.isReadOnly || this.skillUi.dismissedFor === draft) {
            return [];
        }
        return filterSkills(draft, this.chat.skills.list);
    },

    pickSkill(skill) {
        this.state.draft = `/${skill.command} `;
        this.skillUi.index = 0;
        this.syncInput();
        if (this.inputRef.el) {
            this.inputRef.el.focus();
        }
    },

    async onSend() {
        await this.chat.ensureSkills();
        return super.onSend(...arguments);
    },

    onKeydown(ev) {
        const suggestions = this.skillSuggestions;
        if (suggestions.length && !ev.isComposing) {
            const last = suggestions.length - 1;
            if (ev.key === "ArrowDown") {
                ev.preventDefault();
                this.skillUi.index = this.skillUi.index >= last ? 0 : this.skillUi.index + 1;
                return;
            }
            if (ev.key === "ArrowUp") {
                ev.preventDefault();
                this.skillUi.index = this.skillUi.index <= 0 ? last : this.skillUi.index - 1;
                return;
            }
            if (ev.key === "Escape") {
                ev.preventDefault();
                this.skillUi.dismissedFor = this.state.draft;
                return;
            }
            const picked = suggestions[Math.min(this.skillUi.index, last)];
            const exact = this.state.draft === `/${picked.command}`;
            if (ev.key === "Tab" || (ev.key === "Enter" && !ev.shiftKey && !exact)) {
                ev.preventDefault();
                this.pickSkill(picked);
                return;
            }
        }
        return super.onKeydown(...arguments);
    },
});
