import { useMemo } from "react";
import ReactECharts from "echarts-for-react/lib/core";
import * as echarts from "echarts/core";
import { ScatterChart } from "echarts/charts";
import {
  DataZoomComponent,
  GridComponent,
  MarkLineComponent,
  TooltipComponent,
} from "echarts/components";
import { CanvasRenderer } from "echarts/renderers";
import type { EChartsOption } from "echarts";
import { useTheme } from "../hooks/useTheme";
import type { PointLabel, ScorePoint } from "../types/anomaly";

echarts.use([
  ScatterChart,
  DataZoomComponent,
  GridComponent,
  MarkLineComponent,
  TooltipComponent,
  CanvasRenderer,
]);

// [inspection number, score, product_id, image prefix, time in ms]
export type ScatterDatum = [number, number, string, string, number];

// Groups points by label in the shape ECharts plots. The x value is the
// inspection's position, oldest = 1, so bursts of results separated by idle
// days sit side by side instead of being squashed by empty time.
export function scatterSeries(
  points: ScorePoint[],
): Record<PointLabel, ScatterDatum[]> {
  const groups: Record<PointLabel, ScatterDatum[]> = {
    good: [],
    defective: [],
    unlabelled: [],
  };
  for (let i = points.length - 1; i >= 0; i -= 1) {
    const p = points[i];
    groups[p.label].push([
      points.length - i,
      p.score,
      p.product_id ?? "",
      p.image ?? "",
      Date.parse(p.timestamp),
    ]);
  }
  return groups;
}

const legendText: Record<PointLabel, string> = {
  good: "Good items",
  defective: "Defective items",
  unlabelled: "Results without a label",
};
const labelText: Record<PointLabel, string> = {
  good: "Good item",
  defective: "Defective item",
  unlabelled: "No label",
};

export default function ScoreScatterChart({
  points,
  threshold,
  trialThreshold,
  selectedImage,
  onSelectImage,
}: {
  points: ScorePoint[];
  threshold: number;
  /** A threshold being previewed; drawn as a second line. */
  trialThreshold?: number;
  selectedImage: string;
  onSelectImage: (image: string) => void;
}) {
  const { colors } = useTheme();
  const groups = useMemo(() => scatterSeries(points), [points]);
  const style: Record<PointLabel, { color: string; symbol: string }> = {
    good: { color: colors.blue, symbol: "circle" },
    defective: { color: colors.red, symbol: "diamond" },
    unlabelled: { color: colors.average, symbol: "circle" },
  };
  const shown = (Object.keys(groups) as PointLabel[]).filter(
    (label) => groups[label].length,
  );
  const maxScore = points.reduce((max, p) => Math.max(max, p.score), 0);

  const option = useMemo<EChartsOption>(
    () => ({
      animation: false,
      grid: { left: 40, right: 16, top: 22, bottom: 40 },
      tooltip: {
        trigger: "item",
        backgroundColor: colors.surface,
        borderColor: colors.border,
        textStyle: { color: colors.text, fontSize: 12 },
        formatter: (params) => {
          const item = Array.isArray(params) ? params[0] : params;
          const [order, score, productId, image, time] =
            item.value as ScatterDatum;
          return [
            `${item.marker} ${item.seriesName}`,
            productId || "No product ID",
            `Score ${score.toFixed(4)}`,
            `Inspection ${order.toLocaleString()} · ${new Date(time).toLocaleString()}`,
            image ? "Select to show this image's results" : "",
          ]
            .filter(Boolean)
            .join("<br/>");
        },
      },
      dataZoom: [{ type: "inside", xAxisIndex: 0 }],
      xAxis: {
        type: "value",
        min: 1,
        max: Math.max(points.length, 2),
        minInterval: 1,
        axisLabel: { color: colors.muted, hideOverlap: true },
        axisLine: { lineStyle: { color: colors.border } },
        splitLine: { show: false },
        name: "Inspection (oldest → newest)",
        nameLocation: "middle",
        nameGap: 24,
        nameTextStyle: { color: colors.muted },
      },
      yAxis: {
        type: "value",
        min: 0,
        max: maxScore <= 1 ? 1 : undefined,
        axisLabel: { color: colors.muted },
        splitLine: { lineStyle: { color: colors.grid } },
      },
      series: shown.map((label, index) => ({
        type: "scatter",
        name: labelText[label],
        data: groups[label].map((datum) => {
          const selected = Boolean(selectedImage) && datum[3] === selectedImage;
          const dimmed = Boolean(selectedImage) && !selected;
          return {
            value: datum,
            symbolSize: selected ? 11 : 7,
            itemStyle: { opacity: dimmed ? 0.15 : selected ? 1 : 0.6 },
            z: selected ? 3 : 2,
          };
        }),
        symbol: style[label].symbol,
        itemStyle: { color: style[label].color },
        emphasis: { scale: 1.6 },
        large: groups[label].length > 2000 && !selectedImage,
        markLine:
          index === 0
            ? {
                silent: true,
                symbol: "none",
                lineStyle: { color: colors.muted, type: "dashed", width: 1.5 },
                label: {
                  formatter: `NG ${threshold.toFixed(2)}`,
                  color: colors.muted,
                  position: "insideEndTop",
                },
                data: [
                  { yAxis: threshold },
                  ...(trialThreshold === undefined
                    ? []
                    : [
                        {
                          yAxis: trialThreshold,
                          lineStyle: {
                            color: colors.accent,
                            type: "solid" as const,
                            width: 2,
                          },
                          label: {
                            formatter: `Trial ${trialThreshold.toFixed(2)}`,
                            color: colors.accent,
                            position: "insideStartTop" as const,
                          },
                        },
                      ]),
                ],
              }
            : undefined,
      })),
    }),
    [
      groups,
      shown,
      threshold,
      trialThreshold,
      selectedImage,
      maxScore,
      colors,
      points.length,
    ],
  );

  return (
    <div className="score-spread">
      <div className="score-spread-legend" aria-hidden="true">
        {shown.map((label) => (
          <span key={label}>
            <i
              className={`score-legend-${style[label].symbol}`}
              style={{ background: style[label].color }}
            />
            {legendText[label]}
          </span>
        ))}
        <span>
          <i className="score-spread-threshold" />
          NG threshold
        </span>
      </div>
      <ReactECharts
        echarts={echarts}
        option={option}
        notMerge
        style={{ height: 250 }}
        onEvents={{
          click: (params: { value?: ScatterDatum }) => {
            const image = params.value?.[3];
            if (image) onSelectImage(image);
          },
        }}
        aria-label="Each inspection result's score in inspection order, by whether the item was good or defective, with the NG threshold"
      />
    </div>
  );
}
