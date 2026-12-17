/**
 * Line charts for pages that draw them (ADR 0004).
 *
 * A page puts `<canvas data-chart="<id>">` next to a `json_script` block with
 * that id. This script draws each canvas from its block and redraws after an
 * htmx swap. Only the Chart.js pieces a line chart needs are registered. The
 * page also carries the same numbers in an accessible table, so the chart is
 * an enhancement and never the only way to read the data.
 */

import {
  BarController,
  BarElement,
  CategoryScale,
  Chart,
  Legend,
  LinearScale,
  LineController,
  LineElement,
  PointElement,
  Tooltip,
} from "chart.js";

Chart.register(
  BarController,
  BarElement,
  CategoryScale,
  Legend,
  LinearScale,
  LineController,
  LineElement,
  PointElement,
  Tooltip,
);

/** Attribute on each chart's canvas; its value is the id of the data block. */
export const CHART_ATTRIBUTE = "data-chart";

/** Design tokens the series colours come from, in series order. */
export const SERIES_COLOR_TOKENS: readonly string[] = [
  "--color-brand",
  "--color-warning",
  "--color-success",
];

/** One line of the chart. A null value is a gap (a game without the stat). */
export interface ChartSeries {
  label: string;
  data: (number | null)[];
}

/** The JSON a page supplies for one chart. */
export interface ChartPayload {
  labels: string[];
  series: ChartSeries[];
  /** Draw the y axis upside down, so 1 is at the top (a rank chart). */
  reverse?: boolean;
  /** Title of the y axis. */
  yTitle?: string;
  /** Draw bars (a histogram) instead of lines. Lines by default. */
  kind?: "line" | "bar";
}

/**
 * Checks that parsed JSON has the shape of a chart payload.
 *
 * @param value - The parsed data block.
 * @returns Whether it can be drawn.
 */
export function isChartPayload(value: unknown): value is ChartPayload {
  if (typeof value !== "object" || value === null) {
    return false;
  }
  const { labels, series, reverse, yTitle, kind } = value as Record<string, unknown>;
  return (
    (kind === undefined || kind === "line" || kind === "bar") &&
    (reverse === undefined || typeof reverse === "boolean") &&
    (yTitle === undefined || typeof yTitle === "string") &&
    Array.isArray(labels) &&
    labels.every((label) => typeof label === "string") &&
    Array.isArray(series) &&
    series.every((item) => {
      if (typeof item !== "object" || item === null) {
        return false;
      }
      const { label, data } = item as Record<string, unknown>;
      return (
        typeof label === "string" &&
        Array.isArray(data) &&
        data.every((point) => point === null || typeof point === "number")
      );
    })
  );
}

/**
 * Reads a colour token from the page, so dark mode follows the stylesheet.
 *
 * @param token - A CSS custom property such as `--color-brand`.
 * @param fallback - Used when the property is not set.
 * @returns The colour string.
 */
export function readColor(token: string, fallback = "#4f46e5"): string {
  const value = getComputedStyle(document.documentElement).getPropertyValue(token).trim();
  return value === "" ? fallback : value;
}

/**
 * Draws a bar chart (a histogram): one bar per label, one dataset per series.
 *
 * @param canvas - The canvas to draw on.
 * @param payload - The labels and series to draw.
 * @param reduceMotion - Whether the reader asked for no animation.
 * @param text - Colour of axis text.
 * @param grid - Colour of grid lines.
 */
function drawBars(
  canvas: HTMLCanvasElement,
  payload: ChartPayload,
  reduceMotion: boolean,
  text: string,
  grid: string,
): void {
  new Chart(canvas, {
    type: "bar",
    data: {
      labels: payload.labels,
      datasets: payload.series.map((series, index) => {
        const color = readColor(SERIES_COLOR_TOKENS[index % SERIES_COLOR_TOKENS.length] ?? "");
        return { label: series.label, data: series.data, backgroundColor: color };
      }),
    },
    options: {
      responsive: true,
      maintainAspectRatio: false,
      animation: reduceMotion ? false : undefined,
      plugins: { legend: { display: false } },
      scales: {
        x: { ticks: { color: text, maxRotation: 60 }, grid: { color: grid } },
        y: {
          beginAtZero: true,
          ticks: { color: text, precision: 0 },
          grid: { color: grid },
          title: {
            display: payload.yTitle !== undefined,
            text: payload.yTitle ?? "",
            color: text,
          },
        },
      },
    },
  });
}

/**
 * Draws one chart on a canvas, replacing any chart already on it.
 *
 * @param canvas - The canvas to draw on.
 * @param payload - The labels and series to draw.
 */
export function drawChart(canvas: HTMLCanvasElement, payload: ChartPayload): void {
  Chart.getChart(canvas)?.destroy();
  const reduceMotion = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  const text = readColor("--color-ink-muted", "#555");
  const grid = readColor("--color-line", "#ddd");
  if (payload.kind === "bar") {
    drawBars(canvas, payload, reduceMotion, text, grid);
    return;
  }
  new Chart(canvas, {
    type: "line",
    data: {
      labels: payload.labels,
      datasets: payload.series.map((series, index) => {
        const color = readColor(SERIES_COLOR_TOKENS[index % SERIES_COLOR_TOKENS.length] ?? "");
        return {
          label: series.label,
          data: series.data,
          borderColor: color,
          backgroundColor: color,
          pointRadius: 4,
          pointHoverRadius: 6,
          tension: 0.2,
          spanGaps: true,
        };
      }),
    },
    options: {
      responsive: true,
      maintainAspectRatio: false,
      animation: reduceMotion ? false : undefined,
      interaction: { mode: "index", intersect: false },
      plugins: { legend: { position: "bottom", labels: { color: text } } },
      scales: {
        x: { ticks: { color: text }, grid: { color: grid } },
        y: {
          reverse: payload.reverse === true,
          ticks: { color: text, precision: 0 },
          grid: { color: grid },
          title: {
            display: payload.yTitle !== undefined,
            text: payload.yTitle ?? "",
            color: text,
          },
        },
      },
    },
  });
}

/**
 * Draws every chart in the document that has a data block.
 *
 * @param root - Where to look; the whole document by default.
 */
export function initCharts(root: ParentNode = document): void {
  for (const canvas of root.querySelectorAll<HTMLCanvasElement>(`canvas[${CHART_ATTRIBUTE}]`)) {
    const block = document.getElementById(canvas.getAttribute(CHART_ATTRIBUTE) ?? "");
    if (block === null) {
      continue;
    }
    const payload: unknown = JSON.parse(block.textContent ?? "null");
    if (isChartPayload(payload)) {
      drawChart(canvas, payload);
    }
  }
}

initCharts();
// An htmx swap brings in new canvases; drawing again is safe because
// drawChart replaces any chart already on a canvas.
document.addEventListener("htmx:after:swap", () => initCharts());
