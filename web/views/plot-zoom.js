import htm from "htm";
import { h } from "preact";

const html = htm.bind(h);

export function PlotZoom({ axis }) {
  const zoom = (factor) => axis.zoom(factor, (axis.view.t0 + axis.view.t1) / 2);
  return html`<div class="plot-zoom" role="group" aria-label="Time zoom">
    <span>Ctrl + wheel to zoom</span>
    <button type="button" aria-label="Zoom out" onClick=${() => zoom(0.5)}>−</button>
    <button type="button" aria-label="Zoom in" onClick=${() => zoom(2)}>+</button>
  </div>`;
}
