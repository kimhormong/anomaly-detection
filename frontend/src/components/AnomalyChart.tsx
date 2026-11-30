import { useMemo, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { useTheme } from "../hooks/useTheme";
import ReactECharts from "echarts-for-react/lib/core";
import * as echarts from "echarts/core";
import { LineChart } from "echarts/charts";
import {
  GridComponent,
  TooltipComponent,
  DataZoomComponent,
  MarkLineComponent,
  MarkAreaComponent,
  MarkPointComponent,
  LegendComponent,
} from "echarts/components";
import { CanvasRenderer } from "echarts/renderers";
import type { EChartsOption } from "echarts";
import type { AnomalyEvent } from "../types/anomaly";
import type { TrendConfig } from "../types/config";

echarts.use([
  LineChart,
  GridComponent,
  TooltipComponent,
  DataZoomComponent,
  MarkLineComponent,
  MarkAreaComponent,
  MarkPointComponent,
  LegendComponent,
  CanvasRenderer,
]);

const VISIBLE_SAMPLE_WINDOW = 25;

export default function AnomalyChart({
  events,
  config,
  start,
  end,
  toolbarTarget,
}: {
  events: AnomalyEvent[];
  config: TrendConfig | null;
  start: number;
  end: number;
  /** Element (e.g. the panel header) where the view controls are rendered. */
  toolbarTarget?: HTMLElement | null;
}) {
  const { colors } = useTheme();
  const chart = useRef<ReactECharts>(null);
  const [expanded, setExpanded] = useState(false);
  const [evenSpacing, setEvenSpacing] = useState(true);
  const [autoFollow, setAutoFollow] = useState(true);
  const [fullView, setFullView] = useState(false);

  const zoomWindow = useMemo(() => {
    if (!autoFollow || !events.length) return null;
    if (evenSpacing) {
      if (events.length <= VISIBLE_SAMPLE_WINDOW) return null;
      return {
        startValue: events.length - VISIBLE_SAMPLE_WINDOW,
        endValue: events.length - 1,
      };
    }
    const recentIdx = Math.max(0, events.length - VISIBLE_SAMPLE_WINDOW);
    const first = Date.parse(events[recentIdx].timestamp);
    const last = Date.parse(events[events.length - 1].timestamp);
    const totalRange = Math.max(end - start, 1000);
    const dataSpan = Math.max(last - first, 0);
    if (recentIdx === 0 && dataSpan >= totalRange * 0.6) return null;
    const targetSpan = Math.min(totalRange, Math.max(dataSpan * 1.2, 45000));
    const padRight = Math.max(targetSpan * 0.06, 2000);
    const viewEnd = Math.min(end, last + padRight);
    const viewStart = Math.max(start, viewEnd - targetSpan);
    return { startValue: viewStart, endValue: viewEnd };
  }, [autoFollow, evenSpacing, events, start, end]);

  const option = useMemo<EChartsOption>(() => {
    let maximum = 1;
    for (const event of events)
      maximum = Math.max(
        maximum,
        event.score * 1.1,
        (event.moving_average ?? 0) * 1.1,
      );
    if (config?.enabled)
      maximum = Math.max(maximum, config.critical_threshold * 1.12);
    maximum = Math.ceil(maximum * 5) / 5;

    const categorySlots = events.map((_, index) => String(index));
    const formatSlotLabel = (value: string | number) => {
      const item = events[Number(value)];
      if (!item) return "";
      return new Date(item.timestamp).toLocaleTimeString(undefined, {
        hour: "2-digit",
        minute: "2-digit",
        second: "2-digit",
      });
    };

    return {
      animation: false,
      textStyle: { color: colors.text, fontSize: 13 },
      color: [colors.accent, colors.average],
      // Right-aligned so it never covers the "Score" axis title at top left.
      legend: {
        top: 4,
        right: 36,
        textStyle: { color: colors.muted, fontSize: 13 },
        itemGap: 24,
        data: ["Anomaly score", "Moving average"],
      },
      tooltip: {
        trigger: "axis",
        confine: true,
        backgroundColor: colors.surface,
        borderColor: colors.border,
        textStyle: { color: colors.text, fontSize: 13 },
        axisPointer: {
          type: "cross",
          label: {
            backgroundColor: colors.subtle,
            color: colors.text,
            formatter: (params) =>
              evenSpacing && params.axisDimension === "x"
                ? formatSlotLabel(String(params.value))
                : typeof params.value === "number"
                  ? params.axisDimension === "x"
                    ? new Date(params.value).toLocaleTimeString()
                    : params.value.toFixed(4)
                  : String(params.value),
          },
        },
        valueFormatter: (value) =>
          typeof value === "number" ? value.toFixed(4) : String(value),
      },
      grid: { left: 52, right: 36, top: 40, bottom: 76 },
      xAxis: evenSpacing
        ? {
            type: "category",
            boundaryGap: true,
            data: categorySlots,
            axisLine: { lineStyle: { color: colors.border } },
            axisTick: { show: false },
            axisLabel: {
              color: colors.muted,
              hideOverlap: true,
              fontSize: 13,
              formatter: formatSlotLabel,
            },
          }
        : {
            type: "time",
            min: start,
            max: end,
            axisLine: { lineStyle: { color: colors.border } },
            axisTick: { show: false },
            axisLabel: { color: colors.muted, hideOverlap: true, fontSize: 13 },
          },
      yAxis: {
        type: "value",
        name: "Score",
        nameTextStyle: { color: colors.muted, padding: [0, 0, 0, 4] },
        min: 0,
        max: maximum,
        axisLabel: {
          color: colors.muted,
          fontSize: 13,
          formatter: (value: number) => Number(value.toFixed(3)).toString(),
        },
        splitLine: { lineStyle: { color: colors.grid } },
      },
      dataZoom: [
        {
          id: "trend-inside",
          type: "inside",
          filterMode: "none",
          zoomOnMouseWheel: true,
          moveOnMouseWheel: false,
          preventDefaultMouseMove: false,
          ...(zoomWindow ?? {}),
        },
        {
          id: "trend-overview",
          type: "slider",
          filterMode: "none",
          height: 30,
          bottom: 12,
          left: 52,
          right: 36,
          borderColor: colors.border,
          fillerColor: colors.chartSelection,
          backgroundColor: colors.subtle,
          brushSelect: true,
          ...(zoomWindow ?? {}),
          dataBackground: {
            lineStyle: { color: colors.muted },
            areaStyle: { color: colors.grid },
          },
          selectedDataBackground: {
            lineStyle: { color: colors.accent },
            areaStyle: { color: colors.chartSelection },
          },
          handleStyle: { color: colors.accent },
          moveHandleStyle: { color: colors.average },
          showDetail: false,
        },
      ],
      series: [
        {
          id: "anomaly-score",
          name: "Anomaly score",
          type: "line",
          showSymbol: evenSpacing || events.length <= 150,
          symbolSize: 7,
          lineStyle: { width: 2 },
          areaStyle: { color: colors.chartArea },
          data: evenSpacing
            ? events.map((e) => e.score)
            : events.map((e) => [e.timestamp, e.score]),
          markPoint: events.length
            ? {
                symbol: "circle",
                symbolSize: 8,
                label: { show: false },
                data: [{ type: "max", name: "Peak score" }],
              }
            : undefined,
          markArea: config?.enabled
            ? {
                silent: true,
                label: { show: false },
                data: [
                  [
                    {
                      yAxis: config.warning_threshold,
                      itemStyle: { color: colors.amberBg, opacity: 0.35 },
                    },
                    { yAxis: config.critical_threshold },
                  ],
                  [
                    {
                      yAxis: config.critical_threshold,
                      itemStyle: { color: colors.redBg, opacity: 0.35 },
                    },
                    { yAxis: maximum },
                  ],
                ],
              }
            : undefined,
          markLine: config?.enabled
            ? {
                silent: true,
                symbol: "none",
                label: {
                  position: "insideEndTop",
                  formatter: "{b} {c}",
                  fontSize: 12,
                  color: colors.muted,
                },
                data: [
                  {
                    name: "Warning",
                    yAxis: config.warning_threshold,
                    lineStyle: { color: colors.amber, type: "dashed" },
                  },
                  {
                    name: "NG",
                    yAxis: config.critical_threshold,
                    lineStyle: { color: colors.red, type: "dashed" },
                  },
                ],
              }
            : undefined,
        },
        {
          id: "moving-average",
          name: "Moving average",
          type: "line",
          showSymbol: false,
          lineStyle: { width: 2.8, type: "dashed" },
          data: evenSpacing
            ? events.map((e) => e.moving_average ?? null)
            : events.map((e) => [e.timestamp, e.moving_average ?? null]),
        },
      ],
    };
  }, [events, config, start, end, colors, evenSpacing, zoomWindow]);

  function fullRange() {
    setAutoFollow(false);
    setFullView(true);
    chart.current
      ?.getEchartsInstance()
      .dispatchAction({ type: "dataZoom", start: 0, end: 100 });
  }
  function fitData() {
    if (!events.length) return;
    setAutoFollow(true);
    setFullView(false);
    if (evenSpacing) {
      chart.current?.getEchartsInstance().dispatchAction({
        type: "dataZoom",
        startValue: Math.max(0, events.length - VISIBLE_SAMPLE_WINDOW),
        endValue: events.length - 1,
      });
      return;
    }
    let first = end,
      last = start;
    for (const event of events) {
      const time = Date.parse(event.timestamp);
      first = Math.min(first, time);
      last = Math.max(last, time);
    }
    const padding = Math.max((last - first) * 0.06, 2000);
    chart.current?.getEchartsInstance().dispatchAction({
      type: "dataZoom",
      startValue: Math.max(start, first - padding),
      endValue: Math.min(end, last + padding),
    });
  }
  return (
    <div className="score-chart">
      {toolbarTarget &&
        createPortal(
          <div className="chart-toolbar" role="toolbar" aria-label="Chart view">
            <div
              className="segmented"
              role="group"
              aria-label="Visible window"
              title="Scroll on the chart or drag the slider below to zoom"
            >
              <button
                type="button"
                aria-pressed={autoFollow}
                disabled={!events.length}
                onClick={fitData}
              >
                Latest
              </button>
              <button
                type="button"
                aria-pressed={!autoFollow && fullView}
                onClick={fullRange}
              >
                Full range
              </button>
            </div>
            <div className="segmented" role="group" aria-label="X axis">
              <button
                type="button"
                aria-pressed={evenSpacing}
                onClick={() => {
                  setEvenSpacing(true);
                  setAutoFollow(true);
                }}
              >
                Samples
              </button>
              <button
                type="button"
                aria-pressed={!evenSpacing}
                onClick={() => {
                  setEvenSpacing(false);
                  setAutoFollow(true);
                }}
              >
                Time
              </button>
            </div>
            <button
              type="button"
              className="button button-secondary chart-expand"
              aria-expanded={expanded}
              onClick={() => setExpanded((value) => !value)}
            >
              {expanded ? "Collapse" : "Expand"}
            </button>
          </div>,
          toolbarTarget,
        )}
      <ReactECharts
        key={evenSpacing ? "even" : "time"}
        ref={chart}
        echarts={echarts}
        option={option}
        onEvents={{
          datazoom: (params: unknown) => {
            if (params && typeof params === "object" && "batch" in params) {
              setAutoFollow(false);
              setFullView(false);
            }
          },
        }}
        replaceMerge={["series", "xAxis"]}
        style={{ height: expanded ? 640 : 340, width: "100%" }}
        opts={{ renderer: "canvas" }}
      />
    </div>
  );
}
