import { useMemo, useRef, useState } from "react";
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
}: {
  events: AnomalyEvent[];
  config: TrendConfig | null;
  start: number;
  end: number;
}) {
  const { colors } = useTheme();
  const chart = useRef<ReactECharts>(null);
  const [expanded, setExpanded] = useState(false);
  const [evenSpacing, setEvenSpacing] = useState(true);
  const [autoFollow, setAutoFollow] = useState(true);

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
      legend: {
        top: 6,
        left: 48,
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
      grid: { left: 58, right: 42, top: 55, bottom: 112 },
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
          height: 48,
          bottom: 18,
          left: 58,
          right: 42,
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
                  formatter: "{b}: {c}",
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
                    name: "NG (Not Good)",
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
    chart.current
      ?.getEchartsInstance()
      .dispatchAction({ type: "dataZoom", start: 0, end: 100 });
  }
  function fitData() {
    if (!events.length) return;
    setAutoFollow(true);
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
      <div className="chart-tools">
        <span>
          Scroll on the chart or drag the overview slider below to inspect
          samples.
        </span>
        <div>
          <button
            type="button"
            className="button button-secondary"
            aria-pressed={evenSpacing}
            onClick={() => {
              setEvenSpacing((value) => !value);
              setAutoFollow(true);
            }}
          >
            {evenSpacing ? "Time axis" : "Even spacing"}
          </button>
          <button
            type="button"
            className="button button-secondary"
            disabled={!events.length}
            onClick={fitData}
          >
            Latest samples
          </button>
          <button
            type="button"
            className="button button-secondary"
            onClick={fullRange}
          >
            Full range
          </button>
          <button
            type="button"
            className="button button-secondary"
            aria-expanded={expanded}
            onClick={() => setExpanded((value) => !value)}
          >
            {expanded ? "Collapse chart" : "Expand chart"}
          </button>
        </div>
      </div>
      <ReactECharts
        key={evenSpacing ? "even" : "time"}
        ref={chart}
        echarts={echarts}
        option={option}
        onEvents={{
          datazoom: (params: unknown) => {
            if (params && typeof params === "object" && "batch" in params) {
              setAutoFollow(false);
            }
          },
        }}
        replaceMerge={["series", "xAxis"]}
        style={{ height: expanded ? 680 : 480, width: "100%" }}
        opts={{ renderer: "canvas" }}
      />
      <div className="chart-range-caption">
        <time>{new Date(start).toLocaleString()}</time>
        <span>
          {evenSpacing ? "Evenly spaced samples" : "Selected-range overview"}
        </span>
        <time>{new Date(end).toLocaleString()}</time>
      </div>
    </div>
  );
}
