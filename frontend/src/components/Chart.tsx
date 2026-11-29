"use client";

/**
 * A time-series chart for the dashboard, built on `lightweight-charts`.
 *
 * Why this exists rather than a table: a blotter of fifteen fills is a list of moments, and the shape
 * between them — the price walk, the equity curve — is the thing a reader actually wants to see. The
 * dependency was already in `package.json` and unused; this is the first thing that renders it.
 *
 * Three rules from `docs/03` §3.3 shape it, the same ones that shape every other component:
 *
 *  1. **Colour is never the sole signal.** A canvas line is invisible to a screen reader and ambiguous
 *     in greyscale, so the chart is paired with a text summary beneath it (points, last, low, high) and
 *     an `aria-label`. The number is the fact; the line is the shape of it.
 *  2. **The values are a visual reconstruction, not the system of record.** `lightweight-charts` takes
 *     JS numbers, so the string-decimals the blotter stores are parsed to floats here for drawing only.
 *     Every authoritative figure stays a string in the tables beside this; nothing here is quoted as a
 *     price. This is the same float-for-display arithmetic `portfolio/page.tsx` already does for
 *     concentration, kept in one place.
 *  3. **It must not reach a third party or break SSR.** The library touches `window`, so it is imported
 *     dynamically inside an effect — never at module top — which keeps the server render empty rather
 *     than crashing and adds no runtime call.
 */

import { useEffect, useRef } from "react";

import type { IChartApi, ISeriesApi, UTCTimestamp } from "lightweight-charts";

/** One point on the chart. `time` is UNIX seconds (what `lightweight-charts` wants for intraday). */
export interface ChartPoint {
  time: number;
  value: number;
}

export function TimeSeriesChart({
  data,
  color = "#3498db",
  title,
  ariaLabel,
  height = 220,
  valuePrefix = "",
  valueDigits = 2,
  empty = "Nothing to draw yet.",
}: {
  data: ChartPoint[];
  /** Line/area colour. Paired with the text summary below — never the only carrier of meaning. */
  color?: string;
  /** Series title drawn in the chart's top-left corner. */
  title?: string;
  /** The text alternative read aloud in place of the canvas. */
  ariaLabel: string;
  height?: number;
  valuePrefix?: string;
  valueDigits?: number;
  empty?: string;
}) {
  const containerRef = useRef<HTMLDivElement | null>(null);
  const chartRef = useRef<IChartApi | null>(null);
  const seriesRef = useRef<ISeriesApi<"Area"> | null>(null);
  /** Latest data, readable from the async create effect without making it a dependency. */
  const dataRef = useRef<ChartPoint[]>(data);

  // Sort once, ascending and de-duplicated: lightweight-charts refuses out-of-order or repeated times.
  const points = toSeries(data);

  // Create the chart once. The config values are literals at each call site, so this effect does not
  // re-run in practice; reading the data through `dataRef` keeps `data` out of these deps.
  useEffect(() => {
    let disposed = false;
    void (async () => {
      const el = containerRef.current;
      if (!el) return;
      const { createChart, ColorType, CrosshairMode } = await import("lightweight-charts");
      if (disposed || !containerRef.current) return;
      const chart = createChart(containerRef.current, {
        autoSize: true,
        layout: {
          background: { type: ColorType.Solid, color: "transparent" },
          textColor: "#8b9bb4",
          fontFamily:
            '"JetBrains Mono", ui-monospace, SFMono-Regular, "SF Mono", Menlo, Consolas, monospace',
          fontSize: 11,
        },
        grid: { vertLines: { color: "#1f2b3a" }, horzLines: { color: "#1f2b3a" } },
        rightPriceScale: { borderColor: "#1f2b3a" },
        timeScale: { borderColor: "#1f2b3a", timeVisible: true, secondsVisible: false },
        crosshair: { mode: CrosshairMode.Normal },
        localization: {
          priceFormatter: (price: number) => `${valuePrefix}${price.toFixed(valueDigits)}`,
        },
      });
      const series = chart.addAreaSeries({
        title,
        lineColor: color,
        topColor: `${color}55`,
        bottomColor: `${color}00`,
        lineWidth: 2,
        priceLineColor: color,
        lastValueVisible: true,
      });
      chartRef.current = chart;
      seriesRef.current = series;
      applyData(series, chart, dataRef.current, color);
    })();
    return () => {
      disposed = true;
      chartRef.current?.remove();
      chartRef.current = null;
      seriesRef.current = null;
    };
  }, [color, title, valuePrefix, valueDigits]);

  // Push new data whenever it changes (and on the first render after the async create resolves).
  // Depends on `data`, not the per-render `points` array — `applyData` normalises internally, and a
  // fresh array reference every render would otherwise re-set the series and refit on each paint.
  useEffect(() => {
    dataRef.current = data;
    if (seriesRef.current && chartRef.current) {
      applyData(seriesRef.current, chartRef.current, data, color);
    }
  }, [data, color]);

  const values = points.map((point) => point.value);
  const hasData = values.length > 0;
  const last = values[values.length - 1] ?? 0;
  const low = hasData ? Math.min(...values) : 0;
  const high = hasData ? Math.max(...values) : 0;
  const fmt = (n: number) => `${valuePrefix}${n.toFixed(valueDigits)}`;

  return (
    <figure className="relative m-0">
      {/* The container is mounted even when there is no data yet, and that is load-bearing: the blotter
          is fetched client-side, so on first render `data` is empty. An early return here would unmount
          the ref, the create effect would attach to nothing, and the chart would never appear when the
          fills arrived — a component that renders an empty box while claiming to be a chart. Keeping the
          div mounted means the chart exists from mount and is only ever fed, never rebuilt. */}
      <div ref={containerRef} role="img" aria-label={ariaLabel} style={{ height, width: "100%" }} />
      {hasData ? (
        <figcaption className="label mt-2">
          {points.length} points · last <span className="numeric text-secondary">{fmt(last)}</span> · low{" "}
          <span className="numeric text-secondary">{fmt(low)}</span> · high{" "}
          <span className="numeric text-secondary">{fmt(high)}</span>
        </figcaption>
      ) : (
        <p
          className="absolute inset-0 flex items-center justify-center px-4 text-center text-data text-muted"
          style={{ height }}
        >
          {empty}
        </p>
      )}
    </figure>
  );
}

function applyData(
  series: ISeriesApi<"Area">,
  chart: IChartApi,
  data: ChartPoint[],
  color: string,
): void {
  const points = toSeries(data);
  series.applyOptions({ lineColor: color, topColor: `${color}55`, bottomColor: `${color}00` });
  series.setData(points.map((point) => ({ time: point.time as UTCTimestamp, value: point.value })));
  chart.timeScale().fitContent();
}

/**
 * Normalise to what `lightweight-charts` requires: ascending, unique integer-second timestamps. Ties
 * (two fills in the same second) are nudged forward by one second rather than dropped, so no real row
 * disappears from the picture — a dropped fill would understate the curve.
 */
function toSeries(data: ChartPoint[]): ChartPoint[] {
  const sorted = [...data].sort((left, right) => left.time - right.time);
  const out: ChartPoint[] = [];
  let lastTime = -Infinity;
  for (const point of sorted) {
    const time = point.time <= lastTime ? lastTime + 1 : point.time;
    out.push({ time, value: point.value });
    lastTime = time;
  }
  return out;
}
