/* SP-M05 API Client — Session-authenticated, double-click locked, zero stale cache on switch */
(function (global) {
  "use strict";

  const _inFlight = new Map();
  const _cache = new Map();
  let _sessionId = "";

  function setSession(sid) {
    _sessionId = String(sid || "");
    _cache.clear();
  }

  function getSession() {
    return _sessionId;
  }

  function clearCache() {
    _cache.clear();
  }

  async function request(method, path, body, opts) {
    const lockKey = (opts && opts.lockKey) || (method !== "GET" ? method + ":" + path : null);
    if (lockKey && _inFlight.has(lockKey)) {
      return _inFlight.get(lockKey);
    }
    const headers = { "Accept": "application/json" };
    if (_sessionId) headers["Authorization"] = "Bearer " + _sessionId;
    const fetchOpts = { method: method, headers: headers };
    if (body !== undefined && body !== null) {
      headers["Content-Type"] = "application/json";
      fetchOpts.body = JSON.stringify(body);
    }

    const promise = (async function () {
      const resp = await fetch(path, fetchOpts);
      const text = await resp.text();
      let data = {};
      try { data = text ? JSON.parse(text) : {}; } catch (_e) { data = { error: text }; }
      if (!resp.ok) {
        const err = new Error(data.error || ("Lỗi HTTP " + resp.status));
        err.status = resp.status;
        err.payload = data;
        throw err;
      }
      return data;
    })();

    if (lockKey) {
      _inFlight.set(lockKey, promise);
      promise.finally(function () { _inFlight.delete(lockKey); });
    }
    return promise;
  }

  global.API = {
    setSession,
    getSession,
    clearCache,
    get: function (path) { return request("GET", path); },
    post: function (path, body, opts) { return request("POST", path, body || {}, opts); },
    patch: function (path, body, opts) { return request("PATCH", path, body || {}, opts); },
    del: function (path, opts) { return request("DELETE", path, null, opts); },
  };
})(window);
