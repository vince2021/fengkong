import { assessComparisonNumbers, comparisonNumberFields, type ComparisonNumberDraft } from "./modelComparisonDraft";
import { scorecardNumberInput } from "./scorecardDraft";

export default function ModelComparisonParameters({ draft, onChange, disabled }: {
  draft: ComparisonNumberDraft; onChange: (draft: ComparisonNumberDraft) => void; disabled: boolean;
}) {
  const { errors } = assessComparisonNumbers(draft);
  return <fieldset disabled={disabled} className="comparison-threshold-grid"><legend>候选比较门槛</legend>
    {comparisonNumberFields.map(row => <label key={row.key}><span>{row.label}</span>
      <input type="number" aria-label={row.label} min={row.min} max={row.max} step={row.step} value={draft[row.key]}
        aria-invalid={errors.some(error => error.field === row.key)}
        onChange={event => onChange({ ...draft, [row.key]: scorecardNumberInput(event.target.value) })} />
      <small>{row.help}</small>
    </label>)}
    {errors.length > 0 && <div role="alert">{errors.map(error => <p key={error.field}>{error.message}</p>)}</div>}
  </fieldset>;
}
