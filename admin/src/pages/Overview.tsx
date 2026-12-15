import { Link, useNavigate, useSearchParams } from 'react-router';
import { overviewApi, projectApi } from '@/api/services';
import { ProjectPicker } from '@/components/ProjectPicker';
import { projectsLabel } from './Enquiries';
import { useAuth } from '@/auth';
import { BarList, ColumnChart } from '@/components/charts';
import { Card, EmptyState, ErrorState, Loading, PageHeader, PeriodSelect, StatTile } from '@/components/ui';
import { useAsync } from '@/hooks/useAsync';
import { formatMonth, formatNumber } from '@/utils/format';
import { conversion } from '@/utils/metrics';
import { parsePeriod, periodFrom, periodLabel } from '@/utils/period';

export function OverviewPage() {
  const navigate = useNavigate();
  const { user } = useAuth();
  const manager = (user?.role ?? 'admin') !== 'admin';
  const salesManager = user?.role === 'sales_manager';
  const [params, setParams] = useSearchParams();
  const period = parsePeriod(params.get('period'));
  const chosen = (params.get('projects') ?? '').split(',').filter(Boolean);
  const overview = useAsync(() => overviewApi.get(periodFrom(period), chosen), `${period}|${chosen.join(',')}`);
  // An HOD's or sales manager's list holds only their projects.
  const projects = useAsync(() => projectApi.list());
  const setFilter = (name: string, value: string) => {
    const next = new URLSearchParams(params);
    if (value) next.set(name, value);
    else next.delete(name);
    setParams(next, { replace: true });
  };
  const d = overview.data;
  // The Leads page, limited to the same period as these figures.
  const from = periodFrom(period);
  const only = chosen.length ? `projects=${chosen.join(',')}` : '';
  const leadsLink = (filter?: string) => `/enquiries?${[filter, from ? `from=${from}` : '', only].filter(Boolean).join('&')}`;

  return (
    <>
      <PageHeader
        eyebrow={new Date().toLocaleDateString('en-IN', { weekday: 'long', day: 'numeric', month: 'long' })}
        title={`${greeting()}${user?.name ? `, ${user.name.split(' ')[0]}` : ''}`}
        subtitle={`${chosen.length ? `How ${projectsLabel(chosen, projects.data ?? [])} ${chosen.length === 1 ? 'is' : 'are'} doing` : manager ? 'How your projects are doing' : 'How channel partners are doing'} · ${periodLabel(period)}`}
        actions={
          <div className="header-filters">
            <ProjectPicker projects={projects.data ?? []} value={chosen} onChange={(ids) => setFilter('projects', ids.join(','))} />
            <PeriodSelect value={period} onChange={(p) => setFilter('period', p)} />
          </div>
        }
      />

      {overview.error && !d ? <ErrorState message={overview.error} onRetry={overview.reload} /> : null}
      {!d ? (
        overview.error ? null : <Loading />
      ) : (
        <div style={{ opacity: overview.loading ? 0.6 : 1, transition: 'opacity 0.2s' }}>
          {manager && !d.byProject.length ? (
            <div className="alert alert-warning" role="status">
              No projects are assigned to you yet, so there is nothing to show. Ask an admin to add you to your projects.
            </div>
          ) : null}
          {!d.enquiriesConnected ? (
            <div className="alert alert-warning" role="status">
              Leads aren't connected to Salesforce yet, so lead, site visit and qualified figures show 0. Broker
              counts and approvals are live.
            </div>
          ) : null}
          <div className="stats">
            <StatTile
              icon="brokers"
              label="Active brokers"
              value={formatNumber(d.activeBrokers)}
              hint={salesManager ? 'With leads in your projects' : d.pendingApprovals ? `${d.pendingApprovals} awaiting approval` : 'No pending approvals'}
              to={`/brokers?${['status=Active', `period=${period}`, only].filter(Boolean).join('&')}`}
            />
            <StatTile icon="leads" label="Leads" value={formatNumber(d.enquiries)} hint={periodLabel(period)} to={leadsLink()} />
            <StatTile
              icon="calendar"
              label="Visits confirmed"
              value={formatNumber(d.visitsConfirmed)}
              hint="Visit date still ahead"
              to={leadsLink('stage=visit_confirmed')}
            />
            <StatTile
              icon="pin"
              label="Visits done"
              value={formatNumber(d.visitsDone)}
              hint={`${conversion(d.visitsDone, d.enquiries)} of leads`}
              to={leadsLink('stage=visit_done')}
            />
            <StatTile
              icon="star"
              label="Qualified"
              value={formatNumber(d.bookings)}
              hint={`${conversion(d.bookings, d.enquiries)} conversion`}
              to={leadsLink('status=Qualified')}
            />
            <StatTile
              icon="home"
              label="Booked"
              value={formatNumber(d.booked)}
              hint={`${conversion(d.booked, d.enquiries)} of leads`}
              to={leadsLink('stage=booked')}
              accent
            />
          </div>

          <div className="grid grid-3-1" style={{ marginBottom: 16 }}>
            <Card title="Leads by month" note="Hover a bar for qualified and booked leads">
              {d.monthly.length ? (
                <ColumnChart
                  ariaLabel="Leads by month"
                  unit="leads"
                  data={d.monthly.map((m) => ({
                    key: m.month,
                    label: formatMonth(m.month),
                    value: m.enquiries,
                    details: [`${m.bookings} qualified (${conversion(m.bookings, m.enquiries)})`, `${m.booked} booked`],
                  }))}
                />
              ) : (
                <EmptyState title="No leads in this period" />
              )}
            </Card>
            <Card title="Pipeline" note="Current status of leads">
              <BarList unit="leads" data={d.pipeline.map((p) => ({ key: p.status, label: p.status, value: p.count }))} />
            </Card>
          </div>

          <div className="grid grid-2">
            <Card title="Top brokers" note={<Link to={`/brokers?${[`period=${period}`, only].filter(Boolean).join('&')}`}>View all</Link>}>
              {d.topBrokers.length ? (
                <div className="table-wrap">
                  <table>
                    <thead>
                      <tr>
                        <th>Broker</th>
                        <th className="num">Leads</th>
                        <th className="num">Site visits</th>
                        <th className="num">Qualified</th>
                        <th className="num">Conversion</th>
                      </tr>
                    </thead>
                    <tbody>
                      {d.topBrokers.map((b) => (
                        <tr key={b.id} className="clickable" onClick={() => navigate(`/brokers/${b.id}`)}>
                          <td>
                            <Link to={`/brokers/${b.id}`} onClick={(e) => e.stopPropagation()}>
                              {b.accountName}
                            </Link>
                          </td>
                          <td className="num">{b.stats.enquiries}</td>
                          <td className="num">{b.stats.siteVisits}</td>
                          <td className="num">{b.stats.bookings}</td>
                          <td className="num">{conversion(b.stats.bookings, b.stats.enquiries)}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              ) : (
                <EmptyState title="No broker activity in this period" />
              )}
            </Card>

            <Card title="By project">
              <div className="table-wrap">
                <table>
                  <thead>
                    <tr>
                      <th>Project</th>
                      <th className="num">Leads</th>
                      <th className="num">Site visits</th>
                      <th className="num">Qualified</th>
                      <th className="num">Conversion</th>
                    </tr>
                  </thead>
                  <tbody>
                    {d.byProject.map((p) => (
                      <tr key={p.projectId}>
                        <td>
                          <Link to={`/enquiries?project=${p.projectId}${periodFrom(period) ? `&from=${periodFrom(period)}` : ''}`}>{p.projectName}</Link>
                        </td>
                        <td className="num">{p.enquiries}</td>
                        <td className="num">{p.siteVisits}</td>
                        <td className="num">{p.bookings}</td>
                        <td className="num">{conversion(p.bookings, p.enquiries)}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </Card>
          </div>
        </div>
      )}
    </>
  );
}

function greeting() {
  const h = new Date().getHours();
  return h < 12 ? 'Good morning' : h < 17 ? 'Good afternoon' : 'Good evening';
}
