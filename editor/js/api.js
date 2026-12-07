/* ---------- requests to the manager: one place for paths, JSON, errors and time-outs ---------- */

/** How long a request may take. Long work (backups, restores, scans) runs as a job, so answers come quickly. */
const API_TIMEOUT_MS = 120000;

/** An answer from the manager that isn't OK: message is its error text, code and data come from its JSON. */
export class ApiError extends Error {
  /**
   * @param {string} message
   * @param {{ status?: number, code?: string, data?: Record<string, any> }} [details]  the HTTP status, and the
   *   error code and whole JSON answer from the manager
   */
  constructor(message, { status = 0, code, data = {} } = {}) {
    super(message);
    this.name = 'ApiError';
    this.status = status;
    this.code = code;
    this.data = data;
  }
}

/**
 * The message of something caught: an error's message, or the thing itself as text.
 * @param {unknown} err
 * @returns {string}
 */
export function errorMessage(err) {
  return err instanceof Error ? err.message : String(err);
}

/**
 * A manager API path from its parts, each one encoded: apiPath('servers', id, 'files') is 'api/servers/<id>/files'.
 * A last argument that is an object adds a query string; its null, undefined and false values are left out.
 * @param {...(string | number | Record<string, unknown>)} parts
 * @returns {string}
 */
export function apiPath(...parts) {
  const last = parts.at(-1);
  /** @type {Record<string, unknown>} */
  let query = {};
  if (last !== null && typeof last === 'object') {
    query = last;
    parts.pop();
  }
  const pairs = Object.entries(query)
    .filter(([, v]) => v !== null && v !== undefined && v !== false)
    .map(([k, v]) => `${encodeURIComponent(k)}=${encodeURIComponent(String(v))}`);
  return (
    'api/' + parts.map((p) => encodeURIComponent(String(p))).join('/') + (pairs.length ? '?' + pairs.join('&') : '')
  );
}

/**
 * Send a request to the manager and return its JSON answer. body (if given) is sent as JSON. Throws ApiError when
 * the manager answers with an error or doesn't answer within timeoutMs.
 * @param {string} path
 * @param {{ method?: string, body?: unknown, timeoutMs?: number }} [options]
 * @returns {Promise<any>}  the manager's JSON answer
 */
async function apiRequest(path, { method = 'GET', body, timeoutMs = API_TIMEOUT_MS } = {}) {
  const abort = new AbortController();
  const timer = setTimeout(() => abort.abort(), timeoutMs);
  try {
    const r = await fetch(path, {
      method,
      cache: 'no-store',
      headers: { 'Content-Type': 'application/json' },
      body: body === undefined ? undefined : JSON.stringify(body),
      signal: abort.signal,
    });
    /** @type {{ error?: string, code?: string }} */
    let j = {};
    try {
      j = await r.json();
    } catch {
      // not JSON (e.g. a proxy error page): the status code says what went wrong
    }
    if (!r.ok) throw new ApiError(j.error || `HTTP ${r.status}`, { status: r.status, code: j.code, data: j });
    return j;
  } catch (err) {
    if (abort.signal.aborted)
      throw new ApiError(`The manager didn’t answer within ${Math.round(timeoutMs / 1000)} seconds.`);
    throw err;
  } finally {
    clearTimeout(timer);
  }
}
/**
 * GET path from the manager.
 * @param {string} path
 * @returns {Promise<any>}
 */
export const apiGet = (path) => apiRequest(path);
/**
 * POST body (an empty object if not given) to the manager.
 * @param {string} path
 * @param {unknown} [body]
 * @returns {Promise<any>}
 */
export const apiPost = (path, body = {}) => apiRequest(path, { method: 'POST', body });
/**
 * PUT body to the manager.
 * @param {string} path
 * @param {unknown} body
 * @returns {Promise<any>}
 */
export const apiPut = (path, body) => apiRequest(path, { method: 'PUT', body });
