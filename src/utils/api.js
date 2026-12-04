const API_BASE = (process.env.REACT_APP_API_BASE || '/api').replace(/\/+$/, '');

const UI_LANG_KEY = 'ui_lang';
let cachedCsrfToken = '';

function getUiLang() {
  if (typeof window === 'undefined') return 'ru';
  try {
    const v = window.localStorage.getItem(UI_LANG_KEY);
    return v === 'en' || v === 'zh' || v === 'ru' ? v : 'ru';
  } catch {
    return 'ru';
  }
}

function tr(msgByLang) {
  const lang = getUiLang();
  return msgByLang?.[lang] || msgByLang?.ru || '';
}

async function requestCsrfToken() {
  let response;
  try {
    response = await fetch(`${API_BASE}/auth/csrf`, { credentials: 'include' });
  } catch {
    throw new Error(tr(ERR_UNREACHABLE));
  }
  let payload = null;
  try {
    payload = await response.json();
  } catch {
    payload = null;
  }
  if (!response.ok || !payload?.csrf_token) {
    const detail = payload && (payload.detail || payload.message);
    throw new Error(detail || response.statusText || 'Could not initialize request security');
  }
  cachedCsrfToken = payload.csrf_token;
  return cachedCsrfToken;
}

async function getCsrfToken() {
  if (typeof document === 'undefined') return '';
  const entry = document.cookie.split('; ').find((part) => part.startsWith('emae_csrf='));
  if (entry) {
    cachedCsrfToken = decodeURIComponent(entry.slice('emae_csrf='.length));
    return cachedCsrfToken;
  }
  if (cachedCsrfToken) return cachedCsrfToken;
  return requestCsrfToken();
}

async function fetchWithCsrfRecovery(url, init) {
  let response = await fetch(url, init);
  if (response.status !== 403 || !init.headers['X-CSRF-Token']) return response;

  let payload = null;
  try {
    payload = await response.clone().json();
  } catch {
    payload = null;
  }
  if (payload?.detail !== 'Invalid CSRF token') return response;

  init.headers['X-CSRF-Token'] = await requestCsrfToken();
  response = await fetch(url, init);
  return response;
}

const ERR_MIXED_CONTENT = {
  ru: 'Браузер блокирует запрос: страница открыта по HTTPS, а API по HTTP (mixed content). Для локального теста откройте фронт локально (`npm start`) или поднимите HTTPS-туннель для API и укажите его в REACT_APP_API_BASE.',
  en: 'The browser blocked the request: the page is opened via HTTPS, but the API is HTTP (mixed content). For local testing, run the frontend locally (`npm start`) or use an HTTPS tunnel for the API and set it in REACT_APP_API_BASE.',
  zh: '浏览器已阻止请求：页面通过 HTTPS 打开，但 API 使用 HTTP（mixed content）。本地测试请在本地启动前端（`npm start`），或为 API 建立 HTTPS 隧道并在 REACT_APP_API_BASE 中指定。',
};

const ERR_UNREACHABLE = {
  ru: 'Не удалось подключиться к серверу. Проверьте, что бэкенд запущен и REACT_APP_API_BASE указывает на правильный адрес.',
  en: 'Could not connect to the server. Make sure the backend is running and REACT_APP_API_BASE points to the correct address.',
  zh: '无法连接到服务器。请确认后端已启动，并且 REACT_APP_API_BASE 指向正确地址。',
};

async function requestJson(path, options = {}) {
  const { method = 'GET', body, headers = {} } = options;
  const init = {
    method,
    credentials: 'include',
    headers: {
      ...headers,
    },
  };

  if (method !== 'GET' && method !== 'HEAD') {
    const csrfToken = await getCsrfToken();
    if (csrfToken) init.headers['X-CSRF-Token'] = csrfToken;
  }

  if (body !== undefined) {
    init.headers['Content-Type'] = 'application/json';
    init.body = JSON.stringify(body);
  }

  let res;
  try {
    res = await fetchWithCsrfRecovery(`${API_BASE}${path}`, init);
  } catch {
    if (typeof window !== 'undefined') {
      const pageProto = window.location?.protocol || '';
      if (pageProto === 'https:' && /^http:\/\//i.test(API_BASE)) {
        throw new Error(tr(ERR_MIXED_CONTENT));
      }
    }
    throw new Error(tr(ERR_UNREACHABLE));
  }

  let payload = null;
  try {
    payload = await res.json();
  } catch {
    payload = null;
  }

  if (!res.ok) {
    const detail = (payload && (payload.detail || payload.message)) || res.statusText || 'Request failed';
    throw new Error(detail);
  }

  const updatedCsrfToken = res.headers.get('X-CSRF-Token');
  if (updatedCsrfToken) cachedCsrfToken = updatedCsrfToken;
  return payload;
}

async function uploadForm(path, formData) {
  const csrfToken = await getCsrfToken();
  let res;
  try {
    res = await fetchWithCsrfRecovery(`${API_BASE}${path}`, {
      method: 'POST',
      credentials: 'include',
      headers: csrfToken ? { 'X-CSRF-Token': csrfToken } : {},
      body: formData,
    });
  } catch {
    throw new Error(tr(ERR_UNREACHABLE));
  }

  let payload = null;
  try {
    payload = await res.json();
  } catch {
    payload = null;
  }

  if (!res.ok) {
    const detail = (payload && (payload.detail || payload.message)) || res.statusText || 'Upload failed';
    throw new Error(detail);
  }

  const updatedCsrfToken = res.headers.get('X-CSRF-Token');
  if (updatedCsrfToken) cachedCsrfToken = updatedCsrfToken;
  return payload;
}

export const api = {
  resolveAssetUrl: (path) => {
    if (!path || /^https?:\/\//i.test(path)) return path;
    if (typeof window === 'undefined') return path;
    const origin = /^https?:\/\//i.test(API_BASE) ? new URL(API_BASE).origin : window.location.origin;
    return new URL(path, origin).toString();
  },

  auth: {
    session: async () => requestJson('/auth/session'),

    logout: async () => {
      try {
        return await requestJson('/auth/logout', { method: 'POST' });
      } finally {
        cachedCsrfToken = '';
      }
    },

    getPublicConfig: async () => {
      return requestJson('/auth/public-config');
    },

    register: async (name, password, roleId = 1, email = undefined) => {
      return requestJson('/auth/register', {
        method: 'POST',
        body: {
          name,
          password,
          role_id: roleId,
          email,
        },
      });
    },

    login: async (name, password) => {
      return requestJson('/auth/login', {
        method: 'POST',
        body: { name, password },
      });
    },

    loginWithGoogle: async (code) => {
      return requestJson('/auth/google/callback', {
        method: 'POST',
        body: { code },
      });
    },

    loginWithVk: async (code, redirectUri) => {
      return requestJson('/auth/vk/callback', {
        method: 'POST',
        body: { code, redirect_uri: redirectUri },
      });
    },

    loginWithVkid: async (accessToken, userId, email = undefined) => {
      return requestJson('/auth/vkid/login', {
        method: 'POST',
        body: { access_token: accessToken, user_id: String(userId || ''), email },
      });
    },

    loginWithTelegram: async (telegramAuthData) => {
      return requestJson('/auth/telegram/callback', {
        method: 'POST',
        body: telegramAuthData,
      });
    },

    linkTelegram: async (userId, telegramAuthData) => {
      return requestJson('/auth/telegram/link', {
        method: 'POST',
        body: { user_id: userId, ...telegramAuthData },
      });
    },

    linkVk: async (userId, code, redirectUri) => {
      return requestJson('/auth/vk/link', {
        method: 'POST',
        body: { user_id: userId, code, redirect_uri: redirectUri },
      });
    },

    getUser: async (userId) => {
      return requestJson(`/auth/users/${userId}`);
    },

    getProfile: async (userId) => {
      return requestJson(`/auth/users/${userId}/profile`);
    },

    updateProfile: async (userId, data) => {
      return requestJson(`/auth/users/${userId}/profile`, {
        method: 'PUT',
        body: data,
      });
    },

    sendEmailCode: async (userId, email) => {
      return requestJson('/auth/email/send-code', {
        method: 'POST',
        body: { user_id: userId, email },
      });
    },

    confirmEmailCode: async (userId, code) => {
      return requestJson('/auth/email/confirm', {
        method: 'POST',
        body: { user_id: userId, code },
      });
    },

    setProStatus: async (userId, enabled) => {
      return requestJson(`/auth/users/${userId}/pro`, {
        method: 'POST',
        body: { enabled: Boolean(enabled) },
      });
    },
  },

  ai: {
    supportReply: async (threadId, userId, temperature = null) => {
      return requestJson(`/ai/support/thread/${threadId}/reply?user_id=${encodeURIComponent(String(userId || ''))}`, {
        method: 'POST',
        body: temperature !== null && temperature !== undefined ? { temperature } : {},
      });
    },

    adminReply: async (threadId, adminId, temperature = null) => {
      return requestJson(`/ai/admin/thread/${threadId}/reply?admin_id=${encodeURIComponent(String(adminId || ''))}`, {
        method: 'POST',
        body: temperature !== null && temperature !== undefined ? { temperature } : {},
      });
    },
  },

  support: {
    getThread: async (userId) => {
      return requestJson(`/support/thread?user_id=${encodeURIComponent(String(userId || ''))}`);
    },

    listMessages: async (threadId, userId) => {
      return requestJson(`/support/thread/${threadId}/messages?user_id=${encodeURIComponent(String(userId || ''))}`);
    },

    sendMessage: async (threadId, userId, text) => {
      return requestJson(`/support/thread/${threadId}/messages?user_id=${encodeURIComponent(String(userId || ''))}`, {
        method: 'POST',
        body: { text },
      });
    },

    adminListThreads: async (adminId) => {
      return requestJson(`/support/admin/threads?admin_id=${encodeURIComponent(String(adminId || ''))}`);
    },

    adminListMessages: async (threadId, adminId) => {
      return requestJson(`/support/admin/threads/${threadId}/messages?admin_id=${encodeURIComponent(String(adminId || ''))}`);
    },

    adminSendMessage: async (threadId, adminId, text) => {
      return requestJson(`/support/admin/threads/${threadId}/messages?admin_id=${encodeURIComponent(String(adminId || ''))}`, {
        method: 'POST',
        body: { text },
      });
    },
  },

  menu: {
    list: async () => {
      return requestJson('/menu/items');
    },

    cats: async () => {
      return requestJson('/menu/cats');
    },

    recommendations: async (budget = null, cartIds = []) => {
      const params = new URLSearchParams();
      if (budget) params.set('budget', String(budget));
      if (cartIds.length) params.set('cart_ids', cartIds.join(','));
      const query = params.toString();
      return requestJson(`/menu/recommendations${query ? `?${query}` : ''}`);
    },

    adminList: async (adminId) => {
      return requestJson(`/menu/items?include_inactive=1&admin_id=${encodeURIComponent(String(adminId || ''))}`);
    },

    adminCreate: async (adminId, payload) => {
      return requestJson(`/menu/items?admin_id=${encodeURIComponent(String(adminId || ''))}`, {
        method: 'POST',
        body: payload,
      });
    },

    adminUpdate: async (adminId, itemId, payload) => {
      return requestJson(`/menu/items/${itemId}?admin_id=${encodeURIComponent(String(adminId || ''))}`, {
        method: 'PUT',
        body: payload,
      });
    },

    adminDelete: async (adminId, itemId) => {
      return requestJson(`/menu/items/${itemId}?admin_id=${encodeURIComponent(String(adminId || ''))}`, {
        method: 'DELETE',
      });
    },
  },

  events: {
    list: async (userId = null, past = false) => {
      const params = new URLSearchParams();
      if (userId) params.set('user_id', String(userId));
      if (past) params.set('past', '1');
      const qp = params.toString() ? `?${params.toString()}` : '';
      return requestJson(`/events/${qp}`);
    },

    adminCreate: async (adminId, payload) => {
      return requestJson(`/events/?admin_id=${encodeURIComponent(String(adminId || ''))}`, {
        method: 'POST',
        body: payload,
      });
    },

    adminUpdate: async (adminId, eventId, payload) => {
      return requestJson(`/events/${eventId}?admin_id=${encodeURIComponent(String(adminId || ''))}`, {
        method: 'PUT',
        body: payload,
      });
    },

    adminDelete: async (adminId, eventId) => {
      return requestJson(`/events/${eventId}?admin_id=${encodeURIComponent(String(adminId || ''))}`, {
        method: 'DELETE',
      });
    },
  },

  reservations: {
    create: async (userId, email, phone, date, time, guests, specialRequests, restaurantId = null, tableId = null, tableIds = null) => {
      const normalizedTableIds = Array.isArray(tableIds)
        ? tableIds
          .map((x) => Number(x))
          .filter((x) => Number.isFinite(x) && x > 0)
        : null;
      const firstTableId = (normalizedTableIds && normalizedTableIds[0]) ? normalizedTableIds[0] : tableId;
      return requestJson(`/reservations/?user_id=${userId}`, {
        method: 'POST',
        body: {
          email,
          phone,
          date,
          time,
          guests,
          special_requests: specialRequests,
          restaurant_id: restaurantId,
          table_id: firstTableId,
          table_ids: (normalizedTableIds && normalizedTableIds.length) ? normalizedTableIds : undefined,
        },
      });
    },

    getUserReservations: async (userId) => {
      return requestJson(`/reservations/user/${userId}`);
    },

    cancel: async (reservationId) => {
      return requestJson(`/reservations/${reservationId}/cancel`, { method: 'POST' });
    },

    getAll: async () => {
      return requestJson('/reservations/');
    },

    availability: async (restaurantId, date, time) => {
      const params = new URLSearchParams({ restaurant_id: String(restaurantId), date, time });
      return requestJson(`/reservations/availability?${params.toString()}`);
    },

    joinWaitlist: async (payload) => requestJson('/reservations/waitlist', { method: 'POST', body: payload }),
    myWaitlist: async () => requestJson('/reservations/waitlist/mine'),
    cancelWaitlist: async (entryId) => requestJson(`/reservations/waitlist/${entryId}`, { method: 'DELETE' }),
    bookWaitlistOffer: async (entryId) => requestJson(`/reservations/waitlist/${entryId}/book`, { method: 'POST' }),
  },

  user: {
    cart: {
      get: async () => requestJson('/user/cart'),
      save: async (items) => requestJson('/user/cart', { method: 'PUT', body: { items } }),
    },
    favorites: {
      get: async () => requestJson('/user/favorites'),
      save: async (items) => requestJson('/user/favorites', { method: 'PUT', body: { items } }),
    },
  },

  contacts: {
    create: async (payload) => requestJson('/contacts/', { method: 'POST', body: payload }),
    listForAdmin: async (adminId) => requestJson(`/contacts/admin?admin_id=${encodeURIComponent(String(adminId || ''))}`),
    markRead: async (adminId, messageId) => requestJson(`/contacts/admin/${messageId}/read?admin_id=${encodeURIComponent(String(adminId || ''))}`, { method: 'PUT' }),
    remove: async (adminId, messageId) => requestJson(`/contacts/admin/${messageId}?admin_id=${encodeURIComponent(String(adminId || ''))}`, { method: 'DELETE' }),
  },

  orders: {
    mine: async () => requestJson('/orders/mine'),

    create: async (userId, payload) => {
      const qp = userId ? `?user_id=${encodeURIComponent(String(userId))}` : '';
      return requestJson(`/orders${qp}`, {
        method: 'POST',
        body: payload,
      });
    },
  },

  loyalty: {
    account: async () => requestJson('/loyalty/account'),
    startTowerGame: async () => requestJson('/loyalty/game/start', { method: 'POST', body: {} }),
    dropTowerBlock: async (sessionId, dropIndex, left) => requestJson('/loyalty/game/drop', {
      method: 'POST',
      body: { session_id: sessionId, drop_index: dropIndex, left },
    }),
  },

  admin: {
    orders: {
      list: async (adminId) => {
        return requestJson(`/admin/orders/?admin_id=${encodeURIComponent(String(adminId || ''))}`);
      },
      update: async (adminId, orderId, payload) => {
        return requestJson(`/admin/orders/${orderId}?admin_id=${encodeURIComponent(String(adminId || ''))}`, {
          method: 'PUT',
          body: payload,
        });
      },
    },
    reservations: {
      list: async (adminId) => {
        return requestJson(`/admin/reservations?admin_id=${encodeURIComponent(String(adminId || ''))}`);
      },

      update: async (adminId, reservationId, payload) => {
        return requestJson(`/admin/reservations/${reservationId}?admin_id=${encodeURIComponent(String(adminId || ''))}`, {
          method: 'PUT',
          body: payload,
        });
      },
    },

    tables: {
      setBlocked: async (adminId, tableId, blocked) => {
        return requestJson(`/admin/tables/${tableId}?admin_id=${encodeURIComponent(String(adminId || ''))}`, {
          method: 'PUT',
          body: { is_blocked: Boolean(blocked) },
        });
      },

      setLayout: async (adminId, tableId, x, y) => {
        return requestJson(`/admin/tables/${tableId}/layout?admin_id=${encodeURIComponent(String(adminId || ''))}`, {
          method: 'PUT',
          body: { x: Number(x), y: Number(y) },
        });
      },

      setMeta: async (adminId, tableId, payload) => {
        return requestJson(`/admin/tables/${tableId}/meta?admin_id=${encodeURIComponent(String(adminId || ''))}`, {
          method: 'PUT',
          body: payload,
        });
      },

      create: async (adminId, payload) => {
        return requestJson(`/admin/tables?admin_id=${encodeURIComponent(String(adminId || ''))}`, {
          method: 'POST',
          body: payload,
        });
      },

      remove: async (adminId, tableId) => {
        return requestJson(`/admin/tables/${tableId}?admin_id=${encodeURIComponent(String(adminId || ''))}`, {
          method: 'DELETE',
        });
      },

      removeAllForRestaurant: async (adminId, restaurantId) => {
        return requestJson(`/admin/restaurants/${restaurantId}/tables?admin_id=${encodeURIComponent(String(adminId || ''))}`, {
          method: 'DELETE',
        });
      },
    },
  },

  restaurants: {
    list: async () => {
      return requestJson('/restaurants/');
    },

    adminCreate: async (adminId, payload) => {
      return requestJson(`/restaurants/?admin_id=${encodeURIComponent(String(adminId || ''))}`, {
        method: 'POST',
        body: payload,
      });
    },

    adminUpdate: async (adminId, restaurantId, payload) => {
      return requestJson(`/restaurants/${restaurantId}?admin_id=${encodeURIComponent(String(adminId || ''))}`, {
        method: 'PUT',
        body: payload,
      });
    },

    adminDelete: async (adminId, restaurantId) => {
      return requestJson(`/restaurants/${restaurantId}?admin_id=${encodeURIComponent(String(adminId || ''))}`, {
        method: 'DELETE',
      });
    },

    tables: async (restaurantId) => {
      return requestJson(`/restaurants/${restaurantId}/tables`);
    },
  },

  uploads: {
    image: async (adminId, file, prefix = 'admin') => {
      const formData = new FormData();
      formData.append('admin_id', String(adminId || ''));
      formData.append('prefix', prefix);
      formData.append('file', file);
      return uploadForm('/uploads/image', formData);
    },
  },

  reviews: {
    list: async (featuredOnly = false) => {
      const qp = featuredOnly ? '?featured_only=1' : '';
      return requestJson(`/reviews/${qp}`);
    },

    create: async (payload, userId = null) => {
      const qp = userId ? `?user_id=${encodeURIComponent(String(userId))}` : '';
      return requestJson(`/reviews/${qp}`, {
        method: 'POST',
        body: payload,
      });
    },

    adminReply: async (adminId, reviewId, reply) => {
      return requestJson(`/reviews/${reviewId}/reply?admin_id=${encodeURIComponent(String(adminId))}`, {
        method: 'PUT',
        body: { admin_reply: reply },
      });
    },

    adminFeature: async (adminId, reviewId, isFeatured) => {
      return requestJson(`/reviews/${reviewId}/feature?admin_id=${encodeURIComponent(String(adminId))}`, {
        method: 'PUT',
        body: { is_featured: isFeatured },
      });
    },

    adminDelete: async (adminId, reviewId) => {
      return requestJson(`/reviews/${reviewId}?admin_id=${encodeURIComponent(String(adminId))}`, {
        method: 'DELETE',
      });
    },
  },
};
