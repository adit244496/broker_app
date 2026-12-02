import type { ReactNode } from 'react';

/** What the settings menu and a section's header say about it, e.g. "Active" or "Not set up". */
export interface SectionStatus {
  label: string;
  tone: 'success' | 'warning' | 'neutral';
}

export interface NoticeMessage {
  kind: 'success' | 'error';
  text: string;
}

export function StatusPill({ status }: { status: SectionStatus }) {
  return <span className={`pill pill-${status.tone}`}>{status.label}</span>;
}

/** One settings section: what it's for, whether it's set up, and the form itself. */
export function SettingsSection({
  title,
  description,
  status,
  meta,
  children,
}: {
  title: string;
  description: ReactNode;
  status?: SectionStatus;
  /** Small print under the description, e.g. who saved it last. */
  meta?: ReactNode;
  children: ReactNode;
}) {
  return (
    <section className="card settings-section">
      <header className="settings-head">
        <div className="settings-title">
          <h2>{title}</h2>
          {status ? <StatusPill status={status} /> : null}
        </div>
        <p>{description}</p>
        {meta ? <p className="settings-meta">{meta}</p> : null}
      </header>
      {children}
    </section>
  );
}

export function Notice({ notice }: { notice?: NoticeMessage }) {
  if (!notice) return null;
  return (
    <div className={`alert alert-${notice.kind}`} role={notice.kind === 'error' ? 'alert' : 'status'} style={{ margin: 0 }}>
      {notice.text}
    </div>
  );
}

/** Details most admins don't need every time, closed until asked for. */
export function MoreHelp({ title, children }: { title: string; children: ReactNode }) {
  return (
    <details className="more-help">
      <summary>{title}</summary>
      <div>{children}</div>
    </details>
  );
}
