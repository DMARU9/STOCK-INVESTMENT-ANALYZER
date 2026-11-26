/**
 * JWT アクセストークン読み取りの単一(source of truth)。
 *
 * 認証 UI は v1 外のため、ログイン済みブラウザが保持するトークンを
 * sessionStorage / localStorage から読み取る。app.js（htmx フラグメント）と
 * chart.js（fetch）の両方がこの helper を使い、キー列挙の drift を防ぐ。
 * Node probe からも require できるよう module.exports を公開する。
 */
(function (root) {
    "use strict";

    var KEYS = ["access_token", "accessToken", "token"];
    var STORE_NAMES = ["sessionStorage", "localStorage"];

    function readAccessToken(scope) {
        var target = scope || (typeof window !== "undefined" ? window : root);
        for (var s = 0; s < STORE_NAMES.length; s += 1) {
            var store = target && target[STORE_NAMES[s]];
            for (var k = 0; k < KEYS.length; k += 1) {
                var value = store && store.getItem(KEYS[k]);
                if (value) {
                    return value;
                }
            }
        }
        return null;
    }

    var api = {
        KEYS: KEYS,
        STORE_NAMES: STORE_NAMES,
        readAccessToken: readAccessToken,
    };

    if (typeof module !== "undefined" && module.exports) {
        module.exports = api;
    }
    if (root) {
        root.siaAuthToken = api;
    }
})(typeof globalThis !== "undefined" ? globalThis : this);
