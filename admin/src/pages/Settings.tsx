import { useCallback, useState, type ReactNode } from 'react';
import { Link, Navigate, NavLink, useParams } from 'react-router';
import { StatusPill, type SectionStatus } from '@/components/settings';
import { PageHeader } from '@/components/ui';
import { AccountFormCard } from './AccountFormCard';
import { EmailSettingsCard } from './EmailSettingsCard';
import { LeadFormCard } from './LeadFormCard';
import { LeadRulesCard } from './LeadRulesCard';
import { SalesforceCard } from './SalesforceCard';
import { SalesManagersCard } from './SalesManagersCard';
import { SmsSettingsCard } from './SmsSettingsCard';
import { StatusVisibilityCard } from './StatusVisibilityCard';
import { WhatsAppSettingsCard } from './WhatsAppSettingsCard';

const GROUPS = [
  { title: 'Users', items: [{ id: 'sales-managers', label: 'HODs & sales managers' }] },
  {
    title: 'Messages',
    items: [
      { id: 'email', label: 'Email' },
      { id: 'sms', label: 'SMS' },
      { id: 'whatsapp', label: 'WhatsApp' },
    ],
  },
  { title: 'Salesforce', items: [{ id: 'salesforce', label: 'Salesforce' }] },
  {
    title: 'Broker app',
    items: [
      { id: 'registration-form', label: 'Registration form' },
      { id: 'lead-form', label: 'Lead form' },
      { id: 'lead-rules', label: 'Lead rules' },
      { id: 'statuses', label: 'Statuses shown' },
    ],
  },
] as const;
type SectionId = (typeof GROUPS)[number]['items'][number]['id'];

/** One section at a time (/settings/<section>): a tab per group, and within it a menu that shows what is and isn't set up. */
export function SettingsPage() {
  const { section } = useParams();
  const [statuses, setStatuses] = useState<Partial<Record<SectionId, SectionStatus>>>({});
  // Until the email settings load, don't claim they're missing.
  const [emailReady, setEmailReady] = useState(true);

  const report = useCallback((id: SectionId, status?: SectionStatus) => setStatuses((all) => ({ ...all, [id]: status })), []);
  const onEmail = useCallback((s: SectionStatus) => report('email', s), [report]);
  const onSms = useCallback((s: SectionStatus) => report('sms', s), [report]);
  const onWhatsapp = useCallback((s: SectionStatus) => report('whatsapp', s), [report]);
  const onManagers = useCallback((s: SectionStatus) => report('sales-managers', s), [report]);
  const onAccountForm = useCallback((s?: SectionStatus) => report('registration-form', s), [report]);
  const onLeadForm = useCallback((s?: SectionStatus) => report('lead-form', s), [report]);
  const onLeadRules = useCallback((s: SectionStatus) => report('lead-rules', s), [report]);
  const onStatuses = useCallback((s: SectionStatus) => report('statuses', s), [report]);
  const onSalesforce = useCallback((s: SectionStatus) => report('salesforce', s), [report]);

  const content: Record<SectionId, ReactNode> = {
    email: <EmailSettingsCard onStatus={onEmail} onReady={setEmailReady} />,
    sms: <SmsSettingsCard onStatus={onSms} />,
    whatsapp: <WhatsAppSettingsCard onStatus={onWhatsapp} />,
    'sales-managers': <SalesManagersCard emailReady={emailReady} onStatus={onManagers} />,
    'registration-form': <AccountFormCard onStatus={onAccountForm} />,
    'lead-form': <LeadFormCard onStatus={onLeadForm} />,
    'lead-rules': <LeadRulesCard onStatus={onLeadRules} />,
    statuses: <StatusVisibilityCard onStatus={onStatuses} />,
    salesforce: <SalesforceCard onStatus={onSalesforce} />,
  };

  if (!section || !Object.hasOwn(content, section)) return <Navigate to={`/settings/${GROUPS[0].items[0].id}`} replace />;

  const group = GROUPS.find((g) => g.items.some((i) => i.id === section))!;

  return (
    <>
      <PageHeader title="Settings" subtitle="Who runs the projects, how the app sends messages, the Salesforce connection, and what brokers see" />
      <nav className="page-tabs" aria-label="Settings">
        {GROUPS.map((g) => (
          <Link key={g.title} to={`/settings/${g.items[0].id}`} className={g === group ? 'active' : undefined} aria-current={g === group ? 'true' : undefined}>
            {g.title}
            {g.items.some((i) => statuses[i.id]?.tone === 'warning') ? <span className="settings-tab-dot" role="img" aria-label="Needs attention" title="Something here needs attention" /> : null}
          </Link>
        ))}
      </nav>
      {group.items.length > 1 ? (
        <nav className="settings-nav" aria-label={`${group.title} settings`}>
          {group.items.map((item) => {
            const status = statuses[item.id];
            return (
              <NavLink key={item.id} to={`/settings/${item.id}`}>
                {item.label}
                {status ? <StatusPill status={status} /> : null}
              </NavLink>
            );
          })}
        </nav>
      ) : null}
      {/* All sections stay mounted, so unsaved edits survive a look at another one. */}
      <div className="settings-content">
        {(Object.keys(content) as SectionId[]).map((id) => (
          <div key={id} hidden={id !== section}>
            {content[id]}
          </div>
        ))}
      </div>
    </>
  );
}
