import { Ionicons } from '@expo/vector-icons';
import { Pressable, StyleSheet, Text, View } from 'react-native';
import { colors, spacing } from '@/theme';
import type { Brokerage, BrokerageStatus, BrokerageSummary } from '@/types/models';
import { formatDate, formatRupees } from '@/utils/format';
import { Card, Pill } from './ui';

const STATUS: Record<BrokerageStatus, { label: string; fg: string; bg: string }> = {
  on_hold: { label: 'Part on hold', fg: colors.accentText, bg: colors.accentSoft },
  released: { label: 'Fully withdrawable', fg: '#15803D', bg: '#DCFCE7' },
  awaiting_amount: { label: 'Being worked out', fg: colors.textMuted, bg: colors.bg },
  awaiting_rate: { label: 'Being worked out', fg: colors.textMuted, bg: colors.bg },
  cancelled: { label: 'Booking cancelled', fg: '#B91C1C', bg: '#FEE2E2' },
};

export function BrokerageStatusPill({ status }: { status: BrokerageStatus }) {
  const s = STATUS[status];
  return <Pill text={s.label} color={s.fg} bg={s.bg} />;
}

/** What the broker reads under the amounts: why some is held, or why nothing shows yet. */
function explain(b: Brokerage) {
  switch (b.status) {
    case 'awaiting_amount':
      return 'Your brokerage shows here once Ambuja Neotia records the booking amount.';
    case 'awaiting_rate':
      return 'Your brokerage shows here once Ambuja Neotia sets the brokerage for this project.';
    case 'on_hold':
      return `You can withdraw ${b.withdrawablePercent}% now. The rest is on hold until Ambuja Neotia releases it.`;
    case 'released':
      return b.holdReleasedAt ? `Hold released on ${formatDate(b.holdReleasedAt)}. You can withdraw it all.` : 'You can withdraw it all.';
    case 'cancelled':
      return 'This booking was cancelled, so no more brokerage can be withdrawn on it.';
  }
}

function Row({ label, value, strong, tint }: { label: string; value: string; strong?: boolean; tint?: string }) {
  return (
    <View style={styles.row}>
      <Text style={styles.rowLabel}>{label}</Text>
      <Text style={[styles.rowValue, strong && styles.rowStrong, tint ? { color: tint } : null]}>{value}</Text>
    </View>
  );
}

/** One booking's brokerage: amounts and a line on what's withdrawable. */
export function BrokerageDetail({ b, showCustomer, onPress }: { b: Brokerage; showCustomer?: boolean; onPress?: () => void }) {
  const worked = b.brokerage != null;
  return (
    <Card onPress={onPress}>
      <View style={styles.head}>
        <View style={{ flex: 1 }}>
          {showCustomer ? <Text style={styles.customer}>{b.customer ?? 'Booking'}</Text> : null}
          <Text style={styles.meta}>
            {showCustomer && b.projectName ? `${b.projectName} · ` : ''}Booked {formatDate(b.bookedAt)}
          </Text>
        </View>
        <BrokerageStatusPill status={b.status} />
      </View>
      <Row label="Booking amount" value={formatRupees(b.bookingAmount)} />
      {worked ? (
        <>
          <Row label={`Brokerage (${b.brokeragePercent}%)`} value={formatRupees(b.brokerage)} strong />
          <Row label="Withdrawable" value={formatRupees(b.withdrawable)} tint={b.withdrawable ? '#15803D' : undefined} />
          {b.status === 'on_hold' ? <Row label="On hold" value={formatRupees(b.onHold)} tint={colors.accentText} /> : null}
        </>
      ) : null}
      <Text style={styles.note}>{explain(b)}</Text>
    </Card>
  );
}

/** The dashboard's totals across bookings. */
export function BrokerageSummaryCard({ summary, onPress }: { summary: BrokerageSummary; onPress: () => void }) {
  return (
    <Pressable
      onPress={onPress}
      style={({ pressed }) => [styles.summary, pressed && { opacity: 0.85 }]}
      accessibilityRole="button"
      accessibilityLabel={`Brokerage: ${formatRupees(summary.withdrawable)} withdrawable, ${formatRupees(summary.onHold)} on hold`}
    >
      <View style={styles.summaryHead}>
        <Ionicons name="wallet" size={20} color={colors.white} />
        <Text style={styles.summaryTitle}>Your brokerage</Text>
        <Ionicons name="chevron-forward" size={18} color={colors.white} style={{ marginLeft: 'auto', opacity: 0.8 }} />
      </View>
      <Text style={styles.summaryLabel}>Withdrawable</Text>
      <Text style={styles.summaryValue}>{formatRupees(summary.withdrawable)}</Text>
      <View style={styles.summaryRow}>
        <View style={{ flex: 1 }}>
          <Text style={styles.summaryLabel}>On hold</Text>
          <Text style={styles.summarySmall}>{formatRupees(summary.onHold)}</Text>
        </View>
        <View style={{ flex: 1 }}>
          <Text style={styles.summaryLabel}>Total earned</Text>
          <Text style={styles.summarySmall}>{formatRupees(summary.totalBrokerage)}</Text>
        </View>
        <View>
          <Text style={styles.summaryLabel}>Bookings</Text>
          <Text style={styles.summarySmall}>{summary.bookings}</Text>
        </View>
      </View>
    </Pressable>
  );
}

const styles = StyleSheet.create({
  head: { flexDirection: 'row', alignItems: 'flex-start', gap: spacing.md, marginBottom: spacing.sm },
  customer: { fontSize: 15, fontWeight: '700', color: colors.text },
  meta: { fontSize: 12.5, color: colors.textMuted, marginTop: 2 },
  row: { flexDirection: 'row', justifyContent: 'space-between', paddingVertical: 5 },
  rowLabel: { fontSize: 13.5, color: colors.textMuted },
  rowValue: { fontSize: 14, color: colors.text, fontWeight: '600' },
  rowStrong: { fontSize: 15, fontWeight: '800' },
  note: { fontSize: 12.5, lineHeight: 18, color: colors.textMuted, marginTop: spacing.sm },
  summary: { marginTop: spacing.lg, padding: spacing.lg, borderRadius: 18, backgroundColor: colors.primary },
  summaryHead: { flexDirection: 'row', alignItems: 'center', gap: spacing.sm, marginBottom: spacing.md },
  summaryTitle: { color: colors.white, fontSize: 15, fontWeight: '700' },
  summaryLabel: { color: colors.white, opacity: 0.75, fontSize: 12 },
  summaryValue: { color: colors.white, fontSize: 28, fontWeight: '800', marginTop: 2 },
  summaryRow: { flexDirection: 'row', gap: spacing.md, marginTop: spacing.md },
  summarySmall: { color: colors.white, fontSize: 15, fontWeight: '700', marginTop: 2 },
});
