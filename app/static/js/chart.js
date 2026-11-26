/**
 * 銘柄詳細チャートの単一アダプタ。
 *
 * Lightweight Charts の `createChart()` はこのファイル内でのみ呼ぶ。
 * 8 タイムフレームは 7 本の API 系列と 4h のクライアント側集約で賄い、
 * API / スキーマには変更を加えない。キーボード操作・ツールチップ・テキスト
 * 代替テーブル・ aria-label を同じデータから更新する。
 */

(function (global) {
    "use strict";

    var TIMEFRAMES = ["1m", "5m", "15m", "30m", "1h", "4h", "1d", "1wk"];
    var NO_DATA_MESSAGE = "この時間足のデータはありません。";
    var ERROR_MESSAGE = "データ取得に失敗しました。";
    var API_TIMEFRAME = { "4h": "1h" };
    var BARS_PER_4H = 4;
    var CHART_HEIGHT = 320;
    var CHART_WIDTH_FALLBACK = 360;

    function apiTimeframe(timeframe) {
        return API_TIMEFRAME[timeframe] || timeframe;
    }

    function endpoint(symbol, timeframe) {
        return "/api/v1/chart/" + encodeURIComponent(symbol) + "/" + apiTimeframe(timeframe);
    }

    /**
     * 1h バーを 4 本ずつ集約して 4h バーを作る（ adapter 内部に閉じ込める ）。
     * 注: 配列位置で区切るため、途中開始や欠損があると暦の 4 時間境界と
     * ずれ得る。完全に揃ったグループのみ採用し、端数は落とすことで
     * 不正なバーを出さないようにしている（境界ベースの集約は将来課題）。
     */
    function aggregate4h(points) {
        var result = [];
        for (var i = 0; i < points.length; i += BARS_PER_4H) {
            var group = points.slice(i, i + BARS_PER_4H);
            if (group.length < BARS_PER_4H) {
                break;  // 端数のグループは partial bar として破棄する
            }
            var high = -Infinity;
            var low = Infinity;
            var volume = null;
            for (var j = 0; j < group.length; j += 1) {
                var point = group[j];
                if (point.high > high) {
                    high = point.high;
                }
                if (point.low < low) {
                    low = point.low;
                }
                if (typeof point.volume === "number" && isFinite(point.volume)) {
                    volume = (volume === null ? 0 : volume) + point.volume;
                }
            }
            result.push({
                time: group[0].time,
                open: group[0].open,
                high: high,
                low: low,
                close: group[group.length - 1].close,
                volume: volume,
            });
        }
        return result;
    }

    function preparePoints(timeframe, points) {
        var list = Array.isArray(points) ? points : [];
        if (timeframe === "4h") {
            return aggregate4h(list);
        }
        return list.slice();
    }

    function library(globalObject) {
        var lib = (globalObject || global).LightweightCharts;
        if (!lib || typeof lib.createChart !== "function") {
            throw new Error("Lightweight Charts 5.3.0 が読み込まれていません。");
        }
        return lib;
    }

    /**
     * チャート生成の唯一の入口。壮大な分岐を持たず、全タブがこの関数を通る。
     * `host` は DOM ノード、`points` は OHLCVPoint[]。
     */
    function createChart(host, points, options) {
        var lib = library((options || {}).global || global);
        var settings = options || {};
        var config = {
            width: host.clientWidth || CHART_WIDTH_FALLBACK,
            height: settings.height || CHART_HEIGHT,
            layout: { background: { color: "#FFFFFF" }, textColor: "#1B2430" },
            grid: { vertLines: { color: "#EEF1F5" }, horzLines: { color: "#EEF1F5" } },
            crosshair: { mode: 0 },
            timeScale: { timeVisible: true, secondsVisible: false },
            rightPriceScale: { borderColor: "#D9DEE6" },
        };
        var chart = lib.createChart(host, config);
        var series = chart.addSeries ? chart.addSeries(lib.CandlestickSeries, {}) : chart.addCandlestickSeries({});
        series.setData(points);
        chart.timeScale().fitContent();
        return {
            chart: chart,
            series: series,
            points: points,
            times: points.map(function (point) { return point.time; }),
        };
    }

    function formatNumber(value) {
        if (value === null || value === undefined || !isFinite(value)) {
            return "—";
        }
        return String(value);
    }

    function pointLabel(point) {
        if (!point) {
            return "";
        }
        return (
            "期間 " + point.time +
            " 始値 " + formatNumber(point.open) +
            " 高値 " + formatNumber(point.high) +
            " 安値 " + formatNumber(point.low) +
            " 終値 " + formatNumber(point.close) +
            " 出来高 " + formatNumber(point.volume)
        );
    }

    function tooltipText(point) {
        if (!point) {
            return "";
        }
        return point.time + " / 終値 " + formatNumber(point.close) + " / 出来高 " + formatNumber(point.volume);
    }

    function controller() {
        return {
            timeframe: "1h",
            points: [],
            times: [],
            selected: 0,
            chart: null,
            requestSeq: 0,
        };
    }

    /** crosshair を 1 点だけ動かす（hover と同じ情報を共有する）。 */
    function moveCrosshair(state, delta) {
        if (!state.points.length) {
            return state.selected;
        }
        var next = Math.max(0, Math.min(state.selected + delta, state.points.length - 1));
        state.selected = next;
        var point = state.points[next];
        var time = state.times && state.times[next] !== undefined
            ? state.times[next]
            : point.time;
        if (state.chart && state.chart.chart && state.chart.chart.setCrosshairPosition) {
            state.chart.chart.setCrosshairPosition(point.close, time, state.chart.series);
        }
        return next;
    }

    function onKeydown(state, event) {
        if (!event || (event.key !== "ArrowLeft" && event.key !== "ArrowRight")) {
            return false;
        }
        if (event.isComposing || event.keyCode === 229) {
            return false;
        }
        event.preventDefault();
        moveCrosshair(state, event.key === "ArrowRight" ? 1 : -1);
        return true;
    }

    function setBusy(panel, busy) {
        if (panel && panel.setAttribute) {
            panel.setAttribute("aria-busy", busy ? "true" : "false");
        }
    }

    function showMessage(panel, messageNode, message, role) {
        setBusy(panel, false);
        if (messageNode) {
            messageNode.textContent = message;
            if (messageNode.setAttribute) {
                messageNode.setAttribute("role", role);
            }
            if (messageNode.removeAttribute) {
                messageNode.removeAttribute("hidden");
            }
        }
    }

    function showNoData(panel, messageNode) {
        showMessage(panel, messageNode, NO_DATA_MESSAGE, "status");
    }

    /** 実障害（HTTP エラー・Network・ライブラリ例外）は no-data と区別する。 */
    function showError(panel, messageNode, error) {
        if (typeof console !== "undefined" && console.error) {
            console.error("chart: data fetch/render failed", error);
        }
        showMessage(panel, messageNode, ERROR_MESSAGE, "alert");
    }

    /** 旧チャートを破棄してから次を描く（同一コンテナへの積み上がりを防ぐ）。 */
    function disposeChart(state) {
        if (state.chart && state.chart.chart && state.chart.chart.remove) {
            state.chart.chart.remove();
        }
        state.chart = null;
        state.times = [];
    }

    function clearState(state) {
        disposeChart(state);
        state.points = [];
        state.selected = 0;
    }

    function renderTable(table, points) {
        if (!table || !table.tBodies || !table.tBodies[0]) {
            return;
        }
        var body = table.tBodies[0];
        while (body.firstChild) {
            body.removeChild(body.firstChild);
        }
        var doc = (table.ownerDocument || global.document);
        points.forEach(function (point) {
            var row = doc.createElement("tr");
            [point.time, point.open, point.high, point.low, point.close, point.volume].forEach(function (value) {
                var cell = doc.createElement("td");
                cell.textContent = formatNumber(value);
                row.appendChild(cell);
            });
            body.appendChild(row);
        });
    }

    function updateAccessible(label, tooltip, point) {
        if (label && label.setAttribute) {
            label.setAttribute("aria-label", pointLabel(point));
        }
        if (tooltip) {
            tooltip.textContent = tooltipText(point);
        }
    }

    /** API レスポンス(envelope.items)を adapter の描画可能な形へ正規化する。 */
    function itemsOf(response) {
        if (Array.isArray(response)) {
            return response;
        }
        if (response && Array.isArray(response.items)) {
            return response.items;
        }
        return [];
    }

    function readAccessToken() {
        var keys = ["access_token", "accessToken", "token"];
        var stores = [global.sessionStorage, global.localStorage];
        for (var s = 0; s < stores.length; s += 1) {
            for (var k = 0; k < keys.length; k += 1) {
                var value = stores[s] && stores[s].getItem(keys[k]);
                if (value) {
                    return value;
                }
            }
        }
        return null;
    }

    function parseTime(time) {
        // JST の YYYY-MM-DD / YYYY-MM-DDTHH:MM を Lightweight Charts の
        // business day / UNIX timestamp へ変換する（UTC 解釈を避ける）。
        if (/^\d{4}-\d{2}-\d{2}$/.test(time)) {
            var parts = time.split("-");
            return { year: +parts[0], month: +parts[1], day: +parts[2] };
        }
        var match = /^(\d{4})-(\d{2})-(\d{2})T(\d{2}):(\d{2})$/.exec(time);
        if (match) {
            // JST を UTC へ: Lightweight Charts は UTC の秒を期待する。
            return Math.floor(Date.UTC(+match[1], +match[2] - 1, +match[3], +match[4] - 9, +match[5]) / 1000);
        }
        return time;
    }

    function toSeriesData(points) {
        return points.map(function (point) {
            return {
                time: parseTime(point.time),
                open: point.open,
                high: point.high,
                low: point.low,
                close: point.close,
            };
        });
    }

    function findNodes(root) {
        var doc = global.document;
        var select = function (selector) {
            return root ? root.querySelector(selector) : doc.querySelector(selector);
        };
        var selectAll = function (selector) {
            return root
                ? Array.prototype.slice.call(root.querySelectorAll(selector))
                : Array.prototype.slice.call(doc.querySelectorAll(selector));
        };
        return {
            root: root || doc.querySelector("[data-chart]"),
            tabs: selectAll("[data-chart-tab]"),
            panel: select("[data-chart-panel]"),
            canvas: select("[data-chart-canvas]"),
            label: select("[data-chart-aria-label]"),
            tooltip: select("[data-chart-tooltip]"),
            table: select("[data-chart-table]"),
            empty: select("[data-chart-empty]"),
        };
    }

    function setSelectedTab(tabs, timeframe, panel) {
        var labelledBy = "chart-tab-" + timeframe;
        tabs.forEach(function (tab) {
            var active = tab.getAttribute("data-chart-tab") === timeframe;
            if (tab.setAttribute) {
                tab.setAttribute("aria-selected", active ? "true" : "false");
            }
            if (tab.tabIndex !== undefined) {
                tab.tabIndex = active ? 0 : -1;
            }
            if (active && tab.getAttribute && tab.getAttribute("id")) {
                labelledBy = tab.getAttribute("id");
            }
        });
        // 単一 tabpanel 方式: 参照先を選択中タブへ追従させる。
        if (panel && panel.setAttribute) {
            panel.setAttribute("aria-labelledby", labelledBy);
        }
    }

    /** タブ切替の主処理。 loading → (data | empty) の一本道。 */
    function selectTimeframe(state, nodes, timeframe, fetchJson) {
        setSelectedTab(nodes.tabs, timeframe, nodes.panel);
        state.timeframe = timeframe;
        state.selected = 0;
        state.points = [];
        state.times = [];
        setBusy(nodes.panel, true);
        var seq = state.requestSeq + 1;
        state.requestSeq = seq;
        var symbol = nodes.root && nodes.root.getAttribute
            ? nodes.root.getAttribute("data-symbol")
            : "";
        var token = readAccessToken();
        var headers = {};
        if (token) {
            headers.Authorization = "Bearer " + token;
        }
        var request = fetchJson(endpoint(symbol, timeframe), { headers: headers });
        return Promise.resolve(request)
            .then(function (response) {
                if (seq !== state.requestSeq) {
                    return state;  // 直近のタブ切替が勝つ
                }
                var points = preparePoints(timeframe, itemsOf(response));
                if (!points.length) {
                    clearState(state);
                    showNoData(nodes.panel, nodes.empty);
                    if (nodes.label && nodes.label.setAttribute) {
                        nodes.label.setAttribute("aria-label", NO_DATA_MESSAGE);
                    }
                    if (nodes.tooltip) {
                        nodes.tooltip.textContent = "";
                    }
                    renderTable(nodes.table, []);
                    return state;
                }
                disposeChart(state);
                state.points = points;
                var seriesData = toSeriesData(points);
                state.times = seriesData.map(function (point) { return point.time; });
                if (nodes.canvas) {
                    // clientWidth が 0 でも描画をスキップしない（非表示コンテナ・
                    // 初期レイアウト前のフォールバック幅）。
                    state.chart = createChart(nodes.canvas, seriesData, { height: CHART_HEIGHT });
                    state.times = state.chart.times;
                    subscribeHover(state, nodes);
                }
                updateAccessible(nodes.label, nodes.tooltip, points[0]);
                renderTable(nodes.table, points);
                setBusy(nodes.panel, false);
                if (nodes.empty && nodes.empty.setAttribute) {
                    nodes.empty.setAttribute("hidden", "hidden");
                }
                return state;
            })
            .catch(function (error) {
                if (seq !== state.requestSeq) {
                    return state;
                }
                // HTTP エラー / Network / ライブラリ例外は「データなし」ではない。
                clearState(state);
                renderTable(nodes.table, []);
                showError(nodes.panel, nodes.empty, error);
                if (nodes.label && nodes.label.setAttribute) {
                    nodes.label.setAttribute("aria-label", ERROR_MESSAGE);
                }
                if (nodes.tooltip) {
                    nodes.tooltip.textContent = "";
                }
                return state;
            });
    }

    /** hover とキーボードで同じ point から aria-label / tooltip を更新する。 */
    function subscribeHover(state, nodes) {
        var chart = state.chart && state.chart.chart;
        if (!chart || typeof chart.subscribeCrosshairMove !== "function") {
            return;
        }
        chart.subscribeCrosshairMove(function (param) {
            if (!param || !param.time) {
                return;
            }
            var at = state.times.findIndex(function (time) {
                return String(time) === String(param.time) ||
                    (time && time.year !== undefined &&
                     time.year === param.time.year &&
                     time.month === param.time.month &&
                     time.day === param.time.day);
            });
            if (at < 0 || !state.points[at]) {
                return;
            }
            state.selected = at;
            updateAccessible(nodes.label, nodes.tooltip, state.points[at]);
        });
    }

    /** ブラウザ起動。 Node probe では呼ばない限り DOM に触れない。 */
    function mount(root, fetchImpl) {
        var nodes = findNodes(root);
        if (!nodes.root || !nodes.tabs.length) {
            return null;
        }
        var state = controller();
        var fetchJson = fetchImpl || function (url, options) {
            return global.fetch(url, options).then(function (response) {
                if (!response.ok) {
                    throw new Error("chart fetch failed: " + response.status);
                }
                return response.json();
            });
        };
        nodes.tabs.forEach(function (tab) {
            tab.addEventListener("click", function () {
                selectTimeframe(state, nodes, tab.getAttribute("data-chart-tab"), fetchJson);
                if (tab.focus) {
                    tab.focus();
                }
            });
            tab.addEventListener("keydown", function (event) {
                if (event.key !== "ArrowLeft" && event.key !== "ArrowRight") {
                    return;
                }
                if (event.isComposing || event.keyCode === 229) {
                    return;
                }
                event.preventDefault();
                var at = nodes.tabs.indexOf(tab);
                var next = nodes.tabs[at + (event.key === "ArrowRight" ? 1 : -1)];
                if (next) {
                    // 選択のみなら表示が前の時間足のままになるため、データ再取得も行う。
                    selectTimeframe(state, nodes, next.getAttribute("data-chart-tab"), fetchJson);
                    if (next.focus) {
                        next.focus();
                    }
                }
            });
        });
        var canvas = nodes.canvas;
        // データが無い状態では points[selected] が undefined になり、
        // updateAccessible が aria-label / tooltip を空にしてしまう。
        function canvasAccessible() {
            if (!state.points.length) {
                return;
            }
            updateAccessible(nodes.label, nodes.tooltip, state.points[state.selected]);
        }
        if (canvas && canvas.addEventListener) {
            canvas.addEventListener("keydown", function (event) {
                if (onKeydown(state, event)) {
                    canvasAccessible();
                }
            });
            canvas.addEventListener("focus", canvasAccessible);
            canvas.addEventListener("mousemove", canvasAccessible);
        }
        selectTimeframe(
            state,
            nodes,
            nodes.tabs[0].getAttribute("data-chart-tab"),
            fetchJson
        );
        return state;
    }

    function boot() {
        var root = global.document && global.document.querySelector("[data-chart]");
        if (root) {
            mount(root);
        }
    }

    if (typeof global.document !== "undefined" && global.document.addEventListener) {
        if (global.document.readyState === "loading") {
            global.document.addEventListener("DOMContentLoaded", boot);
        } else {
            boot();
        }
    }

    var api = {
        TIMEFRAMES: TIMEFRAMES,
        NO_DATA_MESSAGE: NO_DATA_MESSAGE,
        ERROR_MESSAGE: ERROR_MESSAGE,
        BARS_PER_4H: BARS_PER_4H,
        CHART_HEIGHT: CHART_HEIGHT,
        apiTimeframe: apiTimeframe,
        endpoint: endpoint,
        aggregate4h: aggregate4h,
        preparePoints: preparePoints,
        createChart: createChart,
        library: library,
        pointLabel: pointLabel,
        tooltipText: tooltipText,
        controller: controller,
        moveCrosshair: moveCrosshair,
        onKeydown: onKeydown,
        setBusy: setBusy,
        showNoData: showNoData,
        showError: showError,
        disposeChart: disposeChart,
        clearState: clearState,
        subscribeHover: subscribeHover,
        renderTable: renderTable,
        updateAccessible: updateAccessible,
        itemsOf: itemsOf,
        selectTimeframe: selectTimeframe,
        setSelectedTab: setSelectedTab,
        findNodes: findNodes,
        mount: mount,
        parseTime: parseTime,
        toSeriesData: toSeriesData,
    };

    if (typeof module !== "undefined" && module.exports) {
        module.exports = api;
    }
    global.ChartAdapter = api;
})(typeof window !== "undefined" ? window : globalThis);
