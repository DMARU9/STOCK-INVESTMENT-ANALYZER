/**
 * スクリーニング画面の条件入力・結果操作（Story 3.2）。
 *
 * - 条件・並び順・ページ位置は versioned envelope としてメモリ上で保持し、
 *   URL クエリ（limit / offset / 条件 / sort_by / sort_dir）と双方向に同期する
 *   （localStorage は触らない）。`replaceState` で URL を更新し、初期化時と
 *   popstate（ブラウザ Back）時に URL から state を復元する。
 * - フィルタ欄の Enter は IME 合成中は無視する（`compositionstart/end` + keyCode 229）。
 * - 条件適用後／ソート／ページャで結果件数へフォーカスを戻す。
 * - aria-sort のトグルはマウス／キーボード（Enter / Space）で動作し、
 *   表示矢印は Unicode の ▲ / ▼ を使う（サーバ描画も同じ実値）。
 *
 * Node probe から require できるよう module.exports を公開する。
 */
(function (root) {
    "use strict";

    // 本 Story では localStorage へ保存しない（登録キーの使用は後続 Story）。
    var SCHEMA_VERSION = 1;
    var FIELDS = [
        "per_min",
        "per_max",
        "pbr_min",
        "pbr_max",
        "roe_min",
        "period_from",
        "period_to",
    ];
    var SORT_KEYS = ["symbol", "period_end_date", "price", "per", "pbr", "roe"];
    var MAX_PAGE_SIZE = 100;

    function defaultState() {
        return {
            version: SCHEMA_VERSION,
            condition: {},
            sort: { key: "symbol", direction: "asc" },
            offset: 0,
        };
    }

    /** 不正な条件値は状態に載せない（サーバの 400/422 を防ぐ）。 */
    function validConditionValue(field, raw) {
        var value = String(raw === undefined || raw === null ? "" : raw).trim();
        if (value === "") {
            return null;
        }
        if (field === "period_from" || field === "period_to") {
            return /^\d{4}-\d{2}-\d{2}$/.test(value) ? value : null;
        }
        var number = Number(value);
        if (!isFinite(number)) {
            return null;
        }
        // 下限・上限の前後関係はサーバ DTO が検証する。ここでは数値であることのみ担保する。
        return value;
    }

    /** versioned envelope を検証して正規化する（不正なら既定値）。 */
    function normalizeState(value) {
        if (!value || typeof value !== "object" || value.version !== SCHEMA_VERSION) {
            return defaultState();
        }
        var condition = {};
        for (var i = 0; i < FIELDS.length; i += 1) {
            var field = FIELDS[i];
            var checked = validConditionValue(field, value.condition && value.condition[field]);
            if (checked !== null) {
                condition[field] = checked;
            }
        }
        var sort = value.sort && SORT_KEYS.indexOf(value.sort.key) !== -1
            ? {
                key: value.sort.key,
                direction: value.sort.direction === "desc" ? "desc" : "asc",
            }
            : defaultState().sort;
        var offset = Number(value.offset);
        if (!isFinite(offset) || offset < 0 || Math.floor(offset) !== offset) {
            offset = 0;
        }
        return { version: SCHEMA_VERSION, condition: condition, sort: sort, offset: offset };
    }

    /** URL クエリ文字列（先頭の ? は任意）から state を復元する。 */
    function stateFromQuery(query) {
        var params = {};
        var raw = String(query || "").replace(/^\?/, "");
        if (raw === "") {
            return defaultState();
        }
        var pairs = raw.split("&");
        for (var i = 0; i < pairs.length; i += 1) {
            var pair = pairs[i];
            if (!pair) {
                continue;
            }
            var at = pair.indexOf("=");
            var key = at === -1 ? pair : pair.slice(0, at);
            var value = at === -1 ? "" : pair.slice(at + 1);
            try {
                params[decodeURIComponent(key)] = decodeURIComponent(value.replace(/\+/g, " "));
            } catch (e) {
                // 不正なエスケープは無視する（既定値へフォールバック）。
            }
        }
        var condition = {};
        for (var f = 0; f < FIELDS.length; f += 1) {
            var field = FIELDS[f];
            if (Object.prototype.hasOwnProperty.call(params, field)) {
                var rawValue = String(params[field]).trim();
                if (rawValue !== "") {
                    condition[field] = rawValue;
                }
            }
        }
        var value = {
            version: SCHEMA_VERSION,
            condition: condition,
            sort: { key: params.sort_by, direction: params.sort_dir },
            offset: params.offset === undefined ? 0 : params.offset,
        };
        return normalizeState(value);
    }

    /** state を URL クエリ文字列へシリアライズする（sort は既定値を省略）。 */
    function stateToQuery(state) {
        var normalized = normalizeState(state);
        var pairs = [];
        for (var i = 0; i < FIELDS.length; i += 1) {
            var field = FIELDS[i];
            if (Object.prototype.hasOwnProperty.call(normalized.condition, field)) {
                pairs.push(encodeURIComponent(field) + "=" +
                    encodeURIComponent(normalized.condition[field]));
            }
        }
        pairs.push("limit=" + MAX_PAGE_SIZE);
        pairs.push("offset=" + normalized.offset);
        if (normalized.sort.key !== "symbol" ||
                normalized.sort.direction !== "asc") {
            pairs.push("sort_by=" + encodeURIComponent(normalized.sort.key));
            pairs.push("sort_dir=" + encodeURIComponent(normalized.sort.direction));
        }
        return pairs.join("&");
    }

    /** メモリ上に versioned envelope を保持する Store（永続化しない）。 */
    function createStore(initial) {
        var state = normalizeState(initial);
        return {
            read: function () {
                return normalizeState(state);
            },
            write: function (value) {
                state = normalizeState(value);
                return true;
            },
        };
    }

    /** hx-vals=js が要求するパラメータオブジェクトを組み立てる（空値は送らない）。 */
    function buildQueryObject(state) {
        var normalized = normalizeState(state);
        var params = {};
        for (var i = 0; i < FIELDS.length; i += 1) {
            var field = FIELDS[i];
            if (Object.prototype.hasOwnProperty.call(normalized.condition, field)) {
                params[field] = normalized.condition[field];
            }
        }
        params.limit = MAX_PAGE_SIZE;
        params.offset = normalized.offset;
        params.sort_by = normalized.sort.key;
        params.sort_dir = normalized.sort.direction;
        return params;
    }

    /** 条件をクエリパラメータ文字列へ変換する（Node probe / 供用向け）。 */
    function buildQuery(state) {
        var params = buildQueryObject(state);
        var pairs = [];
        for (var field in params) {
            if (Object.prototype.hasOwnProperty.call(params, field)) {
                pairs.push(encodeURIComponent(field) + "=" +
                    encodeURIComponent(params[field]));
            }
        }
        return pairs.join("&");
    }

    /** 入力要素から condition を読み取る（IME 中は呼び出されない）。 */
    function readCondition(form) {
        var condition = {};
        var inputs = form.querySelectorAll("[data-filter-input]");
        for (var i = 0; i < inputs.length; i += 1) {
            var input = inputs[i];
            var value = String(input.value || "").trim();
            if (value !== "") {
                condition[input.name] = value;
            }
        }
        return condition;
    }

    /** aria-sort 属性（th）と矢印表示・accessibility name を更新する。 */
    function applySortIndicator(button, key, direction) {
        var isActive = button.getAttribute("data-sort-key") === key;
        var value = isActive
            ? (direction === "desc" ? "descending" : "ascending")
            : "none";
        // ARIA では aria-sort は columnheader (th) にのみ許可される。
        var header = button.parentNode;
        if (header && header.tagName && header.tagName.toLowerCase() === "th") {
            header.setAttribute("aria-sort", value);
        } else {
            button.setAttribute("aria-sort", value);
        }
        var label = button.getAttribute("data-sort-label") ||
            (button.textContent || "").replace(/[\s▲▼]+$/, "");
        button.textContent = label;
        var arrow = "";
        if (isActive) {
            arrow = direction === "desc" ? " ▼" : " ▲";
            button.textContent += arrow;
        }
        // 静的な aria-label が矢印をマスクするため、方向を名前にも含める。
        var baseLabel = button.getAttribute("aria-label") || label;
        if (baseLabel.indexOf(" ▲") !== -1 || baseLabel.indexOf(" ▼") !== -1) {
            baseLabel = baseLabel.replace(/[ ▲▼]+$/, "");
        }
        button.setAttribute("aria-label", baseLabel + arrow);
    }

    /** 現在の並び順をトグルする（同じキーなら昇降を反転、別キーなら昇順）。 */
    function toggleSort(state, key) {
        var normalized = normalizeState(state);
        if (SORT_KEYS.indexOf(key) === -1) {
            return normalized;
        }
        var direction = normalized.sort.key === key && normalized.sort.direction === "asc"
            ? "desc"
            : "asc";
        normalized.sort = { key: key, direction: direction };
        normalized.offset = 0;
        return normalized;
    }

    /** 結果件数要素へフォーカスを戻す。 */
    function focusScreeningCount() {
        var container = document.querySelector("[data-screening-container]");
        if (!container || !container.dataset.screeningFocusPending) {
            return;
        }
        container.dataset.screeningFocusPending = "";
        var count = container.querySelector("[data-screening-count]");
        if (count) {
            count.focus();
        }
    }

    function announce(element, message) {
        if (!element) {
            return;
        }
        element.textContent = message;
    }

    /** 告知は件数要素とは別の live region へ書き、件数表示を保持する。 */
    function announcementTarget(container) {
        if (!container) {
            return null;
        }
        return container.querySelector("[data-screening-announcement]") || null;
    }

    /** 取得中はコンテナを aria-busy=true にし、完了で false へ戻す。 */
    function setBusy(container, busy) {
        if (container) {
            container.setAttribute("aria-busy", busy ? "true" : "false");
        }
    }

    function install(doc, win) {
        var targetDoc = doc || (typeof document !== "undefined" ? document : null);
        var targetWin = win || (typeof window !== "undefined" ? window : null);
        if (!targetDoc || !targetWin) {
            return;
        }
        // URL が情報源。初期化時に復元し、以降は store -> URL を replaceState で同期。
        var store = createStore(stateFromQuery(targetWin.location.search));
        targetWin.screeningStore = store;
        targetWin.focusScreeningCount = focusScreeningCount;
        // hx-vals="js:..." は文字列ではなくオブジェクトを要求する。
        targetWin.screeningQuery = function () {
            return buildQueryObject(store.read());
        };

        var form = targetDoc.querySelector("[data-screening-form]");
        var container = targetDoc.querySelector("[data-screening-container]");
        var composing = false;

        function writeUrl() {
            if (!targetWin.history || !targetWin.history.replaceState) {
                return;
            }
            var query = stateToQuery(store.read());
            targetWin.history.replaceState(
                targetWin.history.state, "",
                targetWin.location.pathname + (query ? "?" + query : "") +
                    targetWin.location.hash
            );
        }

        function applyFormValues() {
            if (!form) {
                return;
            }
            var condition = store.read().condition;
            var inputs = form.querySelectorAll("[data-filter-input]");
            for (var i = 0; i < inputs.length; i += 1) {
                var name = inputs[i].name;
                inputs[i].value = Object.prototype.hasOwnProperty.call(condition, name)
                    ? condition[name] : "";
            }
        }

        function syncServerIndicators() {
            if (!container) {
                return;
            }
            var state = store.read();
            var buttons = container.querySelectorAll("[data-sort-key]");
            for (var i = 0; i < buttons.length; i += 1) {
                if (!buttons[i].getAttribute("data-sort-label")) {
                    buttons[i].setAttribute(
                        "data-sort-label",
                        buttons[i].textContent.replace(/[\s▲▼]+$/, "")
                    );
                }
                applySortIndicator(buttons[i], state.sort.key, state.sort.direction);
            }
        }

        function publish() {
            writeUrl();
            if (!targetWin.htmx) {
                return;
            }
            if (container) {
                container.dataset.screeningFocusPending = "1";
                setBusy(container, true);
                var sort = store.read().sort;
                announce(announcementTarget(container),
                    "取得中: " + sort.key + " " + sort.direction);
            }
            targetWin.htmx.trigger(targetDoc.body, "screening:filter");
        }

        function apply() {
            if (!form) {
                return;
            }
            var next = store.read();
            next.condition = readCondition(form);
            next.offset = 0;
            store.write(next);
            publish();
        }

        // 初期状態: URL -> 入力欄と表示トグルへ反映。
        // 初回フラグメント取得は hx-trigger="load" が hx-vals を読むため、
        // ここでは再取得しない。
        // URL に不正値／既定の sort が残っていても state は正規化済みなので、
        // 表示と URL を一致させる（初期 fetch の hx-vals にも正規化値が渡る）。
        writeUrl();
        applyFormValues();
        syncServerIndicators();
        if (targetDoc.addEventListener) {
            targetDoc.addEventListener("htmx:afterSettle", function (event) {
                if (!container || !event.target || !event.target.closest ||
                        !event.target.closest("[data-screening-container]")) {
                    return;
                }
                setBusy(container, false);
                var sort = store.read().sort;
                announce(announcementTarget(container),
                    sort.key + " " + sort.direction + " で並び替えました");
            });
        }
        targetWin.addEventListener("popstate", function () {
            store.write(stateFromQuery(targetWin.location.search));
            applyFormValues();
            syncServerIndicators();
            if (targetWin.htmx) {
                if (container) {
                    container.dataset.screeningFocusPending = "1";
                    setBusy(container, true);
                }
                targetWin.htmx.trigger(targetDoc.body, "screening:filter");
            }
        });

        if (form) {
            var applyButton = form.querySelector("[data-screening-apply]");
            if (applyButton) {
                applyButton.addEventListener("click", apply);
            }
            var inputs = form.querySelectorAll("[data-filter-input]");
            for (var i = 0; i < inputs.length; i += 1) {
                (function (input) {
                    input.addEventListener("compositionstart", function () {
                        composing = true;
                    });
                    input.addEventListener("compositionend", function () {
                        composing = false;
                    });
                    input.addEventListener("keydown", function (event) {
                        if (event.key !== "Enter" || composing ||
                                event.isComposing || event.keyCode === 229) {
                            return;
                        }
                        event.preventDefault();
                        apply();
                    });
                })(inputs[i]);
            }
        }

        if (container) {
            container.addEventListener("click", function (event) {
                var target = event.target;
                if (!target || typeof target.getAttribute !== "function") {
                    return;
                }
                var sortKey = target.getAttribute("data-sort-key");
                if (sortKey) {
                    var next = toggleSort(store.read(), sortKey);
                    store.write(next);
                    var buttons = container.querySelectorAll("[data-sort-key]");
                    for (var i = 0; i < buttons.length; i += 1) {
                        if (!buttons[i].getAttribute("data-sort-label")) {
                            buttons[i].setAttribute(
                                "data-sort-label",
                                buttons[i].textContent.replace(/[\s▲▼]+$/, "")
                            );
                        }
                        applySortIndicator(
                            buttons[i], next.sort.key, next.sort.direction
                        );
                    }
                    publish();
                    return;
                }
                if (target.hasAttribute("data-pager-next") ||
                        target.hasAttribute("data-pager-prev")) {
                    var state = store.read();
                    state.offset = parseInt(target.getAttribute("data-offset"), 10) || 0;
                    store.write(state);
                    publish();
                    return;
                }
                if (target.hasAttribute("data-screening-edit-conditions")) {
                    var firstInput = form && form.querySelector("[data-filter-input]");
                    if (firstInput) {
                        firstInput.focus();
                    }
                }
            });

            // 行の Enter 選択（<a href="/stocks/{code}?..."> を辿る）。
            container.addEventListener("keydown", function (event) {
                var target = event.target;
                if (!target || typeof target.getAttribute !== "function") {
                    return;
                }
                if (event.key !== "Enter" || event.isComposing ||
                        event.keyCode === 229) {
                    return;
                }
                // フォーカスは <tr> 自身（tabindex=0）またはリンクの子要素。
                // closest() は祖先しか見ないため、行自身からは子孫リンクを引く。
                var link = target.closest
                    ? target.closest("[data-screening-row-link]")
                    : null;
                if (!link && target.getAttribute("data-screening-row") &&
                        target.querySelector) {
                    link = target.querySelector("[data-screening-row-link]");
                }
                if (link && link.getAttribute("href")) {
                    event.preventDefault();
                    targetWin.location.href = link.getAttribute("href");
                }
            });
        }
    }

    var api = {
        SCHEMA_VERSION: SCHEMA_VERSION,
        FIELDS: FIELDS,
        SORT_KEYS: SORT_KEYS,
        MAX_PAGE_SIZE: MAX_PAGE_SIZE,
        defaultState: defaultState,
        normalizeState: normalizeState,
        stateFromQuery: stateFromQuery,
        stateToQuery: stateToQuery,
        createStore: createStore,
        buildQuery: buildQuery,
        buildQueryObject: buildQueryObject,
        toggleSort: toggleSort,
        applySortIndicator: applySortIndicator,
        focusScreeningCount: focusScreeningCount,
        announce: announce,
        install: install,
    };

    if (typeof module !== "undefined" && module.exports) {
        module.exports = api;
    }
    if (root) {
        root.siaScreening = api;
    }

    if (typeof document !== "undefined") {
        if (document.readyState === "loading") {
            document.addEventListener("DOMContentLoaded", function () {
                install(document, window);
            });
        } else {
            install(document, window);
        }
    }
})(typeof globalThis !== "undefined" ? globalThis : this);
