import htm from "htm";
import { h } from "preact";
import { useLayoutEffect, useRef } from "preact/hooks";
import { attachGestures, attachWheelZoom } from "../plots/axis.js";
import { attachMarkGestures } from "../plots/mark-gestures.js";

const html = htm.bind(h);

export function useMarkPlot(surface, plot, axis, marking, { lanes = false, onPreview, onComplete } = {}) {
  useLayoutEffect(() => {
    if (!axis) return;
    const el = surface.current;
    const canvas = plot.current;
    if (!marking) return lanes ? attachGestures(el, axis, null, canvas) : undefined;
    const detachMark = attachMarkGestures(el, axis, canvas, onPreview, onComplete);
    const detachWheel = lanes ? attachWheelZoom(el, axis, canvas) : null;
    return () => {
      detachMark();
      detachWheel?.();
    };
  }, [axis, marking, lanes, onPreview, onComplete]);
}

export function MarkOverlay({ axis, span }) {
  const overlay = useRef(null);
  useLayoutEffect(() => {
    const node = overlay.current;
    const place = () => {
      const left = Math.max(0, axis.toX(span.t0, 100));
      const right = Math.min(100, axis.toX(span.t1, 100));
      node.hidden = right <= left;
      node.style.left = `${left}%`;
      node.style.width = `${Math.max(0, right - left)}%`;
    };
    place();
    return axis.subscribe(place);
  }, [axis, span]);
  return html`<div class="mark-layer" aria-hidden="true"><div class="mark-span" ref=${overlay}></div></div>`;
}
