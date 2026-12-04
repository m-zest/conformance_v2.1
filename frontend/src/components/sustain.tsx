/* Plain-language building blocks for the sustainability pages: tooltips, trust badges, ranges, bars. */
import { ReactNode, useId, useState } from "react";
import { Link } from "react-router-dom";
import { Building2, Calculator, CircleSlash, Gauge, Info } from "lucide-react";
import { co2, kwh, Range } from "../format";

export const EXPLAINED = "/sustainability/explained";

/** An "i" button with a short explanation, opened by hover, focus or tap. Always links to the explainer. */
export function InfoTip({ children, label = "More information", anchor }: { children: ReactNode; label?: string; anchor?: string }) {
  const id = useId();
  const [open, setOpen] = useState(false);
  return (
    <span className={`info-tip ${open ? "open" : ""}`} onMouseLeave={() => setOpen(false)}>
      <button type="button" className="info-btn" aria-label={label} aria-describedby={id} aria-expanded={open}
        onClick={(e) => { e.preventDefault(); e.stopPropagation(); setOpen(!open); }}>
        <Info size={13} />
      </button>
      <span role="tooltip" id={id} className="info-pop" onClick={(e) => e.stopPropagation()}>
        {children}
        <Link className="info-more" to={`${EXPLAINED}${anchor ? `#${anchor}` : ""}`}>How is this calculated?</Link>
      </span>
    </span>
  );
}

export const TRUST: Record<string, { label: string; help: string; tone: string; icon: ReactNode }> = {
  measured: {
    label: "Measured", tone: "good", icon: <Gauge size={12} />,
    help: "The power of our own server's main processor was read from the hardware while the request ran.",
  },
  estimated: {
    label: "Estimated", tone: "outline", icon: <Calculator size={12} />,
    help: "Calculated with a published scientific method, because the provider does not share the real figure.",
  },
  company_provided: {
    label: "Company-provided", tone: "accent", icon: <Building2 size={12} />,
    help: "Based on a figure your organisation supplied, such as its own measured energy or electricity supplier data.",
  },
  not_estimable: {
    label: "Can't be estimated", tone: "", icon: <CircleSlash size={12} />,
    help: "Some information a published method needs is missing, so we show no number rather than a guess.",
  },
};
export const TRUST_ORDER = ["measured", "estimated", "company_provided", "not_estimable"];

export function TrustBadge({ method, count }: { method: string; count?: number }) {
  const t = TRUST[method] ?? TRUST.not_estimable;
  return (
    <span className={`badge ${t.tone}`} title={t.help}>
      {t.icon}{t.label}{count != null ? ` ${count.toLocaleString("en-US")}` : ""}
    </span>
  );
}

/** "between 1.2 and 3.4 kg", or "1.2 kg" when both ends are the same. */
export function between(text: string): string {
  const parts = text.split("–");
  if (parts.length !== 2) return text;
  const unit = parts[1].replace(/^[\d.,\s]+/, "");
  return `between ${parts[0]} ${unit} and ${parts[1]}`.replace(/\s+/g, " ");
}
export const co2Words = (r: Range | null | undefined) => (r ? between(co2(r)) : "");
export const kwhWords = (r: Range | null | undefined) => (r ? between(kwh(r)) : "");

export function RangeNote() {
  return (
    <InfoTip label="Why a range?" anchor="labels">
      We show a range because cloud providers don't publish exact figures. The low and high ends come from the published
      method's own uncertainty; figures read from our own hardware have a single value.
    </InfoTip>
  );
}

function roundish(n: number): string {
  if (n >= 100) return Math.round(n).toLocaleString("en-US");
  if (n >= 10) return n.toFixed(0);
  if (n >= 1) return n.toFixed(1).replace(/\.0$/, "");
  return n.toPrecision(2);
}

/** A friendly range of a count: "3 to 5", or "4" when the ends round to the same. */
export function countRange(min: number, max: number): string {
  const a = roundish(min), b = roundish(max);
  return a === b ? a : `${a} to ${b}`;
}

/** Electricity of one person (all uses) as days, hours or minutes, for small or large amounts. */
export function personTime(days: { min: number; max: number }): string {
  const hi = days.max;
  if (hi >= 2) return `${countRange(days.min, days.max)} days`;
  if (hi * 24 >= 2) return `${countRange(days.min * 24, days.max * 24)} hours`;
  if (hi * 1440 >= 2) return `${countRange(days.min * 1440, days.max * 1440)} minutes`;
  return `${countRange(days.min * 86400, days.max * 86400)} seconds`;
}

export function distance(km: { min: number; max: number }): string {
  if (km.max >= 1) return `${countRange(km.min, km.max)} km`;
  return `${countRange(km.min * 1000, km.max * 1000)} metres`;
}

/** Horizontal bars for a range: the solid part is the low estimate, the light part reaches the high one. */
export function RangeBars(props: {
  items: { key: string; label: ReactNode; range: Range; hint?: string; to?: string; tag?: ReactNode; top?: boolean }[];
  format: (r: Range) => string;
  empty?: string;
}) {
  const max = Math.max(1e-30, ...props.items.map((i) => i.range.max));
  if (!props.items.length) return <div className="empty">{props.empty ?? "Nothing in this period"}</div>;
  return (
    <div className="rbars">
      {props.items.map((item) => {
        const lo = (item.range.min / max) * 100;
        const hi = (item.range.max / max) * 100;
        const inner = (
          <>
            <span className="rbar-label">{item.top && <span className="top-tag">Top 3</span>}{item.label}{item.tag}</span>
            <span className="rbar-track" aria-hidden>
              <span className="rbar-hi" style={{ width: `${Math.max(hi, 0.6)}%` }} />
              <span className="rbar-lo" style={{ width: `${Math.max(lo, 0.4)}%` }} />
            </span>
            <span className="rbar-value">{props.format(item.range)}</span>
          </>
        );
        const cls = `rbar-row ${item.top ? "is-top" : ""}`;
        return item.to
          ? <Link className={`${cls} rbar-link`} key={item.key} to={item.to} title={item.hint}>{inner}</Link>
          : <div className={cls} key={item.key} title={item.hint}>{inner}</div>;
      })}
    </div>
  );
}
