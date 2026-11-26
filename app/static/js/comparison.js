/**
 * 比較リストのクライアント側状態（Story 2.4）。
 *
 * - 比較対象を `sia:v1:stock_detail:comparison` versioned envelope で保持する。
 * - キーパス操作（Space 掴み → ArrowUp/ArrowDown 移動 → Enter 確定 / Escape 取消）。
 * - 変更時に `comparison:changed` を dispatch し、htmx フラグメントを再取得する。
 *
 * 読み込み順: htmx → Alpine → app.js → dashboard.js → comparison.js。
 * Alpine は defer のため Alpine.data() の登録は `alpine:init` で行う。
 */

(function () {
    "use strict";

    var STORAGE_KEY = "sia:v1:stock_detail:comparison";
    var SCHEMA_VERSION = 1;
    var MAX_SYMBOLS = 100;
    // JPX 銘柄コード（例: 7203.T）または EDINET sec_code（例: 1000001）。
    var SYMBOL_PATTERN = /^[0-9]{4}(\.[A-Z]{1,2})?$|^[0-9]{7}$/;
    var DEFAULT_SYMBOLS = [];

    function defaults() {
        return [];
    }

    /**
     * 比較対象の canonical 形。JPX コードの `.T` 接尾辞を除く。
     *
     * チャート API は `7203.T` を要求するが、ファンダメンタルの
     * StockCodeMapping は `7203` で照合するため、比較 state は素のコードで
     * 統一する（案内は `7203.T` でも受け付ける）。
     */
    function canonicalSymbol(value) {
        var normalized = String(value || "").trim().toUpperCase();
        var jpx = /^([0-9]{4})\.[A-Z]{1,2}$/.exec(normalized);
        return jpx ? jpx[1] : normalized;
    }

    /** 入力値を検証して配列へ正規化する（重複排除・順序保持）。 */
    function normalizeSymbols(values) {
        if (!Array.isArray(values)) {
            return null;
        }
        var seen = Object.create(null);
        var result = [];
        for (var i = 0; i < values.length; i += 1) {
            var value = values[i];
            if (typeof value !== "string" || !SYMBOL_PATTERN.test(value)) {
                return null;
            }
            var key = canonicalSymbol(value);
            if (!SYMBOL_PATTERN.test(key) || seen[key]) {
                return null;
            }
            seen[key] = true;
            result.push(key);
        }
        return result;
    }

    /** localStorage から信頼できない入力を型検証して読み出す。 */
    function readEnvelope() {
        var raw;
        try {
            raw = window.localStorage.getItem(STORAGE_KEY);
        } catch (err) {
            return defaults();
        }
        if (!raw) {
            return defaults();
        }
        var parsed;
        try {
            parsed = JSON.parse(raw);
        } catch (err) {
            return defaults();
        }
        return validate(parsed);
    }

    function validate(envelope) {
        if (!isValid(envelope)) {
            return defaults();
        }
        return normalizeSymbols(envelope.payload) || defaults();
    }

    /** envelope が契約を満たすか。他タブ同期では false を「捨てる」意味に使う。 */
    function isValid(envelope) {
        if (!envelope || typeof envelope !== "object" || Array.isArray(envelope)) {
            return false;
        }
        if (envelope.version !== SCHEMA_VERSION) {
            return false;
        }
        var symbols = normalizeSymbols(envelope.payload);
        return symbols !== null && symbols.length <= MAX_SYMBOLS;
    }

    /** 保存に成功した last-known-good を保持する（保存失敗時のフォールバック用）。 */
    function EnvelopeStore(initialEnvelope) {
        this.lastKnownGood = initialEnvelope || null;
    }

    /** 有効な比較リストを検証してから書き込む。失敗しても例外を外へ出さない。 */
    EnvelopeStore.prototype.write = function (symbols) {
        var normalized = normalizeSymbols(symbols);
        if (normalized === null || normalized.length > MAX_SYMBOLS) {
            return false;
        }
        var envelope = {
            version: SCHEMA_VERSION,
            payload: normalized.slice(),
        };
        try {
            window.localStorage.setItem(STORAGE_KEY, JSON.stringify(envelope));
            this.lastKnownGood = envelope;
            return true;
        } catch (err) {
            // QuotaExceeded / プライベートモードでも画面は継続する。
            return false;
        }
    };

    /** last-known-good か既定値を返す（書込失敗時の読み出し）。 */
    EnvelopeStore.prototype.read = function () {
        if (this.lastKnownGood) {
            return validate(this.lastKnownGood);
        }
        return readEnvelope();
    };

    var store = new EnvelopeStore();
    var activeComponent = null;
    var lastEmittedSignature = "";

    function signature(symbols) {
        return symbols.join("\u0000");
    }

    function publish() {
        if (!activeComponent) {
            return;
        }
        var symbols = activeComponent.symbols.slice();
        var current = signature(symbols);
        if (current === lastEmittedSignature) {
            return;
        }
        lastEmittedSignature = current;
        // htmx の `from:body` は document.body のリスナで購読するため、window
        // 発行だと届かない（DOM イベントは target から親へ伝播する）。
        var root = typeof window !== "undefined" ? window : global;
        var doc = root.document || (global.document || {});
        var target = doc.body || root;
        target.dispatchEvent(
            new CustomEvent("comparison:changed", {
                detail: { symbols: symbols },
            })
        );
    }

    // htmx の hx-vals から参照する現在の比較対象（カンマ区切り）。
    window.comparisonSymbols = function () {
        if (!activeComponent) {
            return store.read().join(",");
        }
        return activeComponent.symbols.join(",");
    };

    function isAddable(component) {
        var value = canonicalSymbol(component.draft);
        return SYMBOL_PATTERN.test(value)
            && component.symbols.indexOf(value) === -1
            && component.symbols.length < MAX_SYMBOLS;
    }

    function comparisonApp() {
        var component = {
            symbols: store.read(),
            draft: "",
            status: "",
            grabbed: null,
            canAdd: false,

            init: function () {
                activeComponent = this;
                lastEmittedSignature = signature(this.symbols);
                var self = this;
                this.canAdd = isAddable(this);
                if (typeof this.$watch === "function") {
                    this.$watch("draft", function () {
                        self.canAdd = isAddable(self);
                    });
                }
            },

            announce: function (message) {
                this.status = message;
            },

            /** 追加・除去後も入力フォームへフォーカスを戻す（フォーカス維持）。 */
            focusInput: function () {
                var self = this;
                var focus = function () {
                    if (!self.$root) {
                        return;
                    }
                    var input = self.$root.querySelector("[data-fundamentals-input]");
                    if (input) {
                        input.focus();
                    }
                };
                if (typeof this.$nextTick === "function") {
                    this.$nextTick(focus);
                } else {
                    focus();
                }
            },

            /** IME 合成中（日本語入力確定前）の Enter を比較追加として扱わない. */
            onInputKeydown: function (event) {
                if (!event || event.key !== "Enter") {
                    return;
                }
                if (event.isComposing || event.keyCode === 229) {
                    return;
                }
                event.preventDefault();
                this.add();
            },

            add: function () {
                var value = canonicalSymbol(this.draft);
                if (!SYMBOL_PATTERN.test(value) || this.symbols.indexOf(value) !== -1
                        || this.symbols.length >= MAX_SYMBOLS) {
                    this.announce("有効な銘柄コードを入力してください。");
                    return;
                }
                var next = this.symbols.concat([value]);
                if (!store.write(next)) {
                    this.announce("保存に失敗しました。");
                    return;
                }
                this.symbols = store.read();
                this.draft = "";
                this.announce(value + " を比較に追加しました。");
                this.focusInput();
                publish();
            },

            remove: function (index) {
                if (index < 0 || index >= this.symbols.length) {
                    return;
                }
                var removed = this.symbols[index];
                var next = this.symbols.filter(function (_, i) { return i !== index; });
                if (!store.write(next)) {
                    this.announce("保存に失敗しました。");
                    return;
                }
                this.symbols = store.read();
                this.announce(removed + " を比較から除去しました。");
                this.focusInput();
                publish();
            },

            /** キーパス操作のキーハンドラ（x-on:keydown から呼び出す）。 */
            onKeydown: function (index, event) {
                if (!event) {
                    return;
                }
                var key = event.key;
                if (key === " " || key === "Spacebar") {
                    event.preventDefault();
                    this.grabbed = this.grabbed === index ? null : index;
                    this.announce(
                        this.grabbed === null ? "移動を取り消しました。" : "並び替えを開始しました。"
                    );
                } else if (key === "ArrowUp" && this.grabbed === index) {
                    event.preventDefault();
                    this.move(index, -1);
                } else if (key === "ArrowDown" && this.grabbed === index) {
                    event.preventDefault();
                    this.move(index, 1);
                } else if (key === "Enter" && this.grabbed === index) {
                    event.preventDefault();
                    this.commit();
                } else if (key === "Escape" || key === "Esc" || key === "Delete") {
                    // 並び替え中は取消、そうでなければ比較から除去。
                    event.preventDefault();
                    if (this.grabbed !== null) {
                        this.cancel();
                    } else {
                        this.remove(index);
                    }
                }
            },

            move: function (index, delta) {
                var target = index + delta;
                if (target < 0 || target >= this.symbols.length) {
                    return;
                }
                var next = this.symbols.slice();
                var item = next[index];
                next[index] = next[target];
                next[target] = item;
                // 並びは temporary な DOM 状態として保持し、Enter で永続化する。
                this.symbols = next;
                this.grabbed = target;
                this.announce(item + "を" + (target + 1) + "番目に移動しました。");
                publish();
            },

            commit: function () {
                store.write(this.symbols);
                this.symbols = store.read();
                this.grabbed = null;
                this.announce("並びを確定しました。");
            },

            cancel: function () {
                this.symbols = store.read();
                this.grabbed = null;
                this.announce("並び替えを取り消しました。");
            },
        };
        activeComponent = component;
        return component;
    }

    function registerAlpine() {
        if (!window.Alpine || !window.Alpine.data) {
            return;
        }
        window.Alpine.data("comparisonApp", comparisonApp);
    }

    document.addEventListener("alpine:init", registerAlpine);
    registerAlpine();

    // 他タブが同じキーを書き換えたら、自分の状態とフラグメントを同期する。
    window.addEventListener("storage", function (event) {
        if (!event || event.key !== STORAGE_KEY || !activeComponent) {
            return;
        }
        var parsed = null;
        if (event.newValue !== null) {
            try {
                parsed = JSON.parse(event.newValue);
            } catch (err) {
                return;
            }
        }
        var next = event.newValue === null ? defaults() : validate(parsed);
        if (signature(next) !== signature(activeComponent.symbols)) {
            activeComponent.symbols = next;
            activeComponent.grabbed = null;
            publish();
        }
    });

    if (typeof module !== "undefined" && module.exports) {
        module.exports = {
            STORAGE_KEY: STORAGE_KEY,
            SCHEMA_VERSION: SCHEMA_VERSION,
            SYMBOL_PATTERN: SYMBOL_PATTERN,
            MAX_SYMBOLS: MAX_SYMBOLS,
            defaults: defaults,
            normalizeSymbols: normalizeSymbols,
            isValid: isValid,
            validate: validate,
            EnvelopeStore: EnvelopeStore,
            comparisonApp: comparisonApp,
        };
    }
})();
