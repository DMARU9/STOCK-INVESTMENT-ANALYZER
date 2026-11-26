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
     * 再取得でウィジェットが差し替わる前に、aria-busy を true へ戻す。
     * dashboard.js がウィジェット再取得の直前にこのイベントを dispatch する。
     */
    document.addEventListener("sia:dashboard:resync", function () {
        var grid = document.querySelector("[data-dashboard]");
        if (!grid) {
            return;
        }
        settled = 0;
        grid.setAttribute("aria-busy", "true");
    });

    /**
     * 画面ローカルの振る舞い（ダッシュボードのジョブ状態／カスタマイズ）は
     * app/static/js/dashboard.js に置く（AD-11）。このファイルは共通のみ。
     */
})();
