import { Ionicons } from '@expo/vector-icons';
import { useRouter } from 'expo-router';
import type { ReactNode } from 'react';
import { Image, Pressable, RefreshControl, ScrollView, StyleSheet, Text, View } from 'react-native';
import { brokerageApi, dashboardApi } from '@/api/services';
import { useAuth } from '@/auth/AuthContext';
import { BrokerageSummaryCard } from '@/components/Brokerage';
import { Card, ErrorState, Loading, OpportunityBadge, StageBadge } from '@/components/ui';
import { useAsync } from '@/hooks/useAsync';
import { useRefreshWhenShown } from '@/hooks/useRefreshWhenShown';
import { colors, radius, shadow, spacing, TAB_BAR_HEIGHT } from '@/theme';
import { CLOSED_STATUSES, isConverted } from '@/types/models';
import { REJECTED, shownStatus, statusColor } from '@/utils/brokerStage';
import { formatDate, initials } from '@/utils/format';
import { useLeadsLink } from './LeadsLink';

type IconName = keyof typeof Ionicons.glyphMap;

function greeting() {
  const h = new Date().getHours();
  return h < 12 ? 'Good morning' : h < 17 ? 'Good afternoon' : 'Good evening';
}

/** "42%" of a whole; "–" when there's nothing to divide. */
const pct = (part: number, whole: number) => (whole ? `${Math.round((part / whole) * 100)}%` : '–');

export function DashboardTab() {
  const router = useRouter();
  const summary = useAsync(() => dashboardApi.getSummary());
  // Shown once there is a booking. Its failure doesn't stop the dashboard.
  const brokerage = useAsync(() => brokerageApi.list());
  const { user } = useAuth();
  const { openLeads } = useLeadsLink();

  useRefreshWhenShown(() => {
    summary.silentReload();
    brokerage.silentReload();
  }, 'dashboard');

  if (summary.loading && !summary.data) return <Loading />;
  if (summary.error && !summary.data) return <ErrorState message={summary.error} onRetry={summary.reload} />;
  const d = summary.data!;
  // The server leaves out the statuses an admin has hidden from brokers.
  const pipeline = d.pipeline.map((p) => ({ stage: p.status as string, count: p.count }));
  if (d.rejectedLeads) pipeline.push({ stage: REJECTED, count: d.rejectedLeads });
  // Rejected leads count as leads too.
  const total = d.totalEnquiries + d.rejectedLeads;

  // Qualified (Salesforce's converted status) and closed leads aren't open.
  const closedOnly = d.pipeline.filter((p) => CLOSED_STATUSES.includes(p.status)).reduce((n, p) => n + p.count, 0);
  const open = d.totalEnquiries - closedOnly - d.bookings;
  const firstName = user?.name?.split(/\s+/)[0];

  // Each tile opens the Leads tab on the list behind it.
  const tiles: { label: string; value: number; icon: IconName; fg: string; bg: string; open: () => void }[] = [
    { label: 'Open leads', value: open, icon: 'time', fg: '#2F6C9C', bg: '#E6F0F8', open: () => openLeads('leads') },
    { label: 'Visits confirmed', value: d.visitsConfirmed, icon: 'calendar', fg: colors.accentText, bg: colors.accentSoft, open: () => openLeads('leads', 'Visit confirmed') },
    { label: 'Visits done', value: d.visitsDone, icon: 'location', fg: '#0E7490', bg: '#CFFAFE', open: () => openLeads('opportunities') },
    { label: 'Qualified', value: d.bookings, icon: 'checkmark-done', fg: '#15803D', bg: '#DCFCE7', open: () => openLeads('opportunities') },
    { label: 'Booked', value: d.booked, icon: 'trophy', fg: '#A35500', bg: '#FEF0DD', open: () => openLeads('opportunities', 'Booked') },
    { label: 'Closed', value: closedOnly, icon: 'close-circle', fg: '#B91C1C', bg: '#FEE2E2', open: () => openLeads('leads') },
    { label: 'Rejected', value: d.rejectedLeads, icon: 'ban', fg: '#B91C1C', bg: '#FEE2E2', open: () => openLeads('leads', REJECTED) },
  ];

  // How far leads get: every lead, visited, qualified, booked.
  const funnel = [
    { label: 'Leads', value: total, color: colors.primary, open: () => openLeads('leads') },
    { label: 'Site visits done', value: d.visitsDone, color: '#0E7490', open: () => openLeads('opportunities') },
    { label: 'Qualified', value: d.bookings, color: '#15803D', open: () => openLeads('opportunities') },
    { label: 'Booked', value: d.booked, color: colors.accent, open: () => openLeads('opportunities', 'Booked') },
  ];

  return (
    <ScrollView
      contentContainerStyle={{ padding: spacing.lg, paddingBottom: TAB_BAR_HEIGHT + 48 }}
      refreshControl={
        <RefreshControl
          refreshing={summary.refreshing}
          onRefresh={() => {
            summary.refresh();
            brokerage.silentReload();
          }}
        />
      }
    >
      {/* Hero: who you are, the three numbers that matter, and the main action. */}
      <View style={styles.hero}>
        <View style={[styles.blob, { width: 220, height: 220, top: -90, right: -70, backgroundColor: 'rgba(247,148,29,0.18)' }]} />
        <View style={[styles.blob, { width: 140, height: 140, bottom: -60, left: -40, backgroundColor: 'rgba(255,255,255,0.06)' }]} />

        <View style={styles.heroTop}>
          <View style={styles.brand} accessible accessibilityLabel="Ambuja Neotia Partner 360">
            <Image source={require('../../../assets/partner360-mark.png')} style={styles.mark} resizeMode="contain" />
            <View style={styles.brandDivider} />
            <View style={styles.brandNames}>
              <Image source={require('../../../assets/logo.png')} style={styles.logo} resizeMode="contain" />
              <Text style={styles.brandText} numberOfLines={1} maxFontSizeMultiplier={1.2}>
                PARTNER <Text style={{ color: colors.accent }}>360</Text>
              </Text>
            </View>
          </View>
          <View style={styles.avatar}>
            <Text style={styles.avatarText}>{initials(user?.name ?? '?')}</Text>
          </View>
        </View>

        <Text style={styles.hello}>
          {greeting()}
          {firstName ? `, ${firstName}` : ''}
        </Text>
        <Text style={styles.heroSub}>Here’s how your leads are doing</Text>

        <View style={styles.heroStats}>
          <HeroStat value={String(total)} label="Total leads" onPress={() => openLeads('leads')} />
          <View style={styles.heroDivider} />
          <HeroStat value={String(d.booked)} label="Booked" onPress={() => openLeads('opportunities', 'Booked')} />
          <View style={styles.heroDivider} />
          <HeroStat value={pct(d.booked, total)} label="Conversion" onPress={() => openLeads('opportunities')} />
        </View>

        <Pressable
          onPress={() => router.push('/enquiries/new')}
          disabled={!!d.reraPending}
          style={({ pressed }) => [styles.cta, (pressed || d.reraPending) && { opacity: 0.75 }]}
          accessibilityRole="button"
        >
          <Ionicons name="add-circle" size={20} color={colors.white} />
          <Text style={styles.ctaText}>Create new lead</Text>
        </Pressable>
      </View>

      {d.reraPending ? (
        <View style={styles.rera}>
          <Ionicons name="hourglass-outline" size={20} color={colors.accentText} />
          <Text style={styles.reraText}>
            RERA approval pending (application {d.reraPending}). You can submit leads once it’s approved: share your RERA number with Ambuja Neotia when you receive it.
          </Text>
        </View>
      ) : null}

      {brokerage.data?.summary.bookings ? (
        <BrokerageSummaryCard summary={brokerage.data.summary} balance={brokerage.data.balance} onPress={() => router.push('/brokerage')} />
      ) : null}

      <Heading title="At a glance" />
      <View style={styles.grid}>
        {tiles.map((t, i) => (
          <Pressable
            key={t.label}
            onPress={t.open}
            style={({ pressed }) => [styles.tile, i === tiles.length - 1 && tiles.length % 2 === 1 && styles.tileWide, pressed && styles.pressed]}
            accessibilityRole="button"
            accessibilityLabel={`${t.label}: ${t.value}`}
          >
            <View style={styles.tileTop}>
              <View style={[styles.tileIcon, { backgroundColor: t.bg }]}>
                <Ionicons name={t.icon} size={17} color={t.fg} />
              </View>
              <Ionicons name="chevron-forward" size={15} color={colors.border} />
            </View>
            <Text style={styles.tileValue}>{t.value}</Text>
            <Text style={styles.tileLabel}>{t.label}</Text>
            <View style={[styles.tileBar, { backgroundColor: t.fg }]} />
          </Pressable>
        ))}
      </View>

      <Heading title="Lead journey" note="From lead to booking" />
      <Card>
        {funnel.map((f, i) => {
          const width = total ? Math.max(4, (f.value / total) * 100) : 4;
          return (
            <Pressable
              key={f.label}
              onPress={f.open}
              style={({ pressed }) => [styles.funnelRow, i > 0 && { marginTop: spacing.md }, pressed && { opacity: 0.6 }]}
              accessibilityRole="button"
              accessibilityLabel={`${f.label}: ${f.value}`}
            >
              <View style={styles.funnelHead}>
                <Text style={styles.funnelLabel}>{f.label}</Text>
                <Text style={styles.funnelValue}>
                  {f.value}
                  {i > 0 ? <Text style={styles.funnelPct}>{`  ${pct(f.value, total)}`}</Text> : null}
                </Text>
              </View>
              <View style={styles.track}>
                <View style={[styles.fill, { width: `${width}%`, backgroundColor: f.color }]} />
              </View>
            </Pressable>
          );
        })}
      </Card>

      <Heading title="Lead pipeline" note="Tap a status to see its leads" />
      <Pipeline rows={pipeline} onPress={(stage) => openLeads('leads', stage)} empty="Your leads show here by status once you create them." />

      <Heading title="Opportunity pipeline" />
      <Pipeline
        rows={d.opportunityPipeline}
        onPress={(stage) => openLeads('opportunities', stage)}
        onEmptyPress={() => openLeads('opportunities')}
        empty={d.opportunities ? 'Your converted leads have no Opportunity stage yet.' : 'Leads appear here once Ambuja Neotia converts them into opportunities.'}
      />

      <Heading
        title="Recent leads"
        right={
          d.recentEnquiries.length ? (
            <Pressable onPress={() => openLeads('leads')} hitSlop={8} accessibilityRole="button">
              <Text style={styles.seeAll}>See all</Text>
            </Pressable>
          ) : undefined
        }
      />
      <View style={{ gap: spacing.sm }}>
        {d.recentEnquiries.length ? (
          d.recentEnquiries.map((e) => {
            const st = shownStatus(e);
            return (
              <Pressable
                key={e.id}
                onPress={() => router.push({ pathname: '/enquiries/[id]', params: { id: e.id } })}
                style={({ pressed }) => [styles.recent, pressed && styles.pressed]}
                accessibilityRole="button"
              >
                <View style={[styles.recentAvatar, { backgroundColor: st ? statusColor(st).bg : colors.primarySoft }]}>
                  <Text style={[styles.recentInitials, { color: st ? statusColor(st).fg : colors.primary }]}>
                    {initials(`${e.firstName} ${e.lastName}`)}
                  </Text>
                </View>
                <View style={{ flex: 1 }}>
                  <Text style={styles.recentName} numberOfLines={1}>
                    {e.firstName} {e.lastName}
                  </Text>
                  <Text style={styles.recentMeta} numberOfLines={1}>
                    {e.projectName} · {formatDate(e.createdDate)}
                  </Text>
                  {isConverted(e) ? (
                    <View style={{ marginTop: 6, flexDirection: 'row' }}>
                      <OpportunityBadge />
                    </View>
                  ) : null}
                </View>
                {st ? <StageBadge stage={st} /> : <Ionicons name="chevron-forward" size={16} color={colors.textMuted} />}
              </Pressable>
            );
          })
        ) : (
          <Card onPress={() => router.push('/enquiries/new')}>
            <Text style={styles.empty}>No leads yet. Tap here to create your first one.</Text>
          </Card>
        )}
      </View>
    </ScrollView>
  );
}

function HeroStat({ value, label, onPress }: { value: string; label: string; onPress: () => void }) {
  return (
    <Pressable onPress={onPress} style={({ pressed }) => [styles.heroStat, pressed && { opacity: 0.7 }]} accessibilityRole="button" accessibilityLabel={`${label}: ${value}`}>
      <Text style={styles.heroValue}>{value}</Text>
      <Text style={styles.heroLabel}>{label}</Text>
    </Pressable>
  );
}

function Heading({ title, note, right }: { title: string; note?: string; right?: ReactNode }) {
  return (
    <View style={styles.heading}>
      <View style={styles.headingAccent} />
      <View style={{ flex: 1 }}>
        <Text style={styles.headingTitle}>{title}</Text>
        {note ? <Text style={styles.headingNote}>{note}</Text> : null}
      </View>
      {right}
    </View>
  );
}

/** One bar per status or stage; tapping a row opens that list in the Leads tab. */
function Pipeline({
  rows,
  onPress,
  empty,
  onEmptyPress,
}: {
  rows: { stage: string; count: number }[];
  onPress: (stage: string) => void;
  empty: string;
  onEmptyPress?: () => void;
}) {
  if (!rows.length) {
    return (
      <Card onPress={onEmptyPress}>
        <Text style={styles.empty}>{empty}</Text>
      </Card>
    );
  }
  const max = Math.max(1, ...rows.map((p) => p.count));
  return (
    <Card>
      {rows.map((p, i) => {
        const c = statusColor(p.stage);
        return (
          <Pressable
            key={p.stage}
            style={({ pressed }) => [styles.pipeRow, i > 0 && styles.pipeBorder, pressed && { opacity: 0.6 }]}
            onPress={() => onPress(p.stage)}
            disabled={!p.count}
            accessibilityRole="button"
            accessibilityLabel={`${p.stage}: ${p.count}`}
          >
            <View style={[styles.pipeDot, { backgroundColor: c.fg }]} />
            <Text style={styles.pipeLabel} numberOfLines={1}>
              {p.stage}
            </Text>
            <View style={styles.pipeTrack}>
              <View style={[styles.pipeFill, { width: `${Math.max(6, (p.count / max) * 100)}%`, backgroundColor: c.fg }]} />
            </View>
            <View style={[styles.pipeCount, { backgroundColor: c.bg }]}>
              <Text style={[styles.pipeCountText, { color: c.fg }]}>{p.count}</Text>
            </View>
          </Pressable>
        );
      })}
    </Card>
  );
}

const styles = StyleSheet.create({
  pressed: { opacity: 0.85, transform: [{ scale: 0.98 }] },

  hero: { backgroundColor: colors.primary, borderRadius: radius.xl, padding: spacing.xl, overflow: 'hidden', ...shadow, shadowOpacity: 0.18 },
  blob: { position: 'absolute', borderRadius: 999 },
  heroTop: { flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between', marginBottom: spacing.lg },
  brand: { flex: 1, flexDirection: 'row', alignItems: 'center', gap: 10, marginRight: spacing.md },
  mark: { width: 55, height: 33 },
  brandDivider: { width: 1, height: 30, backgroundColor: 'rgba(255,255,255,0.25)' },
  brandNames: { flexShrink: 1, gap: 4 },
  logo: { width: 121, maxWidth: '100%', height: 16 },
  brandText: { color: colors.white, fontSize: 11, fontWeight: '800', letterSpacing: 1.2 },
  avatar: { width: 40, height: 40, borderRadius: 20, backgroundColor: colors.accent, alignItems: 'center', justifyContent: 'center', borderWidth: 2, borderColor: 'rgba(255,255,255,0.35)' },
  avatarText: { color: colors.white, fontWeight: '800', fontSize: 14 },
  hello: { color: colors.white, fontSize: 24, fontWeight: '800' },
  heroSub: { color: 'rgba(255,255,255,0.75)', fontSize: 13.5, marginTop: 2 },
  heroStats: {
    flexDirection: 'row',
    alignItems: 'center',
    marginTop: spacing.lg,
    paddingVertical: spacing.md,
    borderRadius: radius.md,
    backgroundColor: 'rgba(255,255,255,0.09)',
    borderWidth: 1,
    borderColor: 'rgba(255,255,255,0.12)',
  },
  heroStat: { flex: 1, alignItems: 'center' },
  heroValue: { color: colors.white, fontSize: 22, fontWeight: '800' },
  heroLabel: { color: 'rgba(255,255,255,0.7)', fontSize: 11.5, marginTop: 2, letterSpacing: 0.3 },
  heroDivider: { width: 1, height: 30, backgroundColor: 'rgba(255,255,255,0.18)' },
  cta: { marginTop: spacing.lg, height: 48, borderRadius: radius.md, backgroundColor: colors.accent, flexDirection: 'row', alignItems: 'center', justifyContent: 'center', gap: spacing.sm },
  ctaText: { color: colors.white, fontSize: 15, fontWeight: '800' },

  rera: { flexDirection: 'row', gap: spacing.sm, padding: spacing.md, marginTop: spacing.lg, borderRadius: 12, backgroundColor: colors.accentSoft },
  reraText: { flex: 1, fontSize: 13.5, lineHeight: 19, color: colors.accentText },

  heading: { flexDirection: 'row', alignItems: 'center', gap: spacing.sm, marginTop: spacing.xl, marginBottom: spacing.md },
  headingAccent: { width: 4, height: 22, borderRadius: 2, backgroundColor: colors.accent },
  headingTitle: { fontSize: 17, fontWeight: '800', color: colors.text },
  headingNote: { fontSize: 12, color: colors.textMuted, marginTop: 1 },
  seeAll: { fontSize: 13.5, fontWeight: '700', color: colors.primary },

  grid: { flexDirection: 'row', flexWrap: 'wrap', gap: spacing.md },
  tile: { width: '47.8%', backgroundColor: colors.card, borderRadius: radius.lg, padding: spacing.md, paddingBottom: spacing.md + 4, overflow: 'hidden', ...shadow },
  // An odd last tile fills its row.
  tileWide: { width: '100%' },
  tileTop: { flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between' },
  tileIcon: { width: 34, height: 34, borderRadius: 10, alignItems: 'center', justifyContent: 'center' },
  tileValue: { fontSize: 26, fontWeight: '800', color: colors.text, marginTop: spacing.sm },
  tileLabel: { fontSize: 12.5, color: colors.textMuted, fontWeight: '600' },
  tileBar: { position: 'absolute', left: 0, right: 0, bottom: 0, height: 3, opacity: 0.85 },

  funnelRow: {},
  funnelHead: { flexDirection: 'row', justifyContent: 'space-between', alignItems: 'baseline', marginBottom: 6 },
  funnelLabel: { fontSize: 13.5, fontWeight: '600', color: colors.text },
  funnelValue: { fontSize: 15, fontWeight: '800', color: colors.text },
  funnelPct: { fontSize: 12, fontWeight: '600', color: colors.textMuted },
  track: { height: 10, borderRadius: 5, backgroundColor: colors.bg, overflow: 'hidden' },
  fill: { height: 10, borderRadius: 5 },

  pipeRow: { flexDirection: 'row', alignItems: 'center', gap: spacing.sm, paddingVertical: 10 },
  pipeBorder: { borderTopWidth: StyleSheet.hairlineWidth, borderTopColor: colors.border },
  pipeDot: { width: 8, height: 8, borderRadius: 4 },
  pipeLabel: { width: 112, fontSize: 13, color: colors.text, fontWeight: '600' },
  pipeTrack: { flex: 1, height: 6, borderRadius: 3, backgroundColor: colors.bg, overflow: 'hidden' },
  pipeFill: { height: 6, borderRadius: 3 },
  pipeCount: { minWidth: 32, paddingHorizontal: 8, paddingVertical: 3, borderRadius: 999, alignItems: 'center' },
  pipeCountText: { fontSize: 12.5, fontWeight: '800' },
  empty: { fontSize: 13.5, color: colors.textMuted, lineHeight: 19 },

  recent: { flexDirection: 'row', alignItems: 'center', gap: spacing.md, backgroundColor: colors.card, borderRadius: radius.lg, padding: spacing.md, ...shadow },
  recentAvatar: { width: 42, height: 42, borderRadius: 21, alignItems: 'center', justifyContent: 'center' },
  recentInitials: { fontSize: 14, fontWeight: '800' },
  recentName: { fontSize: 15, fontWeight: '700', color: colors.text },
  recentMeta: { fontSize: 12.5, color: colors.textMuted, marginTop: 2 },
});
