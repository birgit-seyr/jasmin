interface WeeklyPlanSizerRowProps {
  /** Every name a cell can show this week. */
  labels: string[];
  days: number[];
  /** A filled cell carries a remove button, which takes room too. */
  canEdit: boolean;
}

/**
 * An invisible row that gives every weekday column the width of the widest
 * name of all, not only of those planned in it: each of its cells holds every
 * name, stacked, in a filled cell's box. It has no height.
 */
export default function WeeklyPlanSizerRow({
  labels,
  days,
  canEdit,
}: WeeklyPlanSizerRowProps) {
  return (
    <tbody aria-hidden="true">
      <tr className="weekly-plan-sizer-row">
        <td />
        {days.map((day) => (
          <td key={day} className="weekly-plan-cell">
            <div className="dnd-cell dnd-cell--filled">
              <span className="weekly-plan-sizer-labels">
                {labels.map((label) => (
                  <span key={label}>{label}</span>
                ))}
              </span>
              {canEdit && <span className="dnd-cell-remove" />}
            </div>
          </td>
        ))}
      </tr>
    </tbody>
  );
}
