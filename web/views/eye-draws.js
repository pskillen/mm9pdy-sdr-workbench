import { fittedLevels, kiloLabel, nominalLevels } from "../eye-model.js";
import { drawDensity } from "../plots/density.js";
import { drawXY } from "../plots/xy.js";

export const named = (list, name) => list?.find((item) => item.name === name);

// One draw function per eye the result holds: `{view: draw(canvas, extra) -> mount}`, in the Eye card's look. The card's
// canvas and the enlarged figure call the same function (`extra` adds a larger font). A closed eye draws no fitted ticks.
export function densityDraws(result, views, closed, labelOf, levelsOf = fittedLevels) {
  const nominal = nominalLevels(result.values);
  const draws = {};
  for (const { name } of views) {
    const density = named(result.density, name);
    if (density) {
      draws[name] = (canvas, extra = {}) => drawDensity(canvas, density, { levels: closed ? [] : levelsOf(result, name), nominal, label: labelOf(name), ...extra });
    }
  }
  return draws;
}

// The headline view's symbol histogram (the series called `name`) with the nominal levels dashed, or null when the
// result has none.
export function histogramDraw(result, { xTicks, label, name = "histogram" }) {
  const histogram = named(result.series, name);
  if (!histogram) return null;
  const nominal = nominalLevels(result.values);
  const refLines = nominal ? [nominal[0], nominal[1], -nominal[1], -nominal[0]].map((value) => ({ axis: "x", value })) : [];
  return (canvas, extra = {}) => drawXY(canvas, histogram, {
    kind: "bars", refLines, xFormat: kiloLabel, xTicks: xTicks(histogram), xLabel: "symbol level, kHz", yLabel: "symbols", label, ...extra,
  });
}
