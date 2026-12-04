import React, { useEffect, useState } from 'react';
import { useI18n } from '../../hooks/useI18n';
import './TowerGame.css';

const STORAGE_KEY = 'tower_game_progress_v1';
const GAME_WIDTH = 1000;
const STAGE_HEIGHT = 420;
const BLOCK_HEIGHT = 18;
const BLOCKS_PER_POINT = 20;
const BASE_BLOCK = { left: 320, width: 360 };

function readProgress() {
  try {
    const stored = JSON.parse(window.localStorage.getItem(STORAGE_KEY) || '{}');
    return {
      totalBlocks: Math.max(0, Math.floor(Number(stored.totalBlocks) || 0)),
      bestHeight: Math.max(0, Math.floor(Number(stored.bestHeight) || 0)),
    };
  } catch {
    return { totalBlocks: 0, bestHeight: 0 };
  }
}

function saveProgress(progress) {
  try {
    window.localStorage.setItem(STORAGE_KEY, JSON.stringify(progress));
  } catch (error) {
    window.dispatchEvent(new CustomEvent('app:toast-error', { detail: error.message }));
  }
}

function initialBlocks() {
  return [{ ...BASE_BLOCK }];
}

export function TowerGame({ toast }) {
  const { t } = useI18n();
  const [progress, setProgress] = useState(readProgress);
  const [blocks, setBlocks] = useState(initialBlocks);
  const [activeBlock, setActiveBlock] = useState({ left: 0, width: BASE_BLOCK.width, direction: 1 });
  const [gameOver, setGameOver] = useState(false);
  const [offcut, setOffcut] = useState(null);
  const height = blocks.length - 1;
  const cameraOffset = Math.max(0, height * BLOCK_HEIGHT - (STAGE_HEIGHT - 90));
  const earnedPoints = Math.floor(progress.totalBlocks / BLOCKS_PER_POINT);
  const blocksTowardNextPoint = progress.totalBlocks % BLOCKS_PER_POINT;
  const blocksUntilNextPoint = BLOCKS_PER_POINT - blocksTowardNextPoint;

  useEffect(() => {
    if (gameOver) return undefined;
    let frameId;
    let previousTime = 0;

    const animate = (time) => {
      const frameScale = previousTime ? Math.min((time - previousTime) / 16.67, 2.5) : 1;
      previousTime = time;
      setActiveBlock((current) => {
        const speed = 7 + Math.min(height * 0.18, 8);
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
  }, [gameOver, height]);

  useEffect(() => {
    if (!offcut) return undefined;
    const timeoutId = window.setTimeout(() => setOffcut(null), 650);
    return () => window.clearTimeout(timeoutId);
  }, [offcut]);

  const restart = () => {
    setBlocks(initialBlocks());
    setActiveBlock({ left: 0, width: BASE_BLOCK.width, direction: 1 });
    setOffcut(null);
    setGameOver(false);
  };

  const dropBlock = () => {
    if (gameOver) return;
    const target = blocks[blocks.length - 1];
    const movingLeft = Math.max(0, Math.min(GAME_WIDTH - activeBlock.width, activeBlock.left));
    const overlapLeft = Math.max(movingLeft, target.left);
    const overlapRight = Math.min(movingLeft + activeBlock.width, target.left + target.width);
    const overlapWidth = overlapRight - overlapLeft;

    if (overlapWidth < 34) {
      setOffcut({ left: movingLeft, width: activeBlock.width, level: blocks.length });
      setGameOver(true);
      return;
    }

    if (overlapWidth < activeBlock.width) {
      const cutLeft = movingLeft < target.left ? movingLeft : target.left + target.width;
      const cutWidth = activeBlock.width - overlapWidth;
      setOffcut({ left: cutLeft, width: cutWidth, level: blocks.length });
    }

    const nextBlocks = [...blocks, { left: overlapLeft, width: overlapWidth }];
    const nextHeight = nextBlocks.length - 1;
    const nextProgress = {
      totalBlocks: progress.totalBlocks + 1,
      bestHeight: Math.max(progress.bestHeight, nextHeight),
    };
    const pointsIncreased = Math.floor(nextProgress.totalBlocks / BLOCKS_PER_POINT) > earnedPoints;

    setBlocks(nextBlocks);
    setProgress(nextProgress);
    setActiveBlock({ left: 0, width: overlapWidth, direction: 1 });
    saveProgress(nextProgress);

    if (pointsIncreased) toast?.ok?.(t('tower_point_earned'));
  };

  return (
    <main className="tower-page">
      <section className="tower-shell" aria-labelledby="tower-title">
        <div className="tower-heading">
          <span className="tower-kicker">{t('nav_tower')}</span>
          <h1 id="tower-title">{t('tower_title')}</h1>
          <p>{t('tower_intro')}</p>
        </div>

        <div className="tower-stats" aria-live="polite">
          <div className="tower-stat tower-stat-points">
            <span className="tower-stat-label">{t('tower_points')}</span>
            <strong>{earnedPoints}</strong>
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
            <button type="button" className="btn btn-gold tower-action" onClick={gameOver ? restart : dropBlock}>
              {gameOver ? t('tower_restart') : t('tower_drop')}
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
          <small>{t('tower_local_note')}</small>
        </div>
      </section>
    </main>
  );
}
