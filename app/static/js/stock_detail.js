/**
 * 銘柄検索（画面別）のキーボード操作。
 *
 * 入力欄で ArrowDown を押すと先頭候補へフォーカスし、以降は候補間を
 * ArrowDown / ArrowUp で移動する。Enter は選択候補のリンクを辿る。
 * Tab 順は DOM 順のまま変えない。
 */

(function () {
    "use strict";

    function candidates(root) {
        return Array.prototype.slice.call(
            root.querySelectorAll("[data-stock-candidate]")
        );
    }

    function focusAt(items, index) {
        var target = Math.max(0, Math.min(index, items.length - 1));
        items.forEach(function (node, i) {
            node.setAttribute("aria-selected", i === target ? "true" : "false");
        });
        var node = items[target];
        if (node && node.focus) {
            node.focus();
        }
    }

    document.addEventListener("keydown", function (event) {
        // IME 変換中（日本語候補選択中）はキー操作を横取りしない。
        if (event.isComposing || event.keyCode === 229) {
            return;
        }
        var results = document.querySelector("[data-stock-search-results-container]");
        if (!results) {
            return;
        }
        var items = candidates(results);
        var input = document.querySelector("[data-stock-search-input]");
        var active = document.activeElement;

        if (!items.length) {
            return;
        }

        if (active === input && event.key === "ArrowDown") {
            event.preventDefault();
            focusAt(items, 0);
            return;
        }

        var index = items.indexOf(active);
        if (index < 0) {
            return;
        }
        if (event.key === "ArrowDown") {
            event.preventDefault();
            focusAt(items, index + 1);
        } else if (event.key === "ArrowUp") {
            event.preventDefault();
            if (index === 0 && input) {
                input.focus();
            } else {
                focusAt(items, index - 1);
            }
        } else if (event.key === "Enter") {
            event.preventDefault();
            var link = active.querySelector("a");
            if (link && link.href) {
                window.location.assign(link.href);
            }
        }
    });
})();
