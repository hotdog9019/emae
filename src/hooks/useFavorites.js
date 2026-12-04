import { useState, useEffect, useCallback } from 'react';
import { useAuth } from './useAuth';
import { api } from '../utils/api';

const STORAGE_KEY = 'favorites';

function readFavs(userKey) {
  try {
    const raw = localStorage.getItem(STORAGE_KEY);
    const all = raw ? JSON.parse(raw) : {};
    return Array.isArray(all[userKey]) ? all[userKey].map(Number).filter(Number.isFinite) : [];
  } catch {
    return [];
  }
}

function writeFavs(userKey, ids) {
  try {
    const raw = localStorage.getItem(STORAGE_KEY);
    const all = raw ? JSON.parse(raw) : {};
    localStorage.setItem(STORAGE_KEY, JSON.stringify({ ...all, [userKey]: ids }));
  } catch (error) {
    window.dispatchEvent(new CustomEvent('app:toast-error', { detail: error.message }));
  }
}

export function useFavorites() {
  const { user, loading: authLoading } = useAuth();
  const userKey = String(user?.id || 'guest');
  const [favorites, setFavorites] = useState(() => readFavs('guest'));

  useEffect(() => {
    if (authLoading) return undefined;
    if (!user?.id) {
      setFavorites(readFavs('guest'));
      return undefined;
    }

    let cancelled = false;
    const legacyUserFavorites = readFavs(userKey);
    const guestFavorites = readFavs('guest');
    api.user.favorites.get()
      .then(async (serverFavorites) => {
        if (cancelled) return;
        const serverIds = Array.isArray(serverFavorites)
          ? serverFavorites.map(Number).filter(Number.isFinite)
          : [];
        const base = serverIds.length
          ? serverIds
          : legacyUserFavorites;
        const merged = Array.from(new Set([...base, ...guestFavorites])).map(Number).filter(Number.isFinite);
        setFavorites(merged);
        writeFavs(userKey, merged);
        writeFavs('guest', []);
        if (merged.length !== serverIds.length || merged.some((id, index) => id !== serverIds[index])) {
          await api.user.favorites.save(merged);
        }
      })
      .catch((error) => {
        if (!cancelled) {
          window.dispatchEvent(new CustomEvent('app:toast-error', { detail: error.message }));
        }
      });
    return () => { cancelled = true; };
  }, [authLoading, user?.id, userKey]);

  useEffect(() => {
    const onFavoritesChange = (event) => {
      if (Array.isArray(event.detail)) setFavorites(event.detail);
    };
    window.addEventListener('favorites:change', onFavoritesChange);
    return () => window.removeEventListener('favorites:change', onFavoritesChange);
  }, []);

  const toggle = useCallback((dishId) => {
    const id = Number(dishId);
    if (!Number.isFinite(id) || id <= 0) return;
    const next = favorites.includes(id)
      ? favorites.filter((favoriteId) => favoriteId !== id)
      : [...favorites, id];
    setFavorites(next);
    writeFavs(userKey, next);
    window.dispatchEvent(new CustomEvent('favorites:change', { detail: next }));
    if (user?.id) {
      api.user.favorites.save(next).catch((error) => {
        window.dispatchEvent(new CustomEvent('app:toast-error', { detail: error.message }));
      });
    }
  }, [favorites, user?.id, userKey]);

  const isFavorite = useCallback((dishId) => favorites.includes(Number(dishId)), [favorites]);

  return { favorites, toggle, isFavorite };
}
