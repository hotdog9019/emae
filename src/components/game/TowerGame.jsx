import React, { useEffect, useState } from 'react';
import { useAuth } from '../../hooks/useAuth';
import { useI18n } from '../../hooks/useI18n';
import { api } from '../../utils/api';
import './TowerGame.css';

const GAME_WIDTH = 1000;
const STAGE_HEIGHT = 420;
const BLOCK_HEIGHT = 18;
const BLOCKS_PER_POINT = 20;
const BASE_BLOCK = { left: 320, width: 360 };

function initialBlocks() {
  return [{ ...BASE_BLOCK }];
}

function progressFromGame(game) {
  return {
    totalBlocks: Number(game.total_blocks) || 0,
    bestHeight: Number(game.best_height) || 0,
    pointsBalance: Number(game.points_balance) || 0,
  };
}

export function TowerGame({ toast, onOpenLogin }) {
  const { user, loading: authLoading } = useAuth();
  const { t } = useI18n();
  const [progress, setProgress] = useState({ totalBlocks: 0, bestHeight: 0, pointsBalance: 0 });
  const [sessionId, setSessionId] = useState(null);
  const [sessionLoading, setSessionLoading] = useState(false);
  const [sessionError, setSessionError] = useState('');
  const [reloadKey, setReloadKey] = useState(0);
  const [isSubmitting, setIsSubmitting] = useState(false);
  const [blocks, setBlocks] = useState(initialBlocks);
  const [activeBlock, setActiveBlock] = useState({ left: 0, width: BASE_BLOCK.width, direction: 1 });
  const [gameOver, setGameOver] = useState(false);
  const [offcut, setOffcut] = useState(null);
  const height = blocks.length - 1;
  const cameraOffset = Math.max(0, height * BLOCK_HEIGHT - (STAGE_HEIGHT - 90));
  const blocksTowardNextPoint = progress.totalBlocks % BLOCKS_PER_POINT;
  const blocksUntilNextPoint = BLOCKS_PER_POINT - blocksTowardNextPoint;

  useEffect(() => {
    if (!user?.id) {
      setSessionId(null);
      setProgress({ totalBlocks: 0, bestHeight: 0, pointsBalance: 0 });
      setSessionLoading(false);
      return undefined;
    }

    let cancelled = false;
    setSessionLoading(true);
    setSessionError('');
    api.loyalty.startTowerGame()
      .then((game) => {
        if (cancelled) return;
        setSessionId(game.session_id);
        setProgress(progressFromGame(game));
        setBlocks([{ left: game.tower_left, width: game.tower_width }]);
        setActiveBlock({ left: 0, width: game.tower_width, direction: 1 });
        setOffcut(null);
        setGameOver(false);
      })
      .catch((error) => {
        if (!cancelled) setSessionError(error.message || t('tower_game_start_error'));
      })
      .finally(() => {
        if (!cancelled) setSessionLoading(false);
      });

    return () => { cancelled = true; };
  }, [user?.id, reloadKey, t]);

  useEffect(() => {
    if (gameOver || !sessionId || !user?.id) return undefined;
    let frameId;
    let previousTime = 0;

    const animate = (time) => {
      const frameScale = previousTime ? Math.min((time - previousTime) / 16.67, 2.5) : 1;
      previousTime = time;
      setActiveBlock((current) => {
        const speed = 5 + Math.min(height * 0.1, 3);
        let left = current.left + current.direction * speed * frameScale;
        let direction = current.direction;
        const maxLeft = GAME_WIDTH - current.width;
        if (left <= 0) {
          left = 0;
          direction = 1;
        } else if (left >= maxLeft) {
          left = maxLeft;
          direction = -1;
        }
        return { ...current, left, direction };
      });
      frameId = window.requestAnimationFrame(animate);
    };

    frameId = window.requestAnimationFrame(animate);
    return () => window.cancelAnimationFrame(frameId);
  }, [gameOver, height, sessionId, user?.id]);

  useEffect(() => {
    if (!offcut) return undefined;
    const timeoutId = window.setTimeout(() => setOffcut(null), 650);
    return () => window.clearTimeout(timeoutId);
  }, [offcut]);

  const restart = () => {
    setSessionLoading(true);
    setReloadKey((value) => value + 1);
  };

  const dropBlock = async () => {
    if (gameOver || isSubmitting || !sessionId) return;
    const target = blocks[blocks.length - 1];
    const movingLeft = Math.max(0, Math.min(GAME_WIDTH - activeBlock.width, activeBlock.left));
    setIsSubmitting(true);
    try {
      const result = await api.loyalty.dropTowerBlock(sessionId, height, Math.round(movingLeft));
      setProgress(progressFromGame(result));
      if (!result.accepted) {
        setOffcut({ left: movingLeft, width: activeBlock.width, level: blocks.length });
        setGameOver(true);
        return;
      }

      const overlapWidth = result.tower_width;
      if (overlapWidth < activeBlock.width) {
        const cutLeft = movingLeft < target.left ? movingLeft : target.left + target.width;
        setOffcut({ left: cutLeft, width: activeBlock.width - overlapWidth, level: blocks.length });
      }

      setBlocks((current) => [...current, { left: result.tower_left, width: result.tower_width }]);
      setActiveBlock({ left: 0, width: result.tower_width, direction: 1 });
      if (result.points_awarded > 0) toast?.ok?.(t('tower_point_earned'));
    } catch (error) {
      toast?.err?.(error.message || t('tower_game_drop_error'));
    } finally {
      setIsSubmitting(false);
    }
  };

  return (
    <main className="tower-page">
      <section className="tower-shell" aria-labelledby="tower-title">
        <div className="tower-heading">
          <span className="tower-kicker">{t('nav_tower')}</span>
          <h1 id="tower-title">{t('tower_title')}</h1>
          <p>{t('tower_intro')}</p>
        </div>

        {authLoading ? (
          <div className="tower-access-state">{t('tower_loading_account')}</div>
        ) : !user ? (
          <div className="tower-access-state">
            <p>{t('tower_login_required')}</p>
            <button type="button" className="btn btn-gold tower-action" onClick={onOpenLogin}>
              {t('tower_login_action')}
            </button>
          </div>
        ) : sessionLoading ? (
          <div className="tower-access-state">{t('tower_loading_account')}</div>
        ) : sessionError ? (
          <div className="tower-access-state" role="alert">
            <p>{sessionError}</p>
            <button type="button" className="btn btn-gold tower-action" onClick={restart}>
              {t('tower_retry')}
            </button>
          </div>
        ) : sessionId && (
          <>
            <div className="tower-stats" aria-live="polite">
              <div className="tower-stat tower-stat-points">
                <span className="tower-stat-label">{t('tower_points')}</span>
                <strong>{progress.pointsBalance}</strong>
              </div>
              <div className="tower-stat">
                <span>{t('tower_best')}</span>
                <strong>{progress.bestHeight}</strong>
              </div>
              <div className="tower-stat">
                <span>{t('tower_total_blocks')}</span>
                <strong>{progress.totalBlocks}</strong>
              </div>
            </div>

            <div className="tower-game-card">
              <div className="tower-stage" style={{ height: `${STAGE_HEIGHT}px` }}>
                <div className="tower-stage-glow" aria-hidden="true" />
                <div className="tower-stars" aria-hidden="true" />
                {blocks.map((block, index) => (
                  <div
                    key={`${index}-${block.left}-${block.width}`}
                    className={`tower-block${index === 0 ? ' tower-block-base' : ''}`}
                    style={{
                      left: `${(block.left / GAME_WIDTH) * 100}%`,
                      width: `${(block.width / GAME_WIDTH) * 100}%`,
                      bottom: `${index * BLOCK_HEIGHT - cameraOffset}px`,
                    }}
                  />
                ))}
                {!gameOver && (
                  <div
                    className="tower-block tower-block-moving"
                    style={{
                      left: `${(activeBlock.left / GAME_WIDTH) * 100}%`,
                      width: `${(activeBlock.width / GAME_WIDTH) * 100}%`,
                      bottom: `${blocks.length * BLOCK_HEIGHT + 12 - cameraOffset}px`,
                    }}
                  />
                )}
                {offcut && (
                  <div
                    className="tower-block tower-block-offcut"
                    style={{
                      left: `${(offcut.left / GAME_WIDTH) * 100}%`,
                      width: `${(offcut.width / GAME_WIDTH) * 100}%`,
                      bottom: `${offcut.level * BLOCK_HEIGHT - cameraOffset}px`,
                    }}
                  />
                )}
                <div className="tower-ground" aria-hidden="true" />
                {gameOver && (
                  <div className="tower-game-over">
                    <strong>{t('tower_game_over')}</strong>
                    <span>{t('tower_height', { count: height })}</span>
                  </div>
                )}
              </div>

              <div className="tower-controls">
                <p>{t('tower_loading_hint')}</p>
                <button
                  type="button"
                  className="btn btn-gold tower-action"
                  onClick={gameOver ? restart : dropBlock}
                  disabled={sessionLoading || isSubmitting}
                >
                  {gameOver ? t('tower_restart') : isSubmitting ? t('tower_sending') : t('tower_drop')}
                </button>
              </div>
            </div>

            <div className="tower-reward">
              <div className="tower-reward-copy">
                <strong>{t('tower_progress', { count: blocksUntilNextPoint })}</strong>
                <span>{t('tower_rule')}</span>
              </div>
              <div
                className="tower-progress-track"
                role="progressbar"
                aria-valuemin={0}
                aria-valuemax={BLOCKS_PER_POINT}
                aria-valuenow={blocksTowardNextPoint}
                aria-label={t('tower_progress', { count: blocksUntilNextPoint })}
              >
                <span style={{ width: `${(blocksTowardNextPoint / BLOCKS_PER_POINT) * 100}%` }} />
              </div>
              <small>{t('tower_bonus_note')}</small>
            </div>
          </>
        )}
      </section>
    </main>
  );
}
