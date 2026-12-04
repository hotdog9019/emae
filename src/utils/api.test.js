function jsonResponse(status, payload, headers = {}) {
  return {
    status,
    ok: status >= 200 && status < 300,
    statusText: status === 403 ? 'Forbidden' : 'OK',
    headers: {
      get: (name) => headers[name.toLowerCase()] || null,
    },
    json: async () => payload,
    clone() {
      return jsonResponse(status, payload, headers);
    },
  };
}

describe('API CSRF recovery', () => {
  const originalFetch = global.fetch;

  beforeEach(() => {
    jest.resetModules();
    document.cookie = 'emae_csrf=; Max-Age=0; path=/';
  });

  afterEach(() => {
    global.fetch = originalFetch;
  });

  it('refreshes a stale CSRF cookie and retries login once', async () => {
    document.cookie = 'emae_csrf=stale-token; path=/';
    const responses = [
      jsonResponse(403, { detail: 'Invalid CSRF token' }),
      jsonResponse(200, { csrf_token: 'fresh-token' }, { 'x-csrf-token': 'fresh-token' }),
      jsonResponse(200, { message: 'Login successful' }),
    ];
    const requests = [];
    global.fetch = jest.fn((url, options) => {
      requests.push({ url, csrfToken: options.headers?.['X-CSRF-Token'] });
      return Promise.resolve(responses.shift());
    });

    const { api } = require('./api');
    const result = await api.auth.login('admin', 'admin123');

    expect(result.message).toBe('Login successful');
    expect(global.fetch).toHaveBeenCalledTimes(3);
    expect(requests[0].csrfToken).toBe('stale-token');
    expect(requests[1].url).toBe('/api/auth/csrf');
    expect(requests[2].csrfToken).toBe('fresh-token');
  });
});
