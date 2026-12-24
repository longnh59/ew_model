/* SP-M05 API Client — Session-authenticated, double-click locked, zero stale cache on switch */
(function (global) {
  "use strict";

  const _inFlight = new Map();
  const _cache = new Map();
  let generation = 0;
  let _sessionId = "";

  function setSession(sid) {
    generation += 1;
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
    const epoch = generation;
    const key = (opts && opts.lockKey) || (method !== "GET" ? method + ":" + path : null);
    const lockKey = key && epoch + ":" + key;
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
      if (generation !== epoch) throw new Error("Phiên đã thay đổi");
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
      const release = function () { _inFlight.delete(lockKey); };
      promise.then(release, release);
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
