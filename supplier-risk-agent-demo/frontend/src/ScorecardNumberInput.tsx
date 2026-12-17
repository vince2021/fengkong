import { scorecardNumberInput, type ScorecardNumberDraft } from "./scorecardDraft";

export default function ScorecardNumberInput({ label, value, onChange, disabled = false, invalid = false, min, max, step, describedBy = "scorecard-number-guidance" }: {
  label: string; value: ScorecardNumberDraft; onChange: (value: ScorecardNumberDraft) => void;
  disabled?: boolean; invalid?: boolean; min?: number; max?: number; step?: number | "any";
  describedBy?: string;
}) {
  return <input type="number" aria-label={label} aria-invalid={invalid || value === "" || !Number.isFinite(value)}
    aria-describedby={describedBy} disabled={disabled} min={min} max={max} step={step ?? "any"}
    value={typeof value === "number" && !Number.isFinite(value) ? "" : value}
    onChange={event => onChange(scorecardNumberInput(event.target.value))} />;
}
