import { useId } from "react";

/** The Conformance mark: a C that a check mark breaks out of. Used in the console, the public pages and OpenLIT. */
export function LogoMark({ size = 28, title }: { size?: number; title?: string }) {
  const id = useId().replace(/:/g, "");
  return (
    <svg width={size} height={size} viewBox="0 0 32 32" role={title ? "img" : undefined} aria-label={title}
      aria-hidden={title ? undefined : true} className="logo-mark">
      <defs>
        <linearGradient id={`lg${id}`} x1="0" y1="0" x2="1" y2="1">
          <stop offset="0" stopColor="#11857d" />
          <stop offset="1" stopColor="#0a5753" />
        </linearGradient>
      </defs>
      <rect width="32" height="32" rx="8" fill={`url(#lg${id})`} />
      <g fill="none" stroke="#fff" strokeLinecap="round" strokeLinejoin="round" strokeWidth="2.7">
        <path d="M21.66 9.16A9.2 9.2 0 1 0 21.66 22.84" />
        <path d="M11.4 16.3l3.3 3.3 9.6-9.9" />
      </g>
    </svg>
  );
}

export function Brand({ sub = "AI governance console" }: { sub?: string }) {
  return (
    <div className="brand">
      <LogoMark />
      <div>
        <div className="brand-name">Conformance</div>
        {sub && <div className="brand-sub">{sub}</div>}
      </div>
    </div>
  );
}
