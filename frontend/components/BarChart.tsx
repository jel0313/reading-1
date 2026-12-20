"use client";
/**
 * 日別の棒グラフ（1 系列）。ライブラリを使わず SVG で描く。
 * - 1 系列なので凡例なし・単色（検証済みパレットの 1 番目の青）
 * - 棒の上端は角丸 4px、棒の間は 2px の隙間、グリッドと軸は控えめな色
 * - ホバーで値をツールチップ表示、「表で見る」で数値表も見られる（色だけに頼らない）
 */
import { useState } from "react";

type Point = { label: string; value: number };

export function BarChart({ data, format, height = 180, title }: { data: Point[]; format: (n: number) => string; height?: number; title: string }) {
  const [hover, setHover] = useState<number | null>(null);
  const width = 720;
  const pad = { top: 16, right: 8, bottom: 24, left: 56 };
  const innerW = width - pad.left - pad.right;
  const innerH = height - pad.top - pad.bottom;
  const max = Math.max(1, ...data.map((d) => d.value));
  const slot = innerW / Math.max(1, data.length);
  const barW = Math.max(2, slot - 2); // 2px の隙間
  const y = (v: number) => pad.top + innerH - (v / max) * innerH;
  const ticks = [0, 0.5, 1].map((t) => Math.round(max * t));

  return (
    <figure className="chart">
      <figcaption>{title}</figcaption>
      <div className="chart-wrap">
        <svg viewBox={`0 0 ${width} ${height}`} role="img" aria-label={title} onMouseLeave={() => setHover(null)}>
          {ticks.map((t) => (
            <g key={t}>
              <line x1={pad.left} x2={width - pad.right} y1={y(t)} y2={y(t)} className="grid" />
              <text x={pad.left - 6} y={y(t) + 4} textAnchor="end" className="axis">{format(t)}</text>
            </g>
          ))}
          {data.map((d, i) => {
            const x = pad.left + i * slot + 1;
            const h = Math.max(0, pad.top + innerH - y(d.value));
            const r = Math.min(4, barW / 2, h);
            // 上だけ角丸・下はベースラインにぴったり付ける
            const path = h <= 0 ? "" : `M${x},${y(0)} V${y(d.value) + r} Q${x},${y(d.value)} ${x + r},${y(d.value)} H${x + barW - r} Q${x + barW},${y(d.value)} ${x + barW},${y(d.value) + r} V${y(0)} Z`;
            return (
              <g key={d.label} onMouseEnter={() => setHover(i)}>
                <rect x={pad.left + i * slot} y={pad.top} width={slot} height={innerH} fill="transparent" />
                {path && <path d={path} className={hover === i ? "bar active" : "bar"} />}
              </g>
            );
          })}
          {data.map((d, i) => (i % Math.ceil(data.length / 6) === 0 ? (
            <text key={d.label} x={pad.left + i * slot + slot / 2} y={height - 6} textAnchor="middle" className="axis">{d.label.slice(5)}</text>
          ) : null))}
        </svg>
        {hover !== null && (
          <div className="tooltip" style={{ left: `${((pad.left + hover * slot + slot / 2) / width) * 100}%` }}>
            <span className="muted">{data[hover].label}</span>
            <strong>{format(data[hover].value)}</strong>
          </div>
        )}
      </div>
      <details>
        <summary>表で見る</summary>
        <table>
          <tbody>
            {data.map((d) => (
              <tr key={d.label}><td>{d.label}</td><td className="num">{format(d.value)}</td></tr>
            ))}
          </tbody>
        </table>
      </details>
    </figure>
  );
}
