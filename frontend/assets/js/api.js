/*
 * Small client for the HRM REST API (AD-8).
 * The session lives in an httpOnly cookie that the browser sends automatically;
 * this code never sees the token (NFR-SEC-04).
 */

class ApiError extends Error {
  constructor(status, message) {
    super(message);
    this.status = status;
  }
}

const api = {
  async request(method, url, body) {
    const options = { method, credentials: 'same-origin', headers: { Accept: 'application/json' } };
    if (body instanceof FormData) {
      options.body = body; // file uploads: the browser sets the multipart content type
    } else if (body !== undefined) {
      options.headers['Content-Type'] = 'application/json';
      options.body = JSON.stringify(body);
    }

    let response;
    try {
      response = await fetch(url, options);
    } catch {
      throw new ApiError(0, 'Cannot reach the server. Check your connection and try again.');
    }

    // An expired or missing session sends the user to the sign-in page.
    if (response.status === 401 && !location.pathname.endsWith('/login.html')) {
      const next = encodeURIComponent(location.pathname + location.search);
      location.href = `/login.html?next=${next}`;
      return new Promise(() => {}); // stop the caller while the page changes
    }

    let data = null;
    if (response.status !== 204) {
      try { data = await response.json(); } catch { data = null; }
    }
    if (!response.ok) throw new ApiError(response.status, api.errorMessage(data, response.status));
    return data;
  },

  /** Turn FastAPI error bodies into one readable sentence. */
  errorMessage(data, status) {
    const detail = data && data.detail;
    if (typeof detail === 'string') return detail;
    if (Array.isArray(detail) && detail.length) {
      const first = detail[0];
      const field = (first.loc || []).filter((p) => p !== 'body').join('.');
      const msg = (first.msg || 'Invalid value').replace(/^Value error, /, '');
      return field ? `${field.replace(/_/g, ' ')}: ${msg}` : msg;
    }
    return status >= 500 ? 'Something went wrong on our side. Please try again.' : 'The request failed.';
  },

  get(url, params) {
    if (params) {
      const query = new URLSearchParams();
      Object.entries(params).forEach(([k, v]) => { if (v !== '' && v !== null && v !== undefined) query.set(k, v); });
      const qs = query.toString();
      if (qs) url += (url.includes('?') ? '&' : '?') + qs;
    }
    return api.request('GET', url);
  },
  post(url, body) { return api.request('POST', url, body); },
  patch(url, body) { return api.request('PATCH', url, body); },
  delete(url) { return api.request('DELETE', url); },
};

/* Formatting helpers shared by all pages. */
const fmt = {
  initials(name) {
    return (name || '?').split(/\s+/).filter(Boolean).slice(0, 2).map((p) => p[0].toUpperCase()).join('');
  },
  date(iso) {
    return iso ? new Date(iso).toLocaleDateString('en-GB', { day: 'numeric', month: 'short', year: 'numeric' }) : '—';
  },
  dateTime(iso) {
    return iso ? new Date(iso).toLocaleString('en-GB', { day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit' }) : '—';
  },
  ago(iso) {
    if (!iso) return '';
    const seconds = (Date.now() - new Date(iso).getTime()) / 1000;
    if (seconds < 60) return 'just now';
    const units = [['minute', 60], ['hour', 3600], ['day', 86400], ['week', 604800]];
    let label = '';
    for (const [name, size] of units) {
      if (seconds >= size) { const n = Math.floor(seconds / size); label = `${n} ${name}${n > 1 ? 's' : ''} ago`; }
    }
    return seconds > 2592000 ? fmt.date(iso) : label;
  },
  role(role) {
    const labels = { hr: 'HR', admin: 'Administrator' };
    return role ? labels[role] || role[0].toUpperCase() + role.slice(1) : '';
  },
  /** A soft background colour derived from a name, used for avatars. */
  tint(name) {
    const tints = ['#d7f75b', '#ffe2d4', '#dfe7ff', '#d9f3e7', '#f1e3ff', '#fdf0c4'];
    let hash = 0;
    for (const ch of name || '') hash = (hash * 31 + ch.charCodeAt(0)) >>> 0;
    return tints[hash % tints.length];
  },
};
