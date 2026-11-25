/**
 * 共通ブートストラップ。
 *
 * htmx 2.0.11 / Alpine.js 3.17.5 を base.html でロードする。
 * 画面ローカルな振る舞いはこのファイル（または画面別ファイル）に追加する。
 */

(function () {
    "use strict";

    /**
     * 既存の JWT を htmx のフラグメント要求へ付与する.
     *
     * 認証 UI は v1 外のため、ログイン済みブラウザが保持するトークンを
     * localStorage / sessionStorage から読み取る。無い場合は何も付けず、
     * サーバ側の既存認証ハンドラが 401 を返す（認証基盤は変更しない）。
     */
    function readAccessToken() {
        var keys = ["access_token", "accessToken", "token"];
        var stores = [window.sessionStorage, window.localStorage];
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

    document.addEventListener("htmx:configRequest", function (event) {
        if (!/^\/fragments\//.test(event.detail.path)) {
            return;
        }
        var token = readAccessToken();
        if (!token) {
            return;
        }
        event.detail.headers = event.detail.headers || {};
        event.detail.headers.Authorization = "Bearer " + token;
    });

    /**
     * フラグメントの差し替えが終わったら骨格の aria-busy を解除する.
     * 4ウィジェットすべてが完了するまで待つ（途中で解除しない）。
     */
    var TOTAL_WIDGETS = 4;
    var settled = 0;
    document.addEventListener("htmx:afterSettle", function (event) {
        var grid = document.querySelector("[data-dashboard]");
        if (!grid || !event.target.closest || !event.target.closest("[data-dashboard]")) {
            return;
        }
        settled += 1;
        if (settled >= TOTAL_WIDGETS) {
            grid.setAttribute("aria-busy", "false");
        }
    });

    /**
     * Story 1.5: 手動データ取得のクライアント側状態機械.
     *
     * 状態はサーバへ永続化せず DOM（data-job-state）にのみ保持する。
     * 二重押下は disabled で防ぎ、開始後は htmx の `every 30s` で状態を
     * ポーリングする。完了／失敗が確定した時点でポーリングを停止し、
     * tabindex="-1" のステータスバッジへフォーカスを復元する。
     * aria-live は status_label が変わったときだけ更新する（tick では無告知）。
     */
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
        return frag ? frag.getAttribute("data-job-state") : null;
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
})();
