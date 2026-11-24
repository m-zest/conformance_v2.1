import { CircleCheck, CircleDashed, CircleX, Clock, Minus, RotateCcw } from "lucide-react";

export const REVIEW_LABEL: Record<string, string> = {
  pending: "Pending", approved: "Approved", changes_requested: "Changes requested", rejected: "Rejected",
  not_applicable: "Not applicable",
};

export function ReviewBadge({ status, short }: { status: string; short?: boolean }) {
  if (status === "approved") return <span className="badge good"><CircleCheck size={12} />Approved</span>;
  if (status === "rejected") return <span className="badge critical"><CircleX size={12} />Rejected</span>;
  if (status === "changes_requested") return <span className="badge medium"><RotateCcw size={12} />{short ? "Changes" : "Changes requested"}</span>;
  if (status === "not_applicable") return <span className="badge outline"><Minus size={12} />{short ? "N/A" : "Not applicable"}</span>;
  return <span className="badge"><CircleDashed size={12} />Pending</span>;
}

export const DECISION_LABEL: Record<string, string> = {
  awaiting_review: "Awaiting review", in_review: "In review", changes_requested: "Changes requested",
  approved: "Approved", rejected: "Rejected",
};

export function DecisionBadge({ decision }: { decision: string }) {
  if (decision === "approved") return <span className="badge good"><CircleCheck size={12} />Approved</span>;
  if (decision === "rejected") return <span className="badge critical"><CircleX size={12} />Rejected</span>;
  if (decision === "changes_requested") return <span className="badge medium"><RotateCcw size={12} />Changes requested</span>;
  if (decision === "in_review") return <span className="badge accent"><Clock size={12} />In review</span>;
  return <span className="badge"><CircleDashed size={12} />Awaiting review</span>;
}

export const STAGE_LABEL: Record<string, string> = { proposed: "Proposed", pilot: "Pilot", production: "Production", retired: "Retired" };
export const RISK_LABEL: Record<string, string> = {
  unassessed: "Not assessed", minimal: "Minimal", limited: "Limited", high: "High", prohibited: "Prohibited",
};

export function RiskLabel({ risk }: { risk: string }) {
  if (risk === "high") return <span className="badge high">High</span>;
  if (risk === "prohibited") return <span className="badge critical">Prohibited</span>;
  if (risk === "unassessed") return <span className="muted">Not assessed</span>;
  return <span>{RISK_LABEL[risk] ?? risk}</span>;
}

export const AUDIENCE_LABEL: Record<string, string> = { internal: "Employees", customers: "Customers", public: "Public" };

export const DATA_HELP: Record<string, string> = {
  personal: "Names, email addresses, phone numbers, ID numbers",
  special: "Health, biometrics, religion, political opinions, sexual orientation, criminal records",
  employee: "HR records, performance reviews, salaries",
  customer: "Customer records, tickets, conversations",
  financial: "Card numbers, bank details, invoices, accounts",
  confidential: "Strategy, contracts, prices, unreleased products",
  source_code: "Code from company repositories",
  public: "Only information that is already public",
};
export const SENSITIVE = ["personal", "special", "employee", "customer", "financial"];
