import React, { useEffect, useRef, useState } from 'react';
import { api } from '../../utils/api';
import { useAuth } from '../../hooks/useAuth';
import { useI18n } from '../../hooks/useI18n';
import { useFavorites } from '../../hooks/useFavorites';
import { Icons } from '../icons/Icons';
import { ProModal } from './ProModal';
import { AdminModal } from '../admin/AdminModal';
import { MENU } from '../../data/constants';
import {
  ORDER_STATUS_LABELS,
  ORDER_STATUS_EMOJI,
  ORDER_STATUS_CLS,
  ORDER_STATUS_FLOW,
} from '../../utils/orderStatus';

export function ProfileModal({ onClose, toast, onRepeatOrder }) {
  const { user, login } = useAuth();
  const { t } = useI18n();
  const { favorites, toggle: toggleFav } = useFavorites();
  const [loading, setLoading] = useState(false);
  const [saving, setSaving] = useState(false);
  const [emailCode, setEmailCode] = useState('');
  const [profile, setProfile] = useState(null);
  const userRef = useRef(user);
  const toastRef = useRef(toast);
  const orderLoadErrorShown = useRef(false);
  const waitlistLoadErrorShown = useRef(false);
  const loyaltyLoadErrorShown = useRef(false);
  const waitlistEntriesRef = useRef([]);
  const [vkClientId, setVkClientId] = useState('');
  const [proOpen, setProOpen] = useState(false);
  const [adminOpen, setAdminOpen] = useState(false);
  const [events, setEvents] = useState([]);
  const [eventsLoading, setEventsLoading] = useState(false);
  const [reservations, setReservations] = useState([]);
  const [reservationsLoading, setReservationsLoading] = useState(false);
  const [reservationCancelId, setReservationCancelId] = useState(null);
  const [waitlistEntries, setWaitlistEntries] = useState([]);
  const [waitlistLoading, setWaitlistLoading] = useState(false);
  const [waitlistActionId, setWaitlistActionId] = useState(null);
  const [orders, setOrders] = useState([]);
  const [loyaltyAccount, setLoyaltyAccount] = useState(null);
  const [loyaltyLoading, setLoyaltyLoading] = useState(false);
  const [historyTab, setHistoryTab] = useState('reservations');
  const [form, setForm] = useState({
    name: '',
    full_name: '',
    phone: '',
    birth_date: '',
    email: '',
  });

  useEffect(() => { userRef.current = user; }, [user]);
  useEffect(() => { toastRef.current = toast; }, [toast]);

  useEffect(() => {
    let cancelled = false;
    (async () => {
      try {
        const cfg = await api.auth.getPublicConfig();
        if (!cancelled) setVkClientId(cfg.vk_client_id || '');
      } catch { /* ignore */ }
    })();
    return () => { cancelled = true; };
  }, []);

  useEffect(() => {
    if (!user?.id) return;
    let cancelled = false;
    (async () => {
      setLoading(true);
      try {
        const p = await api.auth.getProfile(user.id);
        if (cancelled) return;
        setProfile(p);
        setForm({
          name: p.name || '',
          full_name: p.full_name || '',
          phone: p.phone || '',
          birth_date: p.birth_date || '',
          email: p.email || '',
        });
        const baseUser = userRef.current || {};
        login({
          ...baseUser,
          name: p.name || baseUser.name,
          full_name: p.full_name || baseUser.full_name,
          phone: p.phone || baseUser.phone,
          birth_date: p.birth_date || baseUser.birth_date,
          email: p.email || baseUser.email,
          avatar_url: p.telegram_photo_url || p.vk_avatar_url || baseUser.avatar_url,
          is_pro: Boolean(p.is_pro ?? baseUser.is_pro),
        });
      } catch (e) {
        if (!cancelled) toastRef.current?.err?.(e.message || t('profile_load_failed'));
      } finally {
        if (!cancelled) setLoading(false);
      }
    })();
    return () => { cancelled = true; };
  }, [user?.id, t, login]);

  useEffect(() => {
    if (!user?.id) return;
    let cancelled = false;
    (async () => {
      setEventsLoading(true);
      try {
        const list = await api.events.list(user.id);
        if (!cancelled) setEvents(Array.isArray(list) ? list : []);
      } catch {
        if (!cancelled) setEvents([]);
      } finally {
        if (!cancelled) setEventsLoading(false);
      }
    })();
    return () => { cancelled = true; };
  }, [user?.id]);

  useEffect(() => {
    if (!user?.id) return;
    let cancelled = false;
    (async () => {
      setReservationsLoading(true);
      try {
        const list = await api.reservations.getUserReservations(user.id);
        if (!cancelled) setReservations(Array.isArray(list) ? list : []);
      } catch {
        if (!cancelled) setReservations([]);
      } finally {
        if (!cancelled) setReservationsLoading(false);
      }
    })();
    return () => { cancelled = true; };
  }, [user?.id]);

  useEffect(() => {
    if (!user?.id) return;
    let cancelled = false;
    const loadOrders = async () => {
      try {
        const remoteOrders = await api.orders.mine();
        if (cancelled) return;
        const normalized = (Array.isArray(remoteOrders) ? remoteOrders : []).map((order) => ({
          ...order,
          date: order.created_at || order.date,
          fulfillmentTime: order.fulfillment_time || order.fulfillmentTime,
          restaurantId: order.restaurant_id || order.restaurantId,
        }));
        setOrders(normalized);
        orderLoadErrorShown.current = false;
      } catch (error) {
        if (!cancelled && !orderLoadErrorShown.current) {
          toastRef.current?.err?.(error.message || t('profile_orders_load_failed'));
          orderLoadErrorShown.current = true;
        }
      }
    };
    loadOrders();
    const intervalId = window.setInterval(loadOrders, 10000);
    return () => {
      cancelled = true;
      window.clearInterval(intervalId);
    };
  }, [user?.id, t]);

  useEffect(() => {
    if (!user?.id) return;
    let cancelled = false;
    const loadLoyaltyAccount = async () => {
      try {
        const account = await api.loyalty.account();
        if (!cancelled) {
          setLoyaltyAccount(account);
          loyaltyLoadErrorShown.current = false;
        }
      } catch (error) {
        if (!cancelled && !loyaltyLoadErrorShown.current) {
          toastRef.current?.err?.(error.message || t('loyalty_account_error'));
          loyaltyLoadErrorShown.current = true;
        }
      } finally {
        if (!cancelled) setLoyaltyLoading(false);
      }
    };
    setLoyaltyLoading(true);
    loadLoyaltyAccount();
    const intervalId = window.setInterval(loadLoyaltyAccount, 10000);
    return () => {
      cancelled = true;
      window.clearInterval(intervalId);
    };
  }, [user?.id, t]);

  useEffect(() => {
    if (!user?.id) return;
    let cancelled = false;
    const loadWaitlist = async () => {
      try {
        const list = await api.reservations.myWaitlist();
        if (!cancelled) {
          const nextEntries = Array.isArray(list) ? list : [];
          const previousAvailable = new Set(
            waitlistEntriesRef.current.filter((entry) => entry.status === 'available').map((entry) => entry.id),
          );
          if (nextEntries.some((entry) => entry.status === 'available' && !previousAvailable.has(entry.id))) {
            toastRef.current?.ok?.(t('profile_waitlist_notification'));
          }
          waitlistEntriesRef.current = nextEntries;
          setWaitlistEntries(nextEntries);
          waitlistLoadErrorShown.current = false;
        }
      } catch (error) {
        if (!cancelled && !waitlistLoadErrorShown.current) {
          toastRef.current?.err?.(error.message || t('profile_waitlist_load_failed'));
          waitlistLoadErrorShown.current = true;
        }
      } finally {
        if (!cancelled) setWaitlistLoading(false);
      }
    };
    setWaitlistLoading(true);
    loadWaitlist();
    const intervalId = window.setInterval(loadWaitlist, 10000);
    return () => {
      cancelled = true;
      window.clearInterval(intervalId);
    };
  }, [user?.id, t]);

  const update = (key, value) => setForm(prev => ({ ...prev, [key]: value }));

  const cancelReservation = async (reservationId) => {
    setReservationCancelId(reservationId);
    try {
      const updated = await api.reservations.cancel(reservationId);
      setReservations((current) => current.map((reservation) => reservation.id === reservationId ? updated : reservation));
      toast.ok(t('profile_reservation_cancelled'));
    } catch (error) {
      toast.err(error.message || t('profile_cancel_reservation_error'));
    } finally {
      setReservationCancelId(null);
    }
  };

  const cancelWaitlistEntry = async (entryId) => {
    setWaitlistActionId(entryId);
    try {
      await api.reservations.cancelWaitlist(entryId);
      setWaitlistEntries((current) => {
        const next = current.filter((entry) => entry.id !== entryId);
        waitlistEntriesRef.current = next;
        return next;
      });
      toast.ok(t('profile_waitlist_cancelled'));
    } catch (error) {
      toast.err(error.message || t('profile_waitlist_action_failed'));
    } finally {
      setWaitlistActionId(null);
    }
  };

  const bookWaitlistEntry = async (entryId) => {
    setWaitlistActionId(entryId);
    try {
      await api.reservations.bookWaitlistOffer(entryId);
      const [nextWaitlist, nextReservations] = await Promise.all([
        api.reservations.myWaitlist(),
        api.reservations.getUserReservations(user.id),
      ]);
      setWaitlistEntries(Array.isArray(nextWaitlist) ? nextWaitlist : []);
      waitlistEntriesRef.current = Array.isArray(nextWaitlist) ? nextWaitlist : [];
      setReservations(Array.isArray(nextReservations) ? nextReservations : []);
      setHistoryTab('reservations');
      toast.ok(t('profile_waitlist_booked'));
    } catch (error) {
      toast.err(error.message || t('profile_waitlist_action_failed'));
    } finally {
      setWaitlistActionId(null);
    }
  };

  const save = async () => {
    if (!user?.id) return;
    if (!form.name.trim()) { toast.err(t('profile_login_required')); return; }
    setSaving(true);
    try {
      const updated = await api.auth.updateProfile(user.id, {
        name: form.name.trim(),
        full_name: form.full_name.trim(),
        phone: form.phone.trim(),
        birth_date: form.birth_date || '',
      });
      setProfile(updated);
      login({
        ...user,
        name: updated.name || form.name,
        full_name: updated.full_name || form.full_name,
        phone: updated.phone || form.phone,
        birth_date: updated.birth_date || form.birth_date,
        email: updated.email || form.email || user.email,
        avatar_url: updated.telegram_photo_url || updated.vk_avatar_url || user.avatar_url,
        is_pro: Boolean(updated.is_pro ?? user.is_pro),
      });
      toast.ok(t('profile_saved'));
    } catch (e) {
      toast.err(e.message || t('profile_save_failed'));
    } finally {
      setSaving(false);
    }
  };

  const sendEmailCode = async () => {
    if (!user?.id || !form.email) { toast.err(t('profile_email_required')); return; }
    try {
      await api.auth.sendEmailCode(user.id, form.email.trim());
      toast.ok(t('profile_email_code_sent'));
    } catch (e) {
      toast.err(e.message || t('profile_email_code_send_failed'));
    }
  };

  const confirmEmailCode = async () => {
    if (!user?.id || !emailCode.trim()) { toast.err(t('profile_email_code_required')); return; }
    try {
      const updated = await api.auth.confirmEmailCode(user.id, emailCode.trim());
      setProfile(updated);
      setEmailCode('');
      toast.ok(t('profile_email_verified'));
    } catch (e) {
      toast.err(e.message || t('profile_email_code_invalid'));
    }
  };

  const connectVk = () => {
    if (!vkClientId || !user?.id) { toast.err(t('profile_vk_unconfigured')); return; }
    window.sessionStorage.setItem('auth_return_to', window.location.pathname || '/');
    const redirectUri = `${window.location.origin}/auth/vk/callback`;
    const params = new URLSearchParams({
      client_id: vkClientId,
      redirect_uri: redirectUri,
      response_type: 'code',
      scope: 'email',
      state: `link:${user.id}`,
      v: '5.199',
    });
    window.location.href = `https://oauth.vk.com/authorize?${params.toString()}`;
  };

  const setPro = async (enabled) => {
    if (!user?.id) return;
    try {
      const updated = await api.auth.setProStatus(user.id, enabled);
      setProfile(updated);
      login({ ...user, is_pro: Boolean(updated.is_pro) });
      toast.ok(enabled ? t('profile_pro_enabled') : t('profile_pro_disabled'));
    } catch (e) {
      toast.err(e.message || t('profile_pro_update_failed'));
    }
  };

  const isPro = Boolean(profile?.is_pro || user?.is_pro);
  const isAdmin = Number(user?.role_id) === 2;

  // Favourite dishes from MENU
  const favDishes = MENU.filter(d => favorites.includes(Number(d.id)));

  return (
    <>
      <div className="modal-ov" onClick={(e) => e.target === e.currentTarget && onClose()}>
        <div className="modal">
          <div className="m-hdr">
            <div className="m-ttl"><span className="ico"><Icons.User /></span>{t('title_profile')}</div>
            <button type="button" className="m-x" onClick={onClose} aria-label={t('close')}>
              <Icons.Close />
            </button>
          </div>
          <div className="m-body">
            {loading ? (
              <p style={{ color: 'var(--muted)' }}>{t('profile_loading')}</p>
            ) : (
              <>
                {(profile?.telegram_photo_url || profile?.vk_avatar_url) && (
                  <div style={{ display: 'flex', justifyContent: 'center', marginBottom: 14 }}>
                    <img
                      src={profile.telegram_photo_url || profile.vk_avatar_url}
                      alt={t('avatar_alt')}
                      style={{ width: 64, height: 64, borderRadius: '50%', objectFit: 'cover', border: '2px solid var(--gold)' }}
                    />
                  </div>
                )}

                <div className="pro-strip">
                  <div className="pro-strip-left">
                    <div className="pro-strip-pill"><Icons.Diamond /> PRO</div>
                    <div className="pro-strip-text">
                      {isPro ? t('profile_vip_active') : t('profile_vip_pitch')}
                    </div>
                  </div>
                  <div className="pro-strip-right">
                    <button type="button" className={isPro ? 'btn btn-outline-gold' : 'btn btn-gold'} onClick={() => setProOpen(true)}>
                      {isPro ? t('profile_manage') : t('profile_upgrade_pro')}
                    </button>
                  </div>
                </div>

                {isAdmin && (
                  <div className="pro-strip" style={{ marginTop: -6 }}>
                    <div className="pro-strip-left">
                      <div className="pro-strip-pill"><Icons.Sliders /> {t('profile_admin')}</div>
                      <div className="pro-strip-text">{t('profile_admin_desc')}</div>
                    </div>
                    <div className="pro-strip-right">
                      <button type="button" className="btn btn-outline-gold" onClick={() => setAdminOpen(true)}>
                        {t('profile_admin_open_panel')}
                      </button>
                    </div>
                  </div>
                )}

                <div className="events-box">
                  <div className="events-h"><Icons.Gift /> {t('profile_events')}</div>
                  {eventsLoading ? (
                    <div className="events-muted">{t('loading')}</div>
                  ) : events.length === 0 ? (
                    <div className="events-muted">{t('profile_events_empty')}</div>
                  ) : (
                    <div className="events-list">
                      {events.slice(0, 3).map((ev) => (
                        <div key={ev.id} className={`event-card${ev.locked ? ' locked' : ''}`}>
                          <div className="event-top">
                            <div className="event-title">
                              {ev.title}
                              {ev.is_private && <span className="event-badge"><Icons.Diamond /> PRO</span>}
                            </div>
                            <div className="event-date">{ev.starts_at ? String(ev.starts_at).slice(0, 10) : t('profile_soon')}</div>
                          </div>
                          <div className="event-desc">{ev.locked ? t('profile_event_locked') : (ev.description || '')}</div>
                          {ev.locked && (
                            <button type="button" className="btn btn-outline-gold" style={{ marginTop: 10 }} onClick={() => setProOpen(true)}>
                              {t('profile_open_in_pro')}
                            </button>
                          )}
                        </div>
                      ))}
                    </div>
                  )}
                </div>

                {/* History / Favorites tabs */}
                <div className="history-box">
                  <div className="history-tabs">
                    <button type="button" className={`history-tab${historyTab === 'reservations' ? ' on' : ''}`} onClick={() => setHistoryTab('reservations')}>
                      <Icons.Cal /> {t('profile_my_reservations')}
                    </button>
                    <button type="button" className={`history-tab${historyTab === 'waitlist' ? ' on' : ''}`} onClick={() => setHistoryTab('waitlist')}>
                      {t('profile_waitlist')} {waitlistEntries.some((entry) => entry.status === 'available') && <span className="filter-count">!</span>}
                    </button>
                    <button type="button" className={`history-tab${historyTab === 'orders' ? ' on' : ''}`} onClick={() => setHistoryTab('orders')}>
                      <Icons.Menu /> {t('profile_my_orders')}
                    </button>
                    <button type="button" className={`history-tab${historyTab === 'loyalty' ? ' on' : ''}`} onClick={() => setHistoryTab('loyalty')}>
                      ✦ {t('loyalty_profile_tab')}
                    </button>
                    <button type="button" className={`history-tab${historyTab === 'favorites' ? ' on' : ''}`} onClick={() => setHistoryTab('favorites')}>
                      ♥ Избранное {favDishes.length > 0 && <span style={{ marginLeft: 4, fontSize: 10, background: 'rgba(232,74,95,0.18)', color: '#e84a5f', borderRadius: 999, padding: '1px 6px' }}>{favDishes.length}</span>}
                    </button>
                  </div>

                  {/* Reservations */}
                  {historyTab === 'reservations' && (
                    reservationsLoading ? (
                      <div className="history-empty">{t('loading')}</div>
                    ) : reservations.length === 0 ? (
                      <div className="history-empty">{t('profile_reservations_empty')}</div>
                    ) : (
                      <div className="history-list">
                        {reservations.slice().sort((a, b) => new Date(b.date + 'T' + (b.time || '00:00')) - new Date(a.date + 'T' + (a.time || '00:00'))).map(r => {
                        const canCancel = !r.is_cancelled && new Date(`${r.date}T${r.time || '00:00'}`) > new Date();
                          const status = r.is_cancelled ? t('profile_history_status_cancelled') : r.is_confirmed ? t('profile_history_status_confirmed') : t('profile_history_status_pending');
                          const statusCls = r.is_cancelled ? 'bad' : r.is_confirmed ? 'ok' : 'wait';
                          return (
                            <div key={r.id} className="history-item">
                              <div className="history-item-top">
                                <span className="history-item-date">{r.date} {r.time}</span>
                                <span className={`admin-status ${statusCls}`} style={{ fontSize: 9, padding: '3px 7px', letterSpacing: 1.5 }}>{status}</span>
                              </div>
                              <div className="history-item-meta">{t('guests_short', { count: r.guests })}{r.restaurant?.address ? ` · ${r.restaurant.address}` : ''}</div>
                              {canCancel && (
                                <button
                                  type="button"
                                  className="btn btn-ghost btn-small"
                                  style={{ marginTop: 10 }}
                                  disabled={reservationCancelId === r.id}
                                  onClick={() => cancelReservation(r.id)}
                                >
                                  {reservationCancelId === r.id ? t('loading') : t('profile_cancel_reservation')}
                                </button>
                              )}
                            </div>
                          );
                        })}
                      </div>
                    )
                  )}

                  {historyTab === 'waitlist' && (
                    waitlistLoading ? (
                      <div className="history-empty">{t('loading')}</div>
                    ) : waitlistEntries.filter((entry) => ['waiting', 'available'].includes(entry.status)).length === 0 ? (
                      <div className="history-empty">{t('profile_waitlist_empty')}</div>
                    ) : (
                      <div className="history-list">
                        {waitlistEntries.filter((entry) => ['waiting', 'available'].includes(entry.status)).map((entry) => (
                          <div key={entry.id} className="history-item">
                            <div className="history-item-top">
                              <span className="history-item-date">{entry.date} {entry.time}</span>
                              <span className={`admin-status ${entry.status === 'available' ? 'ok' : 'wait'}`}>
                                {entry.status === 'available' ? t('profile_waitlist_available') : t('profile_waitlist_waiting')}
                              </span>
                            </div>
                            <div className="history-item-meta">
                              {entry.restaurant_address} · {t('guests_short', { count: entry.guests })}
                            </div>
                            {entry.status === 'available' && (
                              <div className="history-item-meta" style={{ color: 'var(--gold)', marginTop: 6 }}>
                                {t('profile_waitlist_offer_hint')}
                              </div>
                            )}
                            <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap', marginTop: 10 }}>
                              {entry.status === 'available' && (
                                <button
                                  type="button"
                                  className="btn btn-gold btn-small"
                                  disabled={waitlistActionId === entry.id}
                                  onClick={() => bookWaitlistEntry(entry.id)}
                                >
                                  {waitlistActionId === entry.id ? t('loading') : t('profile_waitlist_book')}
                                </button>
                              )}
                              <button
                                type="button"
                                className="btn btn-ghost btn-small"
                                disabled={waitlistActionId === entry.id}
                                onClick={() => cancelWaitlistEntry(entry.id)}
                              >
                                {t('profile_waitlist_leave')}
                              </button>
                            </div>
                          </div>
                        ))}
                      </div>
                    )
                  )}

                  {/* Orders with real-time statuses */}
                  {historyTab === 'orders' && (
                    orders.length === 0 ? (
                      <div className="history-empty">{t('profile_orders_empty')}</div>
                    ) : (
                      <div className="history-list">
                        {orders.map(o => {
                        const status = o.status || 'pending';
                          const statusLabel = t(`order_status_${status}`) || ORDER_STATUS_LABELS[status] || status;
                          const statusCls = ORDER_STATUS_CLS[status] || 'wait';
                          const emoji = ORDER_STATUS_EMOJI[status] || '🕐';
                          const statusIdx = ORDER_STATUS_FLOW.indexOf(status);
                          const etaMinutes = o.estimated_ready_at
                            ? Math.max(0, Math.ceil((new Date(o.estimated_ready_at).getTime() - Date.now()) / 60000))
                            : null;
                          return (
                            <div key={o.id} className="history-item">
                              <div className="history-item-top">
                                <span className="history-item-date">
                                  {new Date(o.date).toLocaleString('ru-RU', { day: '2-digit', month: '2-digit', year: '2-digit', hour: '2-digit', minute: '2-digit' })}
                                </span>
                                <span className="history-item-total">{o.total} ₽</span>
                              </div>
                              {/* Status progress bar */}
                              <div style={{ display: 'flex', alignItems: 'center', gap: 6, margin: '8px 0 6px' }}>
                                <span className={`admin-status ${statusCls}`} style={{ fontSize: 9, padding: '3px 8px', letterSpacing: 1.5 }}>
                                  {emoji} {statusLabel}
                                </span>
                                {status !== 'cancelled' && (
                                  <div style={{ flex: 1, display: 'flex', gap: 3 }}>
                                    {ORDER_STATUS_FLOW.map((s, i) => (
                                      <div
                                        key={s}
                                        style={{
                                          flex: 1,
                                          height: 3,
                                          borderRadius: 999,
                                          background: i <= statusIdx
                                            ? 'var(--gold)'
                                            : 'rgba(255,255,255,0.10)',
                                          transition: 'background 0.4s',
                                        }}
                                      />
                                    ))}
                                  </div>
                                )}
                              </div>
                              <div className="history-item-meta">
                                {t('order_history_items', { count: o.items?.reduce((s, i) => s + i.qty, 0) || 0 })}
                                {' · '}
                                {o.fulfillment === 'pickup' ? t('order_history_fulfillment_pickup') : t('order_history_fulfillment_delivery')}
                              </div>
                              {etaMinutes !== null && !['delivered', 'cancelled'].includes(status) && (
                                <div className="history-item-meta" style={{ color: 'var(--gold)', marginTop: 6 }}>
                                  {t('order_eta_remaining', { minutes: etaMinutes })}
                                </div>
                              )}
                              {o.items?.length > 0 && (
                                <div className="history-item-dishes">
                                  {o.items.map(i => <span key={i.id} className="history-dish-chip">{i.name} ×{i.qty}</span>)}
                                </div>
                              )}
                              {onRepeatOrder && o.items?.length > 0 && (
                                <button
                                  type="button"
                                  className="btn btn-ghost"
                                  style={{ marginTop: 10, fontSize: 11, padding: '7px 14px' }}
                                  onClick={() => onRepeatOrder(o.items)}
                                >
                                  ↻ Повторить заказ
                                </button>
                              )}
                            </div>
                          );
                        })}
                      </div>
                    )
                  )}

                  {historyTab === 'loyalty' && (
                    loyaltyLoading && !loyaltyAccount ? (
                      <div className="history-empty">{t('loading')}</div>
                    ) : loyaltyAccount ? (
                      <div className="history-list">
                        <div className="history-item">
                          <div className="history-item-top">
                            <span className="history-item-date">{t('loyalty_profile_balance')}</span>
                            <span className="history-item-total">{loyaltyAccount.points_balance} {t('loyalty_points')}</span>
                          </div>
                          <div className="history-item-meta" style={{ marginTop: 8 }}>
                            {t('loyalty_profile_tier', {
                              tier: t(`loyalty_tier_${loyaltyAccount.tier_key}`),
                              percent: loyaltyAccount.earning_percent,
                            })}
                          </div>
                          <div className="history-item-meta" style={{ marginTop: 5 }}>
                            {t('loyalty_profile_spend', { amount: loyaltyAccount.lifetime_spend })}
                          </div>
                          {loyaltyAccount.next_tier_key && (
                            <div className="history-item-meta" style={{ color: 'var(--gold)', marginTop: 5 }}>
                              {t('loyalty_profile_next_tier', {
                                amount: loyaltyAccount.amount_to_next_tier,
                                tier: t(`loyalty_tier_${loyaltyAccount.next_tier_key}`),
                              })}
                            </div>
                          )}
                        </div>
                        {loyaltyAccount.transactions.length === 0 ? (
                          <div className="history-empty">{t('loyalty_profile_no_transactions')}</div>
                        ) : loyaltyAccount.transactions.map((transaction) => (
                          <div key={transaction.id} className="history-item">
                            <div className="history-item-top">
                              <span className="history-item-date">
                                {new Date(transaction.created_at).toLocaleString()}
                              </span>
                              <span className="history-item-total" style={{ color: transaction.points > 0 ? 'var(--gold)' : 'var(--muted-strong)' }}>
                                {transaction.points > 0 ? '+' : ''}{transaction.points} {t('loyalty_points')}
                              </span>
                            </div>
                            <div className="history-item-meta" style={{ marginTop: 6 }}>
                              {t(`loyalty_transaction_${transaction.kind}`)}
                              {transaction.order_id
                                ? ` · #${transaction.order_id}`
                                : transaction.blocks_total
                                  ? ` · ${t('loyalty_game_blocks_count', { count: transaction.blocks_total })}`
                                  : ''}
                            </div>
                          </div>
                        ))}
                      </div>
                    ) : (
                      <div className="history-empty">{t('loyalty_account_error')}</div>
                    )
                  )}

                  {/* Favorites */}
                  {historyTab === 'favorites' && (
                    favDishes.length === 0 ? (
                      <div className="history-empty">
                        <div style={{ fontSize: 28, marginBottom: 6 }}>♡</div>
                        Нет избранных блюд. Нажмите ♡ на карточке блюда в меню, чтобы добавить.
                      </div>
                    ) : (
                      <div style={{ display: 'flex', flexDirection: 'column', gap: 8 }}>
                        {favDishes.map(dish => (
                          <div key={dish.id} style={{
                            display: 'flex', alignItems: 'center', gap: 10,
                            border: '1px solid var(--glass-border)', borderRadius: 12,
                            padding: '10px 12px', background: 'var(--glass)',
                          }}>
                            <img
                              src={dish.img}
                              alt={dish.name}
                              style={{ width: 52, height: 52, borderRadius: 8, objectFit: 'cover', flexShrink: 0 }}
                              onError={e => { e.currentTarget.style.display = 'none'; }}
                            />
                            <div style={{ flex: 1, minWidth: 0 }}>
                              <div style={{ color: 'var(--text)', fontSize: 14, fontWeight: 500, overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>
                                {dish.name}
                              </div>
                              <div style={{ color: 'var(--gold)', fontSize: 13, marginTop: 2 }}>{dish.price} ₽</div>
                            </div>
                            <div style={{ display: 'flex', gap: 6, flexShrink: 0 }}>
                              <button
                                type="button"
                                className="btn btn-ghost"
                                style={{ padding: '6px 12px', fontSize: 11 }}
                                onClick={() => onRepeatOrder?.([{ ...dish, qty: 1 }])}
                              >
                                + В корзину
                              </button>
                              <button
                                type="button"
                                style={{
                                  width: 32, height: 32, borderRadius: '50%',
                                  border: '1px solid rgba(232,74,95,0.35)',
                                  background: 'rgba(232,74,95,0.08)',
                                  color: '#e84a5f', fontSize: 15,
                                  display: 'flex', alignItems: 'center', justifyContent: 'center',
                                  cursor: 'pointer',
                                }}
                                onClick={() => toggleFav(dish.id)}
                              >
                                ♥
                              </button>
                            </div>
                          </div>
                        ))}
                      </div>
                    )
                  )}
                </div>

                {/* Profile form */}
                <div className="fg">
                  <div className="fl">{t('auth_username')}</div>
                  <input className="fi" type="text" value={form.name} onChange={(e) => update('name', e.target.value)} />
                </div>
                <div className="fg">
                  <div className="fl">{t('profile_full_name')}</div>
                  <input className="fi" type="text" value={form.full_name} onChange={(e) => update('full_name', e.target.value)} />
                </div>
                <div className="fi-row">
                  <div className="fg">
                    <div className="fl">{t('phone_label')}</div>
                    <input className="fi" type="tel" value={form.phone} onChange={(e) => update('phone', e.target.value)} />
                  </div>
                  <div className="fg">
                    <div className="fl">{t('profile_birth_date')}</div>
                    <input className="fi" type="date" value={form.birth_date} onChange={(e) => update('birth_date', e.target.value)} />
                  </div>
                </div>

                <div className="fg">
                  <div className="fl">
                    {t('profile_email')}{' '}
                    {profile?.email_verified ? t('profile_email_verified_mark') : t('profile_email_not_verified_mark')}
                  </div>
                  <input className="fi" type="email" value={form.email} onChange={(e) => update('email', e.target.value)} placeholder="you@example.com" />
                  <div style={{ display: 'flex', gap: 8, marginTop: 8, flexWrap: 'wrap' }}>
                    <button type="button" className="btn btn-ghost" onClick={sendEmailCode}>{t('profile_send_code')}</button>
                    <input className="fi" style={{ maxWidth: 140 }} type="text" value={emailCode} onChange={(e) => setEmailCode(e.target.value)} placeholder={t('profile_code')} />
                    <button type="button" className="btn btn-outline-gold" onClick={confirmEmailCode}>{t('auth_confirm')}</button>
                  </div>
                </div>

                <div className="fg">
                  <div className="fl">{t('profile_socials')}</div>
                  <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap' }}>
                    <div style={{ fontSize: 12, color: 'var(--muted)' }}>{t('profile_telegram_disabled')}</div>
                    <button type="button" className="btn btn-ghost" onClick={connectVk}>
                      {profile?.vk_username ? `VK: ${profile.vk_username}` : t('profile_link_vk')}
                    </button>
                  </div>
                </div>

                <button className="submit" onClick={save} disabled={saving || loading}>
                  {saving ? t('profile_saving') : t('profile_save')}
                </button>
              </>
            )}
          </div>
        </div>

        <style>{`
          .pro-strip{border:1px solid var(--glass-border);border-radius:var(--r-lg);padding:12px 12px;background:radial-gradient(900px 220px at 10% 0%,rgba(201,169,110,0.14),transparent 60%),var(--glass);display:flex;align-items:center;justify-content:space-between;gap:12px;margin-bottom:18px;flex-wrap:wrap;}
          .pro-strip-left{display:flex;align-items:center;gap:12px;min-width:0;}
          .pro-strip-pill{display:inline-flex;align-items:center;gap:8px;padding:8px 12px;border-radius:999px;border:1px solid rgba(201,169,110,0.35);background:rgba(201,169,110,0.08);color:var(--gold2);font-size:10px;letter-spacing:2.6px;text-transform:uppercase;white-space:nowrap;}
          .pro-strip-pill svg{color:var(--gold);}
          .pro-strip-text{color:var(--muted-strong);font-size:12px;line-height:1.5;overflow:hidden;text-overflow:ellipsis;}
          .pro-strip-right{display:flex;align-items:center;gap:10px;flex-shrink:0;}
          .events-box{border:1px solid var(--glass-border);border-radius:var(--r-lg);padding:12px;background:var(--glass);margin:16px 0 18px;}
          .events-h{display:flex;align-items:center;gap:10px;font-family:var(--ff-d);font-size:22px;color:var(--text);margin-bottom:10px;}
          .events-h svg{color:var(--gold);}
          .events-muted{color:var(--muted);font-size:12px;line-height:1.6;}
          .events-list{display:flex;flex-direction:column;gap:10px;}
          .event-card{border:1px solid var(--glass-border);border-radius:14px;padding:10px;background:var(--glass);}
          .event-card.locked{border-color:rgba(201,169,110,0.20);background:radial-gradient(700px 120px at 10% 0%,rgba(201,169,110,0.14),var(--glass));}
          .event-top{display:flex;align-items:flex-start;justify-content:space-between;gap:10px;}
          .event-title{color:var(--text);font-size:13px;display:flex;gap:10px;flex-wrap:wrap;align-items:center;}
          .event-date{color:var(--muted2);font-size:11px;white-space:nowrap;}
          .event-badge{display:inline-flex;align-items:center;gap:6px;padding:4px 8px;border-radius:999px;border:1px solid rgba(201,169,110,0.35);background:rgba(201,169,110,0.08);color:var(--gold2);font-size:10px;letter-spacing:2px;text-transform:uppercase;}
          .event-badge svg{color:var(--gold);}
          .event-desc{margin-top:6px;color:var(--muted-strong);font-size:12px;line-height:1.55;}
          .history-box{border:1px solid var(--glass-border);border-radius:var(--r-lg);padding:12px;background:var(--glass);margin:0 0 18px;}
          .history-tabs{display:flex;gap:8px;margin-bottom:12px;flex-wrap:wrap;}
          .history-tab{display:inline-flex;align-items:center;gap:7px;padding:8px 14px;border-radius:999px;border:1px solid var(--glass-border);background:transparent;color:var(--muted);font-size:11px;letter-spacing:1.4px;text-transform:uppercase;cursor:pointer;transition:all .22s var(--ease);}
          .history-tab svg{color:var(--gold);opacity:.7;}
          .history-tab:hover{border-color:rgba(201,169,110,0.35);color:var(--text);}
          .history-tab.on{border-color:rgba(201,169,110,0.5);background:rgba(201,169,110,0.08);color:var(--gold);}
          .history-tab.on svg{opacity:1;}
          .history-empty{color:var(--muted);font-size:12px;padding:6px 0;text-align:center;line-height:1.6;}
          .history-list{display:flex;flex-direction:column;gap:8px;}
          .history-item{border:1px solid var(--glass-border);border-radius:12px;padding:10px 12px;background:var(--glass);}
          .history-item-top{display:flex;align-items:center;justify-content:space-between;gap:8px;margin-bottom:4px;}
          .history-item-date{color:var(--text);font-size:13px;font-weight:500;}
          .history-item-total{color:var(--gold);font-size:14px;font-weight:600;}
          .history-item-meta{color:var(--muted-strong);font-size:12px;line-height:1.5;}
          .history-item-dishes{display:flex;flex-wrap:wrap;gap:5px;margin-top:6px;}
          .history-dish-chip{display:inline-block;padding:3px 8px;border-radius:999px;border:1px solid var(--glass-border);background:var(--glass);color:var(--muted-strong);font-size:11px;}
        `}</style>
      </div>

      {proOpen && (
        <ProModal
          isPro={isPro}
          onActivate={() => { setPro(true); setProOpen(false); }}
          onDeactivate={() => { setPro(false); setProOpen(false); }}
          onClose={() => setProOpen(false)}
        />
      )}

      {adminOpen && <AdminModal onClose={() => setAdminOpen(false)} toast={toast} />}
    </>
  );
}
