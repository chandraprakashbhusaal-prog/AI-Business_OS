/* Add the server-issued double-submit token to same-origin state changes. */
(() => {
    const originalFetch = window.fetch.bind(window);
    const unsafeMethods = new Set(["POST", "PUT", "PATCH", "DELETE"]);

    function readToken() {
        const row = document.cookie.split(";").map(value => value.trim())
            .find(value => value.startsWith("csrf_token="));
        return row ? decodeURIComponent(row.slice("csrf_token=".length)) : "";
    }

    window.fetch = (input, init = {}) => {
        const requestUrl = input instanceof Request ? input.url : input;
        const method = String(init.method || (input instanceof Request ? input.method : "GET")).toUpperCase();
        let sameOrigin = false;
        try {
            sameOrigin = new URL(requestUrl, window.location.href).origin === window.location.origin;
        } catch {
            return originalFetch(input, init);
        }
        if (!sameOrigin || !unsafeMethods.has(method)) return originalFetch(input, init);

        const headers = new Headers(input instanceof Request ? input.headers : undefined);
        new Headers(init.headers || {}).forEach((value, key) => headers.set(key, value));
        const token = readToken();
        if (token) headers.set("X-CSRF-Token", token);
        return originalFetch(input, { ...init, headers });
    };
})();
