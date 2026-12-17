import type { BrokerProjectChoice, ProjectRef } from '@/types';
import { ProjectPicker } from './ProjectPicker';

/** Nothing chosen yet, or an HOD's choice: "all" is the admins' only. */
export const NO_PROJECTS: BrokerProjectChoice = { all: false, projectIds: [] };

/** Which projects a broker sees in the app. `projects`: the ones this user can give. */
export function BrokerProjects({
  projects,
  value,
  onChange,
  canGiveAll,
}: {
  projects: ProjectRef[];
  value: BrokerProjectChoice;
  onChange: (v: BrokerProjectChoice) => void;
  canGiveAll: boolean;
}) {
  return (
    <div className="broker-projects-field">
      {canGiveAll ? (
        <label className="check-row">
          <input type="checkbox" checked={value.all} onChange={(e) => onChange({ ...value, all: e.target.checked })} />
          All projects, also ones added later
        </label>
      ) : null}
      {value.all ? null : (
        <div className="field">
          Projects this broker can see
          <ProjectPicker assign projects={projects} value={value.projectIds} onChange={(projectIds) => onChange({ all: false, projectIds })} />
        </div>
      )}
      <p className="field-help">In the app they see brochures of, and can create leads for, only these.</p>
    </div>
  );
}
