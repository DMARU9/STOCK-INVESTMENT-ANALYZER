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

    var SCHEMA_VERSION = 1;
    // AD-11 登録済みキー。Story 3.3 で条件の保存にのみ使用する。
    var STORAGE_KEY = "sia:v1:screening:conditions";
    var SAVED_VERSION = 1;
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
            if (!/^\d{4}-\d{2}-\d{2}$/.test(value)) {
                return null;
            }
            // Date.parse は 2024-02-30 を 3/1 へ繰り上げるため ISO 往復で暦-day を確認。
            var parsed = new Date(value + "T00:00:00Z");
            if (Number.isNaN(parsed.getTime()) ||
                    parsed.toISOString().slice(0, 10) !== value) {
                return null;
            }
            return value;
        }
        // サーバ DTO は Python float を使う。0x10 等 JS 固有の構文を弾き、
        // 表示・fingerprint は Number() の正規値で統一する。
        // 下限・上限の前後関係はサーバ DTO が検証する。
        if (!/^[+-]?(\d+\.?\d*|\.\d+)(e[+-]?\d+)?$/i.test(value)) {
            return null;
        }
        var number = Number(value);
        if (!isFinite(number)) {
            return null;
        }
        return String(number);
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
        // 同一文言の再代入では AT が再告知しないため、一度空にしてから書く。
        element.textContent = "";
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

    /**
     * Story 3.3: 保存条件 helper 群。
     *
     * - 読み出しは versioned envelope を型検証し、不正なら空配列へフォールバック。
     * - fingerprint は条件を FIELDS 順に正規化した文字列（順序非依存）。
     * - ラベルは条件から決定的に生成し、保存 envelope にも保持する。
     * - 書き込み失敗（利用不可／QuotaExceeded）は例外にせず false を返す。
     */
    function conditionFingerprint(condition) {
        var source = normalizeState({ version: SCHEMA_VERSION, condition: condition }).condition;
        var pairs = [];
        for (var i = 0; i < FIELDS.length; i += 1) {
            if (Object.prototype.hasOwnProperty.call(source, FIELDS[i])) {
                pairs.push(FIELDS[i] + "=" + source[FIELDS[i]]);
            }
        }
        return pairs.join("&");
    }

    var FIELD_LABELS = {
        per_min: "PER 下限",
        per_max: "PER 上限",
        pbr_min: "PBR 下限",
        pbr_max: "PBR 上限",
        roe_min: "ROE 下限",
        period_from: "期間開始",
        period_to: "期間終了",
    };

    function conditionLabel(condition) {
        var source = normalizeState({ version: SCHEMA_VERSION, condition: condition }).condition;
        var parts = [];
        for (var i = 0; i < FIELDS.length; i += 1) {
            if (Object.prototype.hasOwnProperty.call(source, FIELDS[i])) {
                parts.push(FIELD_LABELS[FIELDS[i]] + " " + source[FIELDS[i]]);
            }
        }
        return parts.length ? parts.join(" / ") : "条件なし";
    }

    function storageFrom(win) {
        try {
            return (win && win.localStorage) || null;
        } catch (e) {
            return null;
        }
    }

    /** 破壊された localStorage 値をexception にせず既定（空配列）で返す。 */
    function readSavedConditions(win) {
        var storage = storageFrom(win);
        if (!storage || !storage.getItem) {
            return [];
        }
        try {
            var raw = storage.getItem(STORAGE_KEY);
            if (!raw) {
                return [];
            }
            var parsed = JSON.parse(raw);
            if (!parsed || parsed.version !== SAVED_VERSION ||
                    !Array.isArray(parsed.payload)) {
                return [];
            }
            var items = [];
            var seen = {};
            for (var i = 0; i < parsed.payload.length; i += 1) {
                var item = parsed.payload[i];
                if (!item || typeof item !== "object" || !item.condition) {
                    continue;
                }
                var normalized = normalizeState({
                    version: SCHEMA_VERSION, condition: item.condition,
                }).condition;
                var fingerprint = conditionFingerprint(normalized);
                // 不正な項目は捨て、有効な保存条件は保持する（全破棄でデータを失わない）。
                // fingerprint 不一致／空条件／重複は不正とみなす。
                if (!fingerprint ||
                        (item.fingerprint !== undefined &&
                         item.fingerprint !== fingerprint) ||
                        seen[fingerprint]) {
                    continue;
                }
                seen[fingerprint] = true;
                // ラベルは条件から常に再生成する（改竄された名前を信じない）。
                items.push({
                    label: conditionLabel(normalized),
                    condition: normalized,
                    fingerprint: fingerprint,
                });
            }
            return items;
        } catch (e) {
            return [];
        }
    }

    /** 正常時 true。保存不可でも例外を投げず false を返す（last-known-good 維持）。 */
    function writeSavedConditions(win, items) {
        var storage = storageFrom(win);
        if (!storage || !storage.setItem) {
            return false;
        }
        try {
            storage.setItem(STORAGE_KEY, JSON.stringify({
                version: SAVED_VERSION,
                payload: items,
            }));
            return true;
        } catch (e) {
            return false;
        }
    }

    /** 同一条件（fingerprint 一致）があるか。保存件数は増やさない。 */
    function hasDuplicate(items, condition) {
        var fingerprint = conditionFingerprint(condition);
        for (var i = 0; i < items.length; i += 1) {
            if (items[i].fingerprint === fingerprint) {
                return true;
            }
        }
        return false;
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
        var savedAnnouncement = targetDoc.querySelector(
            "[data-screening-saved-announcement]"
        );
        var chips = form && form.querySelector("[data-screening-saved-chips]");
        var savedList = readSavedConditions(targetWin);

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

        function renderSavedChips() {
            if (!chips) {
                return;
            }
            // 再描画でフォーカス中のチップが消えると body へ飛ぶため復元する。
            var active = targetDoc.activeElement;
            var activeFingerprint = active && active.getAttribute
                ? active.getAttribute("data-saved-chip") : null;
            while (chips.firstChild) {
                chips.removeChild(chips.firstChild);
            }
            var restored = null;
            for (var i = 0; i < savedList.length; i += 1) {
                (function (saved) {
                    var button = targetDoc.createElement("button");
                    button.type = "button";
                    button.className = "chip";
                    button.textContent = saved.label;
                    button.setAttribute("data-saved-chip", saved.fingerprint);
                    button.setAttribute("aria-label", saved.label + " の条件を適用");
                    button.addEventListener("click", function () {
                        var next = store.read();
                        next.condition = saved.condition;
                        next.offset = 0;
                        store.write(next);
                        applyFormValues();
                        publish();
                    });
                    chips.appendChild(button);
                    if (activeFingerprint && saved.fingerprint === activeFingerprint) {
                        restored = button;
                    }
                })(savedList[i]);
            }
            if (restored && restored.focus) {
                restored.focus();
            }
        }

        function saveCondition() {
            if (!form) {
                return;
            }
            if (composing) {
                return;
            }
            var condition = readCondition(form);
            if (conditionFingerprint(condition) === "") {
                announce(savedAnnouncement, "条件を入力してください。");
                return;
            }
            if (hasDuplicate(savedList, condition)) {
                // 保存自体は成功扱い。件数を増やさず、告知を一度だけ出す。
                announce(savedAnnouncement, "同じ条件が保存されています。");
                return;
            }
            var next = savedList.concat([{
                label: conditionLabel(condition),
                condition: normalizeState({
                    version: SCHEMA_VERSION, condition: condition,
                }).condition,
                fingerprint: conditionFingerprint(condition),
            }]);
            if (!writeSavedConditions(targetWin, next)) {
                announce(savedAnnouncement, "条件を保存できませんでした。");
                return;
            }
            savedList = next;
            renderSavedChips();
            announce(savedAnnouncement, "保存しました。");
        }

        function resetConditions() {
            store.write(defaultState());
            applyFormValues();
            syncServerIndicators();
            publish();
            announce(savedAnnouncement, "条件をリセットしました。");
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
        renderSavedChips();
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
        // 他タブが同じ登録キーを更新したら、古いスナップショットで上書きしない。
        targetWin.addEventListener("storage", function (event) {
            if (event && event.key && event.key !== STORAGE_KEY) {
                return;
            }
            savedList = readSavedConditions(targetWin);
            renderSavedChips();
        });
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
            var saveButton = form.querySelector("[data-screening-save]");
            if (saveButton) {
                saveButton.addEventListener("click", saveCondition);
            }
            var resetButton = form.querySelector("[data-screening-reset]");
            if (resetButton) {
                resetButton.addEventListener("click", resetConditions);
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
        STORAGE_KEY: STORAGE_KEY,
        SAVED_VERSION: SAVED_VERSION,
        conditionFingerprint: conditionFingerprint,
        conditionLabel: conditionLabel,
        readSavedConditions: readSavedConditions,
        writeSavedConditions: writeSavedConditions,
        hasDuplicate: hasDuplicate,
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
