export interface Bar {
  label: string;
  value: number;
  highlight?: boolean;
}

function fmt(value: number): string {
  return Number.isInteger(value) ? value.toLocaleString("en-US") : value.toLocaleString("en-US", { maximumFractionDigits: 2 });
}

/** Horizontal bar chart rendered as plain HTML on the server: no JavaScript, readable without CSS. */
export function BarChart({ title, unit = "", data, max }: { title: string; unit?: string; data: Bar[]; max?: number }) {
  const top = max ?? Math.max(...data.map((d) => d.value), 0);
  const suffix = unit === "%" ? "%" : unit ? ` ${unit}` : "";
  return (
    <figure className="bar-chart">
      <figcaption>{title}</figcaption>
      <ol>
        {data.map((d) => (
          <li key={d.label} className="bar-row" data-highlight={d.highlight ? "true" : undefined}>
            <span className="bar-label">{d.label}</span>
            <span className="bar-track">
              <span className="bar-fill" style={{ width: `${top > 0 ? (Math.max(d.value, 0) / top) * 85 : 0}%` }} />
              <span className="bar-value">
                {fmt(d.value)}
                {suffix}
              </span>
            </span>
          </li>
        ))}
      </ol>
    </figure>
  );
}
