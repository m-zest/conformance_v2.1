import { useEffect, useState } from "react";
import { useSearchParams } from "react-router-dom";
import { Search, X } from "lucide-react";
import { api, query, useApi } from "../api";
import { InteractionsTable, RequestDrawer } from "../components/detail";
import { Card, Empty, ErrorBox, PageHeader, RangePicker } from "../components/ui";
import { num } from "../format";

const EXACT_LABEL: Record<string, string> = { model: "Model", team: "Team", impact_method: "Energy figure", zone: "Grid zone" };
const IMPACT_LABEL: Record<string, string> = {
  any: "has a figure", measured: "measured", estimated: "estimated", company_provided: "company-provided", not_estimable: "not estimable",
};

export default function Activity() {
  const [params, setParams] = useSearchParams();
  const selected = params.get("id");
  // Filters can come from the URL, so the overview, alerts and the chatbot can link to a filtered view.
  const [range, setRange] = useState(params.get("range") ?? (selected ? "30d" : "24h"));
  const [q, setQ] = useState(params.get("q") ?? "");
  const [debounced, setDebounced] = useState(params.get("q") ?? "");
  const [appId, setAppId] = useState(params.get("app_id") ?? "");
  const [action, setAction] = useState(params.get("action") ?? "");
  const [category, setCategory] = useState(params.get("category") ?? "");
  const [flagged, setFlagged] = useState(params.get("flagged") === "1");
  // Exact filters set by links from the Sustainability page; shown as chips that can be removed.
  const [exact, setExact] = useState<Record<string, string>>(() => {
    const found: Record<string, string> = {};
    for (const key of ["model", "team", "impact_method", "zone"]) {
      const value = params.get(key);
      if (value) found[key] = value;
    }
    return found;
  });
  const [extra, setExtra] = useState<any[]>([]);
  const [cursor, setCursor] = useState<string | null>(null);
  const meta = useApi<any>("/meta");

  useEffect(() => {
    const timer = window.setTimeout(() => setDebounced(q), 250);
    return () => window.clearTimeout(timer);
  }, [q]);

  const base = { range, q: debounced, app_id: appId, action, category, flagged, ...exact, limit: 50 };
  const path = `/activity${query(base)}`;
  const { data, error, loading } = useApi<any>(path, 15000);

  useEffect(() => {
    setExtra([]);
    setCursor(null);
  }, [path]);

  const items = [...(data?.items ?? []), ...extra];
  const next = cursor ?? data?.next_cursor;
  const more = async () => {
    const page = await api<any>(`/activity${query({ ...base, cursor: next })}`);
    setExtra([...extra, ...page.items]);
    setCursor(page.next_cursor ?? "");
  };
  const open = (id: string | null) => {
    const copy = new URLSearchParams(params);
    if (id) copy.set("id", id); else copy.delete("id");
    setParams(copy, { replace: true });
  };

  return (
    <div>
      <PageHeader title="Activity" sub="Every interaction the gateway handled or a connector observed. Prompts are stored in redacted form only.">
        <RangePicker value={range} onChange={setRange} />
      </PageHeader>
      <div className="filters">
        <div className="search"><Search size={15} />
          <input className="input" placeholder="Search user, team or model" value={q} onChange={(e) => setQ(e.target.value)} aria-label="Search" />
        </div>
        <select className="select" value={appId} onChange={(e) => setAppId(e.target.value)} aria-label="Tool">
          <option value="">All tools</option>
          {(meta.data?.apps ?? []).map((a: any) => <option key={a.id} value={a.id}>{a.name}</option>)}
        </select>
        <select className="select" value={action} onChange={(e) => setAction(e.target.value)} aria-label="Outcome">
          <option value="">Any outcome</option>
          <option value="allowed">Allowed</option>
          <option value="masked">Masked</option>
          <option value="blocked">Blocked</option>
          <option value="observed">Observed</option>
          <option value="would_enforce">Monitor mode: would enforce</option>
        </select>
        <select className="select" value={category} onChange={(e) => setCategory(e.target.value)} aria-label="Category">
          <option value="">Any category</option>
          {(meta.data?.categories ?? []).map((c: any) => <option key={c.id} value={c.id}>{c.label}</option>)}
        </select>
        <label className="row" style={{ fontSize: 13 }}>
          <input type="checkbox" checked={flagged} onChange={(e) => setFlagged(e.target.checked)} />
          Only with detected content
        </label>
        {Object.entries(exact).map(([key, value]) => (
          <span key={key} className="badge outline">
            {EXACT_LABEL[key]}: {key === "impact_method" ? IMPACT_LABEL[value] ?? value : value}
            <button className="btn ghost icon sm" style={{ width: 18, height: 18 }} aria-label={`Remove filter ${EXACT_LABEL[key]}`}
              onClick={() => setExact(Object.fromEntries(Object.entries(exact).filter(([k]) => k !== key)))}><X size={12} /></button>
          </span>
        ))}
        {data && <span className="muted" style={{ marginLeft: "auto", fontSize: 13 }}>{num(data.total)} interactions</span>}
      </div>
      <ErrorBox message={error} />
      <Card flush className={loading && !data ? "loading-fade" : ""}>
        {data && items.length === 0 ? <Empty title="No interactions match">Try a longer time range or fewer filters.</Empty> : (
          <InteractionsTable items={items} onOpen={open} selected={selected} />
        )}
        {next && (
          <div className="card-foot" style={{ textAlign: "center" }}>
            <button className="btn" onClick={more}>Load more</button>
          </div>
        )}
      </Card>
      {selected && <RequestDrawer id={selected} onClose={() => open(null)} />}
    </div>
  );
}
