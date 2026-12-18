import { useState } from 'react';
import { projectApi } from '@/api/services';
import type { ProjectMedia } from '@/types';

/** Whether brokers also see the documents and files Salesforce holds for the project. Off by default. */
export function SalesforceDocsSwitch({
  projectId,
  media,
  onChange,
}: {
  projectId: string;
  media: ProjectMedia;
  onChange: (media: ProjectMedia) => void;
}) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string>();
  const on = media.showSalesforceDocs;

  const toggle = async () => {
    setBusy(true);
    setError(undefined);
    try {
      onChange(await projectApi.setSalesforceDocs(projectId, !on));
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="sf-docs-switch">
      <label className="check-row">
        <input type="checkbox" checked={on} disabled={busy} onChange={toggle} />
        Show the documents from Salesforce
      </label>
      <p className="field-help">
        {media.salesforceDocuments
          ? `Salesforce has ${media.salesforceDocuments} document${media.salesforceDocuments === 1 ? '' : 's'} and file${media.salesforceDocuments === 1 ? '' : 's'} for this project. `
          : 'Salesforce has no documents or files for this project. '}
        {on ? 'Brokers see them in Brochures, next to what you upload below.' : 'Brokers don’t see them: only what you upload below.'}
      </p>
      {error ? (
        <div className="alert alert-error" role="alert" style={{ margin: 0 }}>
          {error}
        </div>
      ) : null}
    </div>
  );
}
