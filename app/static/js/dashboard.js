/**
 * ダッシュボード画面ローカルな振る舞い（AD-11）。
 *
 * - Story 1.5: 手動データ取得のクライアント側ジョブ状態機械（サーバ永続化なし）
 * - Story 1.6: ウィジェットの表示／並びのカスタマイズ（localStorage versioned envelope）
 *
 * 読み込み順: htmx → Alpine → app.js（共通）→ dashboard.js。
 * Alpine は defer のため Alpine.data() の登録は `alpine:init` で行う。
 * 並び替えは CSS `order` ではなく既存ノードの appendChild（実 DOM 移動）で行う。
 */

(function () {
    "use strict";

    // ------------------------------------------------------------------
    // Story 1.5: 手動データ取得のクライアント側状態機械.
    // ------------------------------------------------------------------
    var POLL_INTERVAL = "every 30s";
    var POLL_URL = "/fragments/dashboard/job-status?state=running";
    var TERMINAL_STATES = ["success", "failed"];
    var job = {
        mount: null,
        polling: false,
        lastLabel: null,
        terminalReached: false,
    };

    function jobMount() {
        if (!job.mount || !document.contains(job.mount)) {
            job.mount = document.querySelector("[data-job-status]");
        }
        return job.mount;
    }

    function fragment() {
        var mount = jobMount();
        if (!mount) {
            return null;
        }
        // outerHTML swap ではマウント自身が #job-status-fragment になる。
        if (mount.id === "job-status-fragment") {
            return mount;
        }
        return mount.querySelector("#job-status-fragment");
    }

    function badge() {
        var frag = fragment();
        return frag && frag.querySelector("[data-job-badge]");
    }

    function currentState() {
        var frag = fragment();
        var state = frag ? frag.getAttribute("data-job-state") : null;
        setJobState(state);
        return state;
    }

    function disableTrigger() {
        var trigger = fragment() && fragment().querySelector("[data-job-trigger]");
        if (trigger) {
            trigger.disabled = true;
            trigger.setAttribute("aria-disabled", "true");
        }
    }

    function stopPolling() {
        var mount = fragment() || jobMount();
        if (mount) {
            mount.removeAttribute("hx-get");
            mount.removeAttribute("hx-trigger");
            mount.removeAttribute("hx-target");
            mount.removeAttribute("hx-swap");
            if (window.htmx) {
                window.htmx.process(mount);
            }
        }
        job.polling = false;
    }

    function startPolling() {
        var mount = fragment() || jobMount();
        if (!mount || job.polling || job.terminalReached) {
            return;
        }
        disableTrigger();
        mount.setAttribute("hx-get", POLL_URL);
        mount.setAttribute("hx-trigger", POLL_INTERVAL);
        mount.setAttribute("hx-target", "#job-status-fragment");
        mount.setAttribute("hx-swap", "innerHTML");
        if (window.htmx) {
            window.htmx.process(mount);
        }
        job.polling = true;
    }

    /** 成功時に4 widget のフラグメントを既存の hx-get で差し替える。 */
    function refreshWidgets() {
        if (!window.htmx) {
            return;
        }
        var grid = document.querySelector("[data-dashboard]");
        if (!grid) {
            return;
        }
        // 再取得前に aria-busy を true へ戻し、解除カウンタをリセットする。
        document.dispatchEvent(new CustomEvent("sia:dashboard:resync"));
        var bodies = grid.querySelectorAll(".widget-card__body[hx-get]");
        for (var i = 0; i < bodies.length; i += 1) {
            window.htmx.ajax("GET", bodies[i].getAttribute("hx-get"), {
                target: bodies[i],
                swap: "innerHTML",
            });
        }
    }

    /** 新しい状態ラベルが前回と異なる場合だけ aria-live を更新する。 */
    function announceIfChanged() {
        var el = badge();
        if (!el) {
            return;
        }
        var label = el.getAttribute("data-status-label") || el.textContent.trim();
        if (label === job.lastLabel) {
            // 同じ状態のポーリング tick では読み上げない。
            return;
        }
        job.lastLabel = label;
    }

    document.addEventListener("htmx:beforeRequest", function (event) {
        var el = event.detail && event.detail.elt;
        if (el && el.matches && el.matches("[data-job-trigger]")) {
            // Enter 連打でも並列ジョブを開始しない。
            disableTrigger();
            job.terminalReached = false;
            job.lastLabel = null;
            // 同期実行中も 30 秒ごとに状態を再確認する（WS/SSE は使わない）。
            startPolling();
        }
    });

    document.addEventListener("htmx:afterSwap", function (event) {
        var target = event.detail && event.detail.target;
        if (!target || !target.closest || !target.closest("[data-job-status]")) {
            return;
        }
        var state = currentState();
        if (TERMINAL_STATES.indexOf(state) !== -1) {
            job.terminalReached = true;
            stopPolling();
            if (state === "success") {
                refreshWidgets();
            }
        } else if (state === "running") {
            startPolling();
        }

        announceIfChanged();

        // 完了／失敗の確定時のみ tabindex="-1" のバッジへフォーカスを復元する。
        if (job.terminalReached) {
            var el = badge() || (fragment() && fragment().matches("[tabindex='-1']")
                ? fragment() : null);
            if (el && el.focus) {
                el.focus();
            }
        }
    });

    // ------------------------------------------------------------------
    // Story 1.6: ウィジェット表示／並びのカスタマイズ.
    // ------------------------------------------------------------------
    var STORAGE_KEY = "sia:v1:dashboard:widgets";
    var SCHEMA_VERSION = 1;
    // 実 DOM 移動のアンカー。Alt: htmx の差し替え対象を壊さないよう、
    // 初期 HTML のセクションをそのまま container の子として並べ替える。
    var WIDGET_CONTAINER_SELECTOR = "[data-widget-container]";
    var DOM_CACHE = { container: null, document: null };
    var DEFAULT_WIDGETS = [
        { id: "valuation", label: "評価額" },
        { id: "holdings", label: "保有明細" },
        { id: "indices", label: "指数" },
        { id: "news", label: "ニュース" },
        { id: "trigger", label: "データ取得" },
    ];
    var VALID_IDS = DEFAULT_WIDGETS.map(function (w) { return w.id; });

    /**
     * 既定の並び（5要素、order は 0-origin の位置）。を返す。
     * visible は全て true。trigger はヘッダにあるため hidden にしない。
     */
    function defaults() {
        return DEFAULT_WIDGETS.map(function (w, index) {
            return { id: w.id, visible: true, order: index };
        });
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

    /**
     * envelope を検証する。不正なら既定値を返す。
     * version 不一致・未知 id・重複 order・型不正を弾く。
     * at least 1 visible（全非表示は不可）。order は 0..n-1 の連続した並び。
     */
    function validate(envelope) {
        return isValid(envelope) ? envelope.payload.map(function (w) {
            return { id: w.id, visible: w.visible, order: w.order };
        }) : defaults();
    }

    /** envelope が契約を満たすか。他タブ同期では false を「捨てる」意味に使う。 */
    function isValid(envelope) {
        if (!envelope || typeof envelope !== "object" || Array.isArray(envelope)) {
            return false;
        }
        if (envelope.version !== SCHEMA_VERSION) {
            return false;
        }
        var payload = envelope.payload;
        if (!Array.isArray(payload) || payload.length !== DEFAULT_WIDGETS.length) {
            return false;
        }
        var seen = {};
        var orders = {};
        var state = [];
        for (var i = 0; i < payload.length; i += 1) {
            var item = payload[i];
            if (!item || typeof item !== "object" || Array.isArray(item)) {
                return false;
            }
            if (VALID_IDS.indexOf(item.id) === -1 || seen[item.id]) {
                return false;
            }
            if (typeof item.visible !== "boolean") {
                return false;
            }
            if (!Number.isInteger(item.order) || item.order < 0
                    || item.order >= DEFAULT_WIDGETS.length || orders[item.order]) {
                return false;
            }
            seen[item.id] = true;
            orders[item.order] = true;
            state.push(item);
        }
        return state.some(function (s) { return s.visible; });
    }

    /** 保存に成功した last-known-good を保持する（保存失敗時のフォールバック用）。 */
    function EnvelopeStore(initialEnvelope) {
        this.lastKnownGood = initialEnvelope || null;
    }

    /** 有効な並びを検証してから書き込む。失敗しても例外を外へ出さない。 */
    EnvelopeStore.prototype.write = function (widgets) {
        // 生の widgets 配列を保持すると、未確定の DOM 移動が last-known-good へ
        // 別名で混入する。必ずスナップショットをコピーして保持する。
        var snapshot = widgets.map(function (w) {
            return { id: w.id, visible: w.visible, order: w.order };
        });
        var envelope = { version: SCHEMA_VERSION, payload: snapshot };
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

    /** widget を格納するコンテナを解決する（htmx swap で入れ替わっても再解決）。 */
    function widgetContainer() {
        var el = DOM_CACHE.container;
        if (!el || DOM_CACHE.document !== document || !document.contains(el)) {
            el = document.querySelector(WIDGET_CONTAINER_SELECTOR)
                || document.querySelector("[data-dashboard]");
            DOM_CACHE.container = el || null;
            DOM_CACHE.document = document;
        }
        return DOM_CACHE.container;
    }

    /** data-widget-id から実 DOM ノードを探す（再生成しない）。 */
    function widgetElement(id) {
        var container = widgetContainer();
        if (!container || !container.querySelectorAll) {
            return null;
        }
        var elements = container.querySelectorAll("[data-widget-id]");
        for (var i = 0; i < elements.length; i += 1) {
            if (elements[i].getAttribute("data-widget-id") === id) {
                return elements[i];
            }
        }
        return null;
    }

    /**
     * 保存済み order に従って既存ノードを appendChild で並べ替える。
     * ノードを再利用するため hx-get 属性と htmx の事件購読は維持され、
     * 視覚順＝DOM 順＝Tab 順になる。非表示 widget も DOM に残す
     * （hidden 属性で Tab 順序から除外）。フォーカスは appendChild 前後で
     * 同一ノードが保たれるため維持される。
     */
    function applyDomOrder(widgets) {
        var container = widgetContainer();
        if (!container || !container.appendChild) {
            return;
        }
        var active = document.activeElement;
        var ordered = widgets.slice().sort(function (a, b) {
            return a.order - b.order;
        });
        for (var i = 0; i < ordered.length; i += 1) {
            var el = widgetElement(ordered[i].id);
            if (el) {
                container.appendChild(el);
            }
        }
        // 同一ノードを動かすため通常はフォーカスは残るが、環境差に備えて明示的に復元する。
        if (active && active !== document.activeElement
                && document.contains(active) && active.focus) {
            active.focus();
        }
    }

    // 現在の grid の component。他タブの保存を反映するときに状態を差し替える。
    var activeComponent = null;

    /**
     * Alpine component: ダッシュボードの表示／並び状態。
     *
     * - DOM の破壊的再生成（x-for）は使わず、初期 HTML の骨格ノードを
     *   appendChild で並べ替える（CSS order 不使用）。DOM 順＝視覚順＝Tab 順。
     * - htmx の hx-get / フラグメント差し替えは既存ノードを動かすだけなので維持。
     * - 非表示 widget は `hidden` + `disabled` で Tab 順序から除外する。
     * - Space で掴み → ArrowUp/Down で移動（即時 DOM 反映）→ Enter 確定／Esc 取消。
     * - polite は並び替え完了時のみ1回更新する。
     */
    function dashboardWidgets() {
        var store = new EnvelopeStore();
        // 初期値を last-known-good として扱い、Esc で確実に戻せるようにする。
        store.lastKnownGood = { version: SCHEMA_VERSION, payload: store.read() };
        var initial = store.read();
        for (var i = 0; i < initial.length; i += 1) {
            setSharedVisibility(initial[i].id, initial[i].visible);
        }
        // 再訪時: 保存済み order に従って初期 HTML のノードを実 DOM で並べる。
        applyDomOrder(initial);
        var component = {
            widgets: initial,
            grabbed: null,
            pendingOrder: null,
            announcement: "",

            /** 全 widget の表示状態を共有ストアへ反映する。 */
            syncSharedState: function () {
                for (var i = 0; i < this.widgets.length; i += 1) {
                    setSharedVisibility(this.widgets[i].id, this.widgets[i].visible);
                }
            },

            /**
             * 他タブが保存した envelope を反映する（storage イベント経由）。
             * 未確定の掴みは破棄し、告知はしない（利用者の操作ではないため）。
             */
            syncFromStorage: function (newValue) {
                var envelope = null;
                try {
                    envelope = newValue ? JSON.parse(newValue) : null;
                } catch (err) {
                    envelope = null;
                }
                // parseable だが契約違反の envelope も捨てる。validate() の
                // 既定値フォールバックを通すと利用者の設定が失われるため。
                var incoming = isValid(envelope) ? envelope.payload : null;
                // 不正な値は捨て、現在の状態を維持する（既定値へ戻すと他タブの
                // 一時的な壊れた書込で利用者の設定が失われる）。
                if (!incoming) {
                    return;
                }
                if (this.grabbed) {
                    this.grabbed = null;
                    this.pendingOrder = null;
                }
                this.widgets = incoming;
                store.lastKnownGood = {
                    version: SCHEMA_VERSION,
                    payload: this.widgets.map(function (w) {
                        return { id: w.id, visible: w.visible, order: w.order };
                    }),
                };
                this.syncSharedState();
                applyDomOrder(this.widgets);
                this.announcement = "";
            },

            /** 並び順（order）でソートした widget リスト。 */
            ordered: function () {
                return this.widgets.slice().sort(function (a, b) {
                    return a.order - b.order;
                });
            },

            /** id から widget を探す（参照を返すため直接更新できる）。 */
            find: function (id) {
                for (var i = 0; i < this.widgets.length; i += 1) {
                    if (this.widgets[i].id === id) {
                        return this.widgets[i];
                    }
                }
                return null;
            },

            /** id の日本語表示名。 */
            label: function (id) {
                for (var i = 0; i < DEFAULT_WIDGETS.length; i += 1) {
                    if (DEFAULT_WIDGETS[i].id === id) {
                        return DEFAULT_WIDGETS[i].label;
                    }
                }
                return id;
            },

            /**
             * 同じ文言の連続移動でも polite が発火するよう、
             * 一度空にしてから次の描画で設定する。
             */
            announce: function (message) {
                var self = this;
                this.announcement = "";
                if (window.Alpine && window.Alpine.nextTick) {
                    window.Alpine.nextTick(function () {
                        self.announcement = message;
                    });
                } else {
                    this.announcement = message;
                }
            },

            /** 告知用の 1-origin 位置（視覚順＝Tab 順に合わせて可視のみ数える）。 */
            announcePosition: function (id) {
                var visible = this.ordered().filter(function (w) { return w.visible; });
                var list = visible.length ? visible : this.ordered();
                for (var i = 0; i < list.length; i += 1) {
                    if (list[i].id === id) {
                        return i + 1;
                    }
                }
                return 0;
            },

            /** widget が非表示かどうか。 */
            isHidden: function (id) {
                var w = this.find(id);
                return w ? !w.visible : false;
            },

            /** 表示中の widget 数。 */
            visibleCount: function () {
                return this.widgets.filter(function (w) { return w.visible; }).length;
            },

            /** 掴んでいる widget かどうか（スタイル用）。 */
            isGrabbed: function (id) {
                return this.grabbed === id;
            },

            /** Space: 掴む／離す。説明：「Space で掴み、矢印キーで移動」。 */
            toggleGrab: function (id, event) {
                if (event) {
                    event.preventDefault();
                }
                if (this.grabbed === id) {
                    this.grabbed = null;
                    return;
                }
                // 別 widget を掴み直す前に、未確定の移動を last-known-good へ戻す。
                if (this.grabbed) {
                    this.cancel(this.grabbed);
                }
                this.grabbed = id;
                this.pendingOrder = this.orderKey();
            },

            /** 現在の order（掴み開始時との変化検知用）。 */
            orderKey: function () {
                return this.ordered().map(function (w) {
                    return w.id + ":" + w.order;
                }).join(",");
            },

            /** ArrowUp/Down: 掴んでいる widget を1つ移動（即時反映、アニメなし）。 */
            move: function (id, delta) {
                if (this.grabbed !== id) {
                    return;
                }
                // 非表示 widget は visual/Tab 順序に無いため、者可視間で移動する。
                var list = this.ordered().filter(function (w) { return w.visible; });
                var index = -1;
                for (var i = 0; i < list.length; i += 1) {
                    if (list[i].id === id) {
                        index = i;
                        break;
                    }
                }
                var target = index + delta;
                if (index === -1 || target < 0 || target >= list.length) {
                    return;
                }
                var other = list[target];
                var moved = list[index];
                var tmp = moved.order;
                moved.order = other.order;
                other.order = tmp;
                // 実 DOM を即時並べ替える（視覚順＝DOM 順＝Tab 順）。
                applyDomOrder(this.widgets);
            },

            /** Enter: 確定して保存し、polite で1回だけ告知する。 */
            commit: function (id, event) {
                if (event) {
                    event.preventDefault();
                }
                if (this.grabbed !== id) {
                    return;
                }
                var changed = this.pendingOrder !== this.orderKey();
                this.grabbed = null;
                this.pendingOrder = null;
                if (!changed) {
                    return;
                }
                var saved = store.write(this.widgets);
                if (saved) {
                    var message = this.label(id) + "を" + this.announcePosition(id) + "番目に移動しました";
                    this.announce(message);
                } else {
                    // 保存失敗: last-known-good にフォールバックして画面は崩さない。
                    this.widgets = store.read();
                    this.syncSharedState();
                    applyDomOrder(this.widgets);
                }
            },

            /** Esc: 直前の last-known-good へ戻す（告知なし）。 */
            cancel: function (id, event) {
                if (event) {
                    event.preventDefault();
                }
                if (this.grabbed !== id) {
                    return;
                }
                this.grabbed = null;
                this.pendingOrder = null;
                this.widgets = store.read();
                this.syncSharedState();
                applyDomOrder(this.widgets);
                this.announcement = "";
            },

            /** 表示／非表示切替。最後の1件は消せない。保存は即時。 */
            toggleVisible: function (id, event) {
                if (event) {
                    event.preventDefault();
                }
                var w = this.find(id);
                if (!w) {
                    return;
                }
                if (w.visible && this.visibleCount() <= 1) {
                    return;
                }
                // 未確定の移動がある場合は先に取り消し、表示切替の保存に混ぜない。
                if (this.grabbed) {
                    this.cancel(this.grabbed);
                    w = this.find(id);
                }
                var hiding = w.visible;
                var active = document.activeElement;
                w.visible = !w.visible;
                this.syncSharedState();
                applyDomOrder(this.widgets);
                // 自分を非表示にすると focused 要素が body へ落ちる。
                // 直後の可視 widget の表示ボタンへ focus を退避させる。
                if (hiding && active) {
                    var next = this.ordered().filter(function (item) {
                        return item.visible;
                    })[0];
                    if (next) {
                        var nextEl = widgetElement(next.id);
                        var nextBtn = nextEl && nextEl.querySelector("[data-widget-visible]");
                        if (nextBtn && nextBtn.focus) {
                            nextBtn.focus();
                        }
                    }
                }
                // 表示切替は完了時に announce しない（polite は並び替えのみ）。
                if (!store.write(this.widgets)) {
                    this.widgets = store.read();
                    this.syncSharedState();
                    applyDomOrder(this.widgets);
                }
            },

            /** マウス用: 1つ上へ（Space を経由せず直接実行して保存）。 */
            moveUp: function (id) {
                this.moveByButton(id, -1);
            },

            /** マウス用: 1つ下へ。 */
            moveDown: function (id) {
                this.moveByButton(id, 1);
            },

            /** ボタン操作: 移動 → 保存 → polite 告知（キーボードと同じ遷移）。 */
            moveByButton: function (id, delta) {
                var list = this.ordered().filter(function (w) { return w.visible; });
                var index = -1;
                for (var i = 0; i < list.length; i += 1) {
                    if (list[i].id === id) {
                        index = i;
                        break;
                    }
                }
                var target = index + delta;
                if (index === -1 || target < 0 || target >= list.length) {
                    return;
                }
                var other = list[target];
                var moved = list[index];
                var tmp = moved.order;
                moved.order = other.order;
                other.order = tmp;
                applyDomOrder(this.widgets);
                var saved = store.write(this.widgets);
                if (saved) {
                    var message = this.label(id) + "を" + this.announcePosition(id) + "番目に移動しました";
                    this.announce(message);
                } else {
                    this.widgets = store.read();
                    this.syncSharedState();
                    applyDomOrder(this.widgets);
                }
            },

            /** キーパス操作のキーハンドラ（x-on:keydown から呼び出す）。 */
            onKeydown: function (id, event) {
                // 子ボタン（移動／表示／掴み）のキー操作はネイティブの click に委ねる。
                // ここでは section 自身にフォーカスがある場合だけ操作を処理する。
                var target = event.target;
                if (target && target.getAttribute) {
                    // 掴みボタンはキーパス操作のアンカーなので section と同じ扱い。
                    // それ以外の子ボタン（↑/↓/表示）はネイティブ click に委ねる。
                    if (!target.hasAttribute("data-widget-id")
                            && !(target.hasAttribute("data-widget-grip")
                                 && target.getAttribute("data-widget-grip") === id)) {
                        return;
                    }
                }
                var key = event.key;
                if (key === " " || key === "Spacebar") {
                    this.toggleGrab(id, event);
                } else if (key === "ArrowUp") {
                    if (this.grabbed === id) {
                        event.preventDefault();
                        this.move(id, -1);
                    }
                } else if (key === "ArrowDown") {
                    if (this.grabbed === id) {
                        event.preventDefault();
                        this.move(id, 1);
                    }
                } else if (key === "Enter") {
                    this.commit(id, event);
                } else if (key === "Escape" || key === "Esc") {
                    this.cancel(id, event);
                }
            },
        };
        activeComponent = component;
        return component;
    }

    // 他タブが同じキーを書き換えたら、開いているタブの状態・DOM・ヘッダを同期する。
    // 自分の書込では storage イベントは発火しないため、二重適用は起きない。
    window.addEventListener("storage", function (event) {
        if (!event || event.key !== STORAGE_KEY || event.newValue === null || !activeComponent) {
            return;
        }
        activeComponent.syncFromStorage(event.newValue);
    });

    // ヘッダの取得トリガとグリッドの proxy で表示状態を共有する。
    // キーは widget id で、未登録（初期）は表示扱い。
    var sharedWidgetState = {};
    // ヘッダは grid の x-data 外にあるため、保存済み設定を初期化で読み込む。
    // Alpine.store の state は reactive proxy なので、生の object を直接更新しても
    // ヘッダの x-bind は再評価されない。必ず proxy 経由で書き込む。
    var sharedVisibleProxy = null;

    function setSharedVisibility(id, visible) {
        sharedWidgetState[id] = visible;
        if (sharedVisibleProxy && sharedVisibleProxy.state) {
            sharedVisibleProxy.state[id] = visible;
        }
    }

    /** ヘッダの job-status バインド用（Alpine が無い画面でも安全）。 */
    function isWidgetVisible(id) {
        return sharedWidgetState[id] !== false;
    }

    /**
     * trigger widget を非表示にしていても、job が進行中／完了直後はヘッダの
     * 告知を保持する。Alpine ストア経由で header の x-bind を再評価させる。
     */
    function setJobState(state) {
        if (sharedVisibleProxy && sharedVisibleProxy.state) {
            sharedVisibleProxy.state.jobState = state;
        }
    }

    function jobAnnouncementActive() {
        var store = window.Alpine && window.Alpine.store
            ? window.Alpine.store("dashboardWidgets") : null;
        var state = store && store.state ? store.state.jobState : null;
        return state === "running" || state === "success" || state === "failed";
    }

    // Alpine は defer で読み込まれるため、登録は alpine:init で行う。
    document.addEventListener("alpine:init", function () {
        if (window.Alpine && window.Alpine.data) {
            window.Alpine.data("dashboardWidgets", dashboardWidgets);
        }
        if (window.Alpine && window.Alpine.store) {
            sharedVisibleProxy = window.Alpine.store("dashboardWidgets", {
                state: sharedWidgetState,
                visible: isWidgetVisible,
                jobAnnouncementActive: jobAnnouncementActive,
            });
            // ヘッダの初期描画は grid の x-data より前に行われるため、
            // 保存済み visibility をここで同期してから proxy を確立する。
            var saved = readEnvelope();
            for (var i = 0; i < saved.length; i += 1) {
                setSharedVisibility(saved[i].id, saved[i].visible);
            }
        }
    });

    // Node プローブ／テストから検証できるよう、内部関数を公開する（ブラウザ動作には不要）。
    if (typeof module !== "undefined" && module.exports) {
        module.exports = {
            STORAGE_KEY: STORAGE_KEY,
            SCHEMA_VERSION: SCHEMA_VERSION,
            defaults: defaults,
            validate: validate,
            dashboardWidgets: dashboardWidgets,
            applyDomOrder: applyDomOrder,
            widgetElement: widgetElement,
            EnvelopeStore: EnvelopeStore,
            isWidgetVisible: isWidgetVisible,
            DEFAULT_WIDGETS: DEFAULT_WIDGETS,
            jobHelpers: {
                startPolling: startPolling,
                stopPolling: stopPolling,
                currentState: currentState,
                refreshWidgets: refreshWidgets,
                announceIfChanged: announceIfChanged,
                state: job,
                isTerminal: function (s) { return TERMINAL_STATES.indexOf(s) !== -1; },
            },
        };
    }
})();
