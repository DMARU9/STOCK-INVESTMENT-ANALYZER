/**
 * スクリーニング画面の条件入力・結果操作（Story 3.1）。
 *
 * - 条件・並び順は versioned envelope（`sia:v1:screening:state`）として
 *   メモリ上で保持する（この Story では localStorage save はしない）。
 * - フィルタ欄の Enter は IME 合成中は無視する（`compositionstart/end` + keyCode 229）。
 * - 条件適用後は結果件数へフォーカスを戻す（キーボード操作の連続性）。
 * - aria-sort のトグルはマウス／キーボード（Enter / Space）で動作し、
 *   表示矢印は Unicode の ▲ / ▼ を使う。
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

    /** versioned envelope を検証して正規化する（不正なら既定値）。 */
    function normalizeState(value) {
        if (!value || typeof value !== "object" || value.version !== SCHEMA_VERSION) {
            return defaultState();
        }
        var condition = {};
        for (var i = 0; i < FIELDS.length; i += 1) {
            var field = FIELDS[i];
            var raw = value.condition && value.condition[field];
            if (raw !== undefined && raw !== null && String(raw).trim() !== "") {
                condition[field] = String(raw).trim();
            }
        }
        var sort = value.sort && SORT_KEYS.indexOf(value.sort.key) !== -1
            ? {
                key: value.sort.key,
                direction: value.sort.direction === "desc" ? "desc" : "asc",
            }
            : defaultState().sort;
        var offset = Number(value.offset);
        if (!isFinite(offset) || offset < 0) {
            offset = 0;
        }
        return { version: SCHEMA_VERSION, condition: condition, sort: sort, offset: offset };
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

    /** aria-sort 属性と矢印表示を更新する。 */
    function applySortIndicator(button, key, direction) {
        var isActive = button.getAttribute("data-sort-key") === key;
        button.setAttribute("aria-sort", isActive
            ? (direction === "desc" ? "descending" : "ascending")
            : "none");
        button.textContent = button.getAttribute("data-sort-label") ||
            (button.textContent || "").replace(/[\s▲▼]+$/, "");
        if (isActive) {
            button.textContent += direction === "desc" ? " ▼" : " ▲";
        }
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

    function install(doc, win) {
        var targetDoc = doc || (typeof document !== "undefined" ? document : null);
        var targetWin = win || (typeof window !== "undefined" ? window : null);
        if (!targetDoc || !targetWin) {
            return;
        }
        var store = createStore();
        targetWin.screeningStore = store;
        targetWin.focusScreeningCount = focusScreeningCount;
        // hx-vals="js:..." は文字列ではなくオブジェクトを要求する。
        targetWin.screeningQuery = function () {
            return buildQueryObject(store.read());
        };

        var form = targetDoc.querySelector("[data-screening-form]");
        var container = targetDoc.querySelector("[data-screening-container]");
        var composing = false;

        function publish() {
            if (!targetWin.htmx) {
                return;
            }
            if (container) {
                container.dataset.screeningFocusPending = "1";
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
        }
    }

    var api = {
        SCHEMA_VERSION: SCHEMA_VERSION,
        FIELDS: FIELDS,
        SORT_KEYS: SORT_KEYS,
        MAX_PAGE_SIZE: MAX_PAGE_SIZE,
        defaultState: defaultState,
        normalizeState: normalizeState,
        createStore: createStore,
        buildQuery: buildQuery,
        buildQueryObject: buildQueryObject,
        toggleSort: toggleSort,
        applySortIndicator: applySortIndicator,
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
