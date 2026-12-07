// Draws a chart from the server's checked description (ituri_agent/results.py). The model never supplies a specification.
window.ituriChart = (function () {
  const INK = "#1E1F2B", MUTED = "#646878", GRID = "#E6E6EE", ACCENT = "#4B4A9E";
  const PALETTE = ["#4B4A9E", "#C17F3A", "#2E8A7A", "#B5476B", "#6F86C9", "#7A6A3A", "#8E5BB5", "#4F5B66"];

  function axisConfig() {
    return {
      font: "'Segoe UI', Roboto, Arial, sans-serif",
      axis: { labelColor: MUTED, titleColor: MUTED, gridColor: GRID, domainColor: GRID, tickColor: GRID, labelFontSize: 11, titleFontSize: 11 },
      legend: { labelColor: INK, titleColor: MUTED, orient: "top" },
      range: { category: PALETTE },
      view: { stroke: null },
    };
  }

  function spec(pub) {
    const c = pub.chart, cat = (f) => ({ field: f, type: "nominal", title: null });
    const num = (f) => ({ field: f, type: "quantitative", title: f.replace(/_/g, " ").replace("taux 100k", "taux pour 100 000") });
    const time = (f) => ({ field: f, type: "ordinal", title: "semaine", axis: { labelAngle: 0 } });
    const base = { $schema: "https://vega.github.io/schema/vega-lite/v6.json", width: "container", height: c.type === "heatmap" ? 360 : 300,
      data: { values: pub.rows }, config: axisConfig() };
    const colour = c.series ? { field: c.series, type: "nominal", title: null } : { value: ACCENT };
    const tip = pub.columns.map((f) => ({ field: f }));

    if (c.type === "line") {
      const enc = { x: time(c.x), y: num(c.y), color: colour, tooltip: tip };
      return { ...base, layer: [
        { mark: { type: "line", strokeWidth: 2.5 }, encoding: enc },
        // A week with no line in the base stays empty: no point, and the line breaks there.
        { mark: { type: "point", size: 55, filled: true, opacity: 1 }, encoding: enc },
      ] };
    }
    if (c.type === "bar") {
      const yNumeric = pub.rows.some((r) => typeof r[c.y] === "number");
      const enc = yNumeric ? { x: { ...(c.x_time ? time(c.x) : cat(c.x)), sort: c.x_time ? null : "-y", axis: { labelAngle: c.x_time ? 0 : -40 } }, y: num(c.y) }
        : { y: { ...cat(c.y), sort: "-x" }, x: num(c.x) };
      enc.color = colour;
      if (c.series) enc.xOffset = { field: c.series };
      return { ...base, mark: { type: "bar" }, encoding: { ...enc, tooltip: tip } };
    }
    if (c.type === "scatter") {
      return { ...base, mark: { type: "point", size: 80, filled: true, color: ACCENT }, encoding: { x: num(c.x), y: num(c.y), tooltip: tip } };
    }
    return { ...base, mark: { type: "rect" }, encoding: { x: c.x_time ? time(c.x) : cat(c.x), y: c.y_time ? time(c.y) : cat(c.y),
      color: { field: c.series, type: "quantitative", title: null, scale: { scheme: "purples" } }, tooltip: tip } };
  }

  async function draw(container, pub) {
    if (!pub.chart || !window.vegaEmbed) return false;
    await window.vegaEmbed(container, spec(pub), { actions: false, renderer: "svg", ast: true, expr: window.vegaInterpreter && window.vegaInterpreter.expressionInterpreter });
    return true;
  }
  return { draw, spec };
})();
