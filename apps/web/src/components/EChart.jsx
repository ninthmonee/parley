import { useEffect, useRef } from 'react';
import * as echarts from 'echarts/core';
import { BarChart, LineChart } from 'echarts/charts';
import { AxisPointerComponent, GridComponent, TooltipComponent } from 'echarts/components';
import { CanvasRenderer } from 'echarts/renderers';

echarts.use([BarChart, LineChart, AxisPointerComponent, GridComponent, TooltipComponent, CanvasRenderer]);

const CSS_VAR = /var\((--[\w-]+)\)/g;

function resolveTheme(value, style) {
  if (typeof value === 'function') return value;
  if (Array.isArray(value)) return value.map(item => resolveTheme(item, style));
  if (!value || typeof value !== 'object') {
    return typeof value === 'string'
      ? value.replace(CSS_VAR, (token, name) => style.getPropertyValue(name).trim() || token)
      : value;
  }
  const next = {};
  for (const [key, item] of Object.entries(value)) next[key] = resolveTheme(item, style);
  return next;
}

export default function EChart({ option, height = 180, className = '', ariaLabel, onReady }) {
  const host = useRef(null);
  const chart = useRef(null);
  const latest = useRef({ option, onReady });
  latest.current = { option, onReady };

  useEffect(() => {
    const element = host.current;
    if (!element) return undefined;
    const instance = echarts.init(element, null, { renderer: 'canvas' });
    chart.current = instance;

    const apply = () => {
      const style = getComputedStyle(element);
      const reduced = window.matchMedia?.('(prefers-reduced-motion: reduce)').matches;
      const next = resolveTheme(latest.current.option || {}, style);
      next.animation = reduced ? false : (next.animation ?? true);
      next.textStyle = { ...(next.textStyle || {}), fontFamily: style.fontFamily };
      instance.setOption(next, { notMerge: true, lazyUpdate: true });
      latest.current.onReady?.(instance);
    };

    apply();
    const resize = new ResizeObserver(() => instance.resize());
    resize.observe(element);
    const theme = new MutationObserver(() => requestAnimationFrame(apply));
    theme.observe(document.documentElement, { attributes: true, attributeFilter: ['data-theme', 'style'] });

    return () => {
      resize.disconnect();
      theme.disconnect();
      instance.dispose();
      chart.current = null;
    };
  }, []);

  useEffect(() => {
    const instance = chart.current;
    if (!instance || !host.current) return;
    const style = getComputedStyle(host.current);
    const reduced = window.matchMedia?.('(prefers-reduced-motion: reduce)').matches;
    const next = resolveTheme(option || {}, style);
    next.animation = reduced ? false : (next.animation ?? true);
    next.textStyle = { ...(next.textStyle || {}), fontFamily: style.fontFamily };
    instance.setOption(next, { notMerge: true, lazyUpdate: true });
    onReady?.(instance);
  }, [option, onReady]);

  return <div ref={host} className={`echart ${className}`.trim()} style={{ height }} role="img" aria-label={ariaLabel} />;
}
