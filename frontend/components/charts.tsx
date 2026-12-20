"use client";
/**
 * グラフ部品（ライブラリを使わず SVG で描く。中身を読めば仕組みが分かるように）。
 *
 * LineChart: 時系列の折れ線（複数系列）
 *   - 線は 2px、色は検証済みパレットの順番どおり（1 番目=青, 2 番目=オレンジ）。系列が 2 本以上なら凡例を出す
 *   - マウスを乗せると縦線（クロスヘア）とツールチップで、その時刻の全系列の値を表示
 *   - 「表で見る」で数値表も見られる（色や形だけに頼らない）
 *   - 縦軸は 1 本だけ。単位が違う値（例: 使用率と端末数）は別のグラフに分ける
 * BarChart: 時間帯ごとの件数（1 系列）。棒の上端は角丸 4px、棒どうしは 2px あける
 */
import { useEffect, useMemo, useRef, useState } from "react";

export type Series = { name: string; color: string; values: (number | null)[] };

/**
 * 表示幅を測る。SVG の座標の幅を実際の表示幅に合わせると、画面が広くても文字や線が拡大されない
 * （固定幅の viewBox を引き伸ばすと、軸の文字まで大きくなってしまう）
 */
function useWidth(initial = 760) {
  const ref = useRef<HTMLDivElement>(null);
  const [w, setW] = useState(initial);
  useEffect(() => {
    if (!ref.current) return;
    const ro = new ResizeObserver(([e]) => setW(Math.max(320, Math.round(e.contentRect.width))));
    ro.observe(ref.current);
    return () => ro.disconnect();
  }, []);
  return [ref, w] as const;
}
const PAD = { top: 14, right: 16, bottom: 26, left: 64 };

function niceMax(v: number): number {
  if (v <= 0) return 1;
  const p = 10 ** Math.floor(Math.log10(v));
  const n = v / p;
  return (n <= 1 ? 1 : n <= 2 ? 2 : n <= 2.5 ? 2.5 : n <= 5 ? 5 : 10) * p;
}

export function LineChart({
  title, labels, series, format, height = 220, max: fixedMax, threshold,
}: {
  title: string; labels: string[]; series: Series[]; format: (n: number) => string; height?: number;
  max?: number; threshold?: { value: number; label: string };
}) {
  const [hover, setHover] = useState<number | null>(null);
  const [wrapRef, W] = useWidth();
  const innerW = W - PAD.left - PAD.right;
  const innerH = height - PAD.top - PAD.bottom;
  const max = useMemo(
    () => fixedMax ?? niceMax(Math.max(threshold?.value ?? 0, ...series.flatMap((s) => s.values.filter((v): v is number => v !== null)))),
    [series, fixedMax, threshold],
  );
  const n = labels.length;
  const x = (i: number) => PAD.left + (n <= 1 ? innerW / 2 : (i / (n - 1)) * innerW);
  const y = (v: number) => PAD.top + innerH - (v / max) * innerH;
  const ticks = [0, 0.25, 0.5, 0.75, 1].map((t) => max * t);

  // null（データ欠け）のところで線を切る。欠けを線でつなぐと「値があった」ように見えてしまう
  const path = (vals: (number | null)[]) =>
    vals.reduce((d, v, i) => (v === null ? d : d + `${i === 0 || vals[i - 1] === null ? "M" : "L"}${x(i).toFixed(1)},${y(v).toFixed(1)} `), "");

  function onMove(e: React.MouseEvent<SVGSVGElement>) {
    const rect = e.currentTarget.getBoundingClientRect();
    const px = ((e.clientX - rect.left) / rect.width) * W;
    const i = Math.round(((px - PAD.left) / innerW) * (n - 1));
    setHover(i >= 0 && i < n ? i : null);
  }

  const hasData = series.some((s) => s.values.some((v) => v !== null));
  if (n === 0 || !hasData) return <div ref={wrapRef}><p className="muted empty">{title}: この期間のデータはありません。</p></div>;
  return (
    <figure className="chart">
      <div className="chart-head">
        <figcaption>{title}</figcaption>
        {series.length > 1 && (
          <ul className="legend">
            {series.map((s) => (
              <li key={s.name}><span className="swatch" style={{ background: s.color }} />{s.name}</li>
            ))}
          </ul>
        )}
      </div>
      <div className="chart-wrap" ref={wrapRef}>
        <svg viewBox={`0 0 ${W} ${height}`} role="img" aria-label={title} onMouseMove={onMove} onMouseLeave={() => setHover(null)}>
          {ticks.map((t) => (
            <g key={t}>
              <line x1={PAD.left} x2={W - PAD.right} y1={y(t)} y2={y(t)} className={t === 0 ? "baseline" : "grid"} />
              <text x={PAD.left - 8} y={y(t) + 4} textAnchor="end" className="axis">{format(t)}</text>
            </g>
          ))}
          {labels.map((l, i) => (i % Math.max(1, Math.ceil(n / 7)) === 0 ? (
            <text key={i} x={x(i)} y={height - 8} textAnchor="middle" className="axis">{l}</text>
          ) : null))}
          {threshold && threshold.value <= max && (
            <g>
              <line x1={PAD.left} x2={W - PAD.right} y1={y(threshold.value)} y2={y(threshold.value)} className="threshold" />
              <text x={W - PAD.right} y={y(threshold.value) - 4} textAnchor="end" className="axis">{threshold.label}</text>
            </g>
          )}
          {series.map((s) => (
            <path key={s.name} d={path(s.values)} fill="none" stroke={s.color} strokeWidth={2} strokeLinejoin="round" strokeLinecap="round" />
          ))}
          {hover !== null && (
            <g>
              <line x1={x(hover)} x2={x(hover)} y1={PAD.top} y2={PAD.top + innerH} className="crosshair" />
              {series.map((s) => s.values[hover] !== null && (
                <circle key={s.name} cx={x(hover)} cy={y(s.values[hover] as number)} r={4} fill={s.color} className="marker" />
              ))}
            </g>
          )}
        </svg>
        {hover !== null && (
          <div className="tooltip" style={{ left: `${(x(hover) / W) * 100}%` }}>
            <span className="muted">{labels[hover]}</span>
            {series.map((s) => (
              <span key={s.name}>
                <span className="swatch" style={{ background: s.color }} />
                {s.name} <strong>{s.values[hover] === null ? "—" : format(s.values[hover] as number)}</strong>
              </span>
            ))}
          </div>
        )}
      </div>
      <details>
        <summary>表で見る</summary>
        <div className="table-scroll">
          <table>
            <thead><tr><th>時刻</th>{series.map((s) => <th key={s.name} className="num">{s.name}</th>)}</tr></thead>
            <tbody>
              {labels.map((l, i) => (
                <tr key={i}><td>{l}</td>{series.map((s) => <td key={s.name} className="num">{s.values[i] === null ? "—" : format(s.values[i] as number)}</td>)}</tr>
              ))}
            </tbody>
          </table>
        </div>
      </details>
    </figure>
  );
}

export function BarChart({ title, data, height = 160 }: { title: string; data: { label: string; value: number }[]; height?: number }) {
  const [hover, setHover] = useState<number | null>(null);
  const [wrapRef, W] = useWidth();
  const innerW = W - PAD.left - PAD.right;
  const innerH = height - PAD.top - PAD.bottom;
  const max = niceMax(Math.max(1, ...data.map((d) => d.value)));
  const slot = innerW / Math.max(1, data.length);
  const barW = Math.max(2, slot - 2);
  const y = (v: number) => PAD.top + innerH - (v / max) * innerH;
  return (
    <figure className="chart">
      <div className="chart-head"><figcaption>{title}</figcaption></div>
      <div className="chart-wrap" ref={wrapRef}>
        <svg viewBox={`0 0 ${W} ${height}`} role="img" aria-label={title} onMouseLeave={() => setHover(null)}>
          {[0, 0.5, 1].map((t) => (
            <g key={t}>
              <line x1={PAD.left} x2={W - PAD.right} y1={y(max * t)} y2={y(max * t)} className={t === 0 ? "baseline" : "grid"} />
              <text x={PAD.left - 8} y={y(max * t) + 4} textAnchor="end" className="axis">{Math.round(max * t)}</text>
            </g>
          ))}
          {data.map((d, i) => {
            const every = Math.max(1, Math.ceil(data.length / Math.floor(innerW / 60)));  // 文字が重ならない間隔
            const x0 = PAD.left + i * slot + 1;
            const top = y(d.value);
            const h = y(0) - top;
            const r = Math.min(4, barW / 2, h);
            const p = h <= 0 ? "" : `M${x0},${y(0)} V${top + r} Q${x0},${top} ${x0 + r},${top} H${x0 + barW - r} Q${x0 + barW},${top} ${x0 + barW},${top + r} V${y(0)} Z`;
            return (
              <g key={i} onMouseEnter={() => setHover(i)}>
                <rect x={PAD.left + i * slot} y={PAD.top} width={slot} height={innerH} fill="transparent" />
                {p && <path d={p} className={hover === i ? "bar active" : "bar"} />}
                {i % every === 0 && <text x={x0 + barW / 2} y={height - 8} textAnchor="middle" className="axis">{d.label}</text>}
              </g>
            );
          })}
        </svg>
        {hover !== null && (
          <div className="tooltip" style={{ left: `${((PAD.left + hover * slot + slot / 2) / W) * 100}%` }}>
            <span className="muted">{data[hover].label}</span>
            <strong>{data[hover].value} 件</strong>
          </div>
        )}
      </div>
      <details>
        <summary>表で見る</summary>
        <table><tbody>{data.map((d, i) => <tr key={i}><td>{d.label}</td><td className="num">{d.value}</td></tr>)}</tbody></table>
      </details>
    </figure>
  );
}

/** 使用率のバー（表の中で使う小さな横棒）。80% 以上は注意色、95% 以上は重大色＋数値 */
export function UtilBar({ value }: { value: number | null }) {
  if (value === null) return <span className="muted">—</span>;
  const level = value >= 95 ? "critical" : value >= 80 ? "major" : "ok";
  return (
    <span className="util">
      <span className="util-track"><span className={`util-fill ${level}`} style={{ width: `${Math.min(100, value)}%` }} /></span>
      <span className="num">{value.toFixed(1)}%</span>
    </span>
  );
}
