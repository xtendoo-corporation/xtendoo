import {
    Component,
    onWillUnmount,
    useEffect,
    useExternalListener,
    useRef,
    useState,
} from "@odoo/owl";
import {_t} from "@web/core/l10n/translation";
import {browser} from "@web/core/browser/browser";
import {useService} from "@web/core/utils/hooks";
import {deserializeDateTime} from "@web/core/l10n/dates";
import {parseSafeMarkdown} from "./safe_markdown.esm";
import {ACCEPT, MAX_FILES, fileIcon, formatSize} from "./chat_service.esm";

/** Renders parsed markdown blocks using only t-esc (no HTML injection path). */
export class SafeText extends Component {
    static template = "xtd_ai.SafeText";
    static props = {text: {type: String, optional: true}};

    get blocks() {
        return parseSafeMarkdown(this.props.text || "");
    }
}

export function formatChatDate(value) {
    try {
        return deserializeDateTime(value).toLocaleString({
            hour: "2-digit",
            minute: "2-digit",
            day: "2-digit",
            month: "2-digit",
        });
    } catch {
        return "";
    }
}

/** Small own logo (inline SVG in the templates): a chat bubble with a sparkle. */
export class ChatLogo extends Component {
    static template = "xtd_ai.Logo";
    static props = {size: {type: Number, optional: true}};
}

/** Opens the preview dialog of a «Sugerencia de mejora» (own conversations only). */
export async function openFeedback(orm, action, conversationId, messageId) {
    const dialog = await orm.call("xtd.ai.feedback.wizard", "action_xtd_ai_open", [
        conversationId || false,
        messageId || false,
    ]);
    await action.doAction(dialog);
}

/** "⋯" menu: confirmation toggle, suggestion (+ optionally "new conversation"). */
export class ChatMenu extends Component {
    static template = "xtd_ai.Menu";
    static props = {showNew: {type: Boolean, optional: true}};

    setup() {
        this.chat = useService("xtd_ai.chat");
        this.orm = useService("orm");
        this.action = useService("action");
        this.state = useState(this.chat.state);
        this.ui = useState({open: false});
        this.root = useRef("root");
        useExternalListener(window, "click", (ev) => {
            if (this.ui.open && this.root.el && !this.root.el.contains(ev.target)) {
                this.ui.open = false;
            }
        });
    }

    get confirmHelp() {
        return this.state.settings.forced
            ? _t("Tu administrador exige confirmación para todas las acciones.")
            : "";
    }

    toggle() {
        this.ui.open = !this.ui.open;
    }

    onToggleConfirm(ev) {
        this.chat.setConfirmWrites(ev.target.checked);
    }

    async onNew() {
        this.ui.open = false;
        await this.chat.newConversation();
    }

    async onFeedback() {
        this.ui.open = false;
        await openFeedback(this.orm, this.action, this.state.conversationId);
    }
}

/**
 * Messages, empty state with suggestion chips, confirmation cards and the input bar
 * of the conversation held by the chat service. Shared by the floating window and the
 * app. A closed conversation is read-only: no input, no actionable cards.
 */
export class ChatConversation extends Component {
    static template = "xtd_ai.ChatConversation";
    static components = {SafeText, ChatLogo};
    static props = {};

    setup() {
        this.chat = useService("xtd_ai.chat");
        this.state = useState(this.chat.state);
        this.orm = useService("orm");
        this.action = useService("action");
        this.listRef = useRef("list");
        this.inputRef = useRef("input");
        this.fileRef = useRef("file");
        this.accept = ACCEPT;
        this.voice = useState({status: "idle"}); // idle | recording | transcribing
        this._recorder = null;
        this._stream = null;
        this._timer = null;
        onWillUnmount(() => this.stopVoice(true));
        useEffect(
            () => {
                const el = this.listRef.el;
                if (el) {
                    el.scrollTop = el.scrollHeight;
                }
            },
            () => [this.state.messages.length, this.state.runningRunId]
        );
        useEffect(
            () => this.autoGrow(),
            () => [this.state.draft]
        );
    }

    get isReadOnly() {
        return this.state.conversationState !== "open";
    }

    get showEmpty() {
        return !this.state.loading && !this.state.messages.length;
    }

    get uploading() {
        return this.state.attachments.some((a) => a.uploading);
    }

    get canSend() {
        return (
            !this.isReadOnly &&
            (Boolean(this.state.draft.trim()) ||
                this.state.attachments.some((a) => a.id)) &&
            !this.uploading &&
            !this.state.runningRunId &&
            !this.state.busy
        );
    }

    get canAttach() {
        return (
            !this.isReadOnly &&
            !this.state.busy &&
            this.state.attachments.length < MAX_FILES
        );
    }

    get showBanner() {
        return Boolean(this.state.banner) && !this.isReadOnly;
    }

    /** «Esto debería mejorar» under an answer of the assistant. */
    async onFeedback(message) {
        await openFeedback(
            this.orm,
            this.action,
            this.state.conversationId,
            message.id
        );
    }

    formatDate(value) {
        return formatChatDate(value);
    }

    fileIcon(mimetype) {
        return fileIcon(mimetype);
    }

    fileSize(bytes) {
        return formatSize(bytes);
    }

    autoGrow() {
        const el = this.inputRef.el;
        if (el) {
            el.style.height = "auto";
            el.style.height = `${Math.min(el.scrollHeight, 140)}px`;
        }
    }

    actionStateLabel(action) {
        if (action.state === "pending" && !action.actionable) {
            return _t("Pendiente (conversación cerrada, ya no se puede confirmar)");
        }
        return {
            pending: _t("Pendiente"),
            confirmed: _t("Hecho"),
            cancelled: _t("Cancelada"),
            expired: _t("Caducada"),
            failed: _t("Fallida"),
        }[action.state];
    }

    async onSend() {
        if (!this.canSend) {
            return;
        }
        try {
            await this.chat.send();
        } catch {
            // The service restored the draft and the attachments; the error is shown
        } finally {
            this.syncInput();
        }
    }

    /**
     * Mirror the draft into the textarea. t-model alone is not enough when the
     * draft is cleared in the same frame it was typed (fast typing or paste then
     * Enter): Owl never rendered the typed value, sees no change and leaves the
     * old text in the box.
     */
    syncInput() {
        const el = this.inputRef.el;
        if (el && el.value !== this.state.draft) {
            el.value = this.state.draft;
            this.autoGrow();
        }
    }

    async onChip(chip) {
        if (this.isReadOnly) {
            return;
        }
        if (chip.send) {
            try {
                await this.chat.send(chip.text);
            } catch {
                // Error already shown by the service
            }
            return;
        }
        this.state.draft = chip.text;
        if (chip.attach && this.fileRef.el) {
            this.fileRef.el.click();
        } else if (this.inputRef.el) {
            this.inputRef.el.focus();
        }
    }

    /**
     * Record links open inside the web client (no reload), so the chat window
     * stays. Ctrl/Cmd/Shift+click keep the browser default (new tab or window).
     */
    onRecordClick(ev, ref) {
        if (ev.ctrlKey || ev.metaKey || ev.shiftKey || ev.button !== 0) {
            return;
        }
        if (!ref.model || !ref.id) {
            return;
        }
        ev.preventDefault();
        this.chat.openRef(ref);
    }

    onKeydown(ev) {
        if (ev.key === "Enter" && !ev.shiftKey && !ev.isComposing) {
            ev.preventDefault();
            this.onSend();
        }
    }

    // ------------------------------------------------------------------
    // Voice dictation: record (MediaRecorder) -> server transcribes -> text in
    // the composer for the user to review. The audio is never kept.
    // ------------------------------------------------------------------
    get voiceAvailable() {
        return Boolean(this.state.settings.voice) && Boolean(window.MediaRecorder);
    }

    get canDictate() {
        return (
            !this.isReadOnly &&
            this.voice.status !== "transcribing" &&
            (this.voice.status === "recording" ||
                (!this.state.runningRunId && !this.state.busy))
        );
    }

    get micTitle() {
        if (this.voice.status === "recording") {
            return _t("Parar y transcribir");
        }
        if (this.voice.status === "transcribing") {
            return _t("Transcribiendo…");
        }
        return _t("Dictar por voz");
    }

    async onMicClick() {
        if (this.voice.status === "recording") {
            this.stopVoice(false);
        } else if (this.voice.status === "idle" && this.canDictate) {
            await this.startVoice();
        }
    }

    async startVoice() {
        this.state.error = null;
        try {
            this._stream = await navigator.mediaDevices.getUserMedia({audio: true});
        } catch {
            this.state.error = _t(
                "No se puede acceder al micrófono. Revisa el permiso del navegador (requiere HTTPS o localhost)."
            );
            return;
        }
        const chunks = [];
        const recorder = new MediaRecorder(this._stream);
        this._recorder = recorder;
        recorder.ondataavailable = (ev) => ev.data.size && chunks.push(ev.data);
        recorder.onstop = () => {
            const type = recorder.mimeType || "audio/webm";
            this.releaseMic();
            if (this._discard || !chunks.length) {
                this.voice.status = "idle";
                return;
            }
            this.transcribe(new Blob(chunks, {type}));
        };
        this._discard = false;
        recorder.start();
        this.voice.status = "recording";
        // Hard stop so a forgotten recording can't grow past the server limit
        this._timer = setTimeout(() => this.stopVoice(false), 120000);
    }

    stopVoice(discard) {
        clearTimeout(this._timer);
        this._discard = discard;
        if (this._recorder && this._recorder.state !== "inactive") {
            this._recorder.stop();
        } else {
            this.releaseMic();
        }
    }

    releaseMic() {
        if (this._stream) {
            this._stream.getTracks().forEach((t) => t.stop());
        }
        this._stream = null;
        this._recorder = null;
    }

    async transcribe(blob) {
        this.voice.status = "transcribing";
        try {
            const ext = blob.type.includes("ogg")
                ? ".ogg"
                : blob.type.includes("mp4")
                ? ".m4a"
                : ".webm";
            const form = new FormData();
            form.append("csrf_token", odoo.csrf_token);
            form.append("audio", blob, `voz${ext}`);
            const response = await browser.fetch("/xtd_ai/chat/transcribe", {
                method: "POST",
                body: form,
            });
            const data = await response.json();
            if (!response.ok || data.error) {
                throw new Error(data.error || _t("No se pudo transcribir el audio."));
            }
            if (data.text) {
                const current = this.state.draft.trim();
                this.state.draft = current ? `${current} ${data.text}` : data.text;
            } else {
                this.state.error = _t("No se ha entendido nada. Prueba a hablar más cerca.");
            }
            this.syncInput();
            if (this.inputRef.el) {
                this.inputRef.el.focus();
            }
        } catch (error) {
            this.state.error = error.message;
        } finally {
            this.voice.status = "idle";
        }
    }

    onAttachClick() {
        if (this.canAttach && this.fileRef.el) {
            this.fileRef.el.click();
        }
    }

    async onFilesSelected(ev) {
        const files = Array.from(ev.target.files || []);
        ev.target.value = "";
        await this.chat.addFiles(files);
    }
}
