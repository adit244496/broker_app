import { Ionicons } from '@expo/vector-icons';
import { Pressable, StyleSheet, Text, View } from 'react-native';
import { colors, shadow, spacing } from '@/theme';
import type { Brokerage, BrokerageStatus, BrokerageSummary, Withdrawal, WithdrawalBalance, WithdrawalStatus } from '@/types/models';
import { formatDate, formatRupees } from '@/utils/format';
import { Button, Card, Pill } from './ui';

const STATUS: Record<BrokerageStatus, { label: string; fg: string; bg: string }> = {
  on_hold: { label: 'First part ready', fg: colors.accentText, bg: colors.accentSoft },
  released: { label: 'Fully withdrawable', fg: '#15803D', bg: '#DCFCE7' },
  awaiting_amount: { label: 'Being worked out', fg: colors.textMuted, bg: colors.bg },
  awaiting_rate: { label: 'Being worked out', fg: colors.textMuted, bg: colors.bg },
  cancelled: { label: 'Booking cancelled', fg: '#B91C1C', bg: '#FEE2E2' },
};

export function BrokerageStatusPill({ status }: { status: BrokerageStatus }) {
  const s = STATUS[status];
  return <Pill text={s.label} color={s.fg} bg={s.bg} />;
}

/** What the broker reads under the amounts: when the rest opens, or why nothing shows yet. */
function explain(b: Brokerage) {
  switch (b.status) {
    case 'awaiting_amount':
      return 'Your brokerage shows here once Ambuja Neotia records the booking amount.';
    case 'awaiting_rate':
      return 'Your brokerage shows here once Ambuja Neotia sets the brokerage for this project.';
    case 'on_hold':
      return `You can withdraw ${b.withdrawablePercent}% first. Once that has been paid to you, you can request the remaining ${formatRupees(b.onHold)}.`;
    case 'released':
      return b.balance && !b.balance.available
        ? b.balance.requested
          ? 'You have requested all of it.'
          : 'All of it has been paid to you.'
        : 'You can withdraw all that’s left.';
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

const REQUEST: Record<WithdrawalStatus, { label: string; fg: string; bg: string }> = {
  requested: { label: 'Requested', fg: colors.accentText, bg: colors.accentSoft },
  acknowledged: { label: 'Approved', fg: '#2F6C9C', bg: '#E6F0F8' },
  paid: { label: 'Paid', fg: '#15803D', bg: '#DCFCE7' },
  cancelled: { label: 'Cancelled', fg: colors.textMuted, bg: colors.bg },
  rejected: { label: 'Rejected', fg: '#B91C1C', bg: '#FEE2E2' },
};

/** A booking's withdrawal requests, newest first. A request can be cancelled until it's approved. */
function Requests({ items, onCancel }: { items: Withdrawal[]; onCancel?: (w: Withdrawal) => void }) {
  return (
    <View style={styles.requests}>
      <Text style={styles.requestsTitle}>Withdrawal requests</Text>
      {items.map((w) => {
        const st = REQUEST[w.status];
        const when =
          w.status === 'paid'
            ? `Paid ${formatDate(w.paidAt ?? undefined)}${w.reference ? ` · Ref ${w.reference}` : ''}`
            : w.status === 'acknowledged'
              ? `Approved ${formatDate(w.acknowledgedAt ?? undefined)}, payment on its way`
              : w.status === 'cancelled'
                ? `Cancelled ${formatDate(w.cancelledAt ?? undefined)}`
                : w.status === 'rejected'
                  ? `Rejected ${formatDate(w.rejectedAt ?? undefined)}`
                  : `Requested ${formatDate(w.createdAt)}`;
        return (
          <View key={w.id} style={styles.request}>
            <View style={{ flex: 1 }}>
              <Text style={styles.requestAmount}>{formatRupees(w.amount)}</Text>
              <Text style={styles.meta}>
                {when}
                {(w.bills?.length ?? 0) > 1 ? ` · ${w.bills!.length} bills attached` : w.billName ? ' · bill attached' : ''}
              </Text>
              {w.status === 'rejected' && w.rejectReason ? <Text style={styles.reason}>Reason: {w.rejectReason}</Text> : null}
            </View>
            <View style={{ alignItems: 'flex-end', gap: 4 }}>
              <Pill text={st.label} color={st.fg} bg={st.bg} />
              {w.status === 'requested' && onCancel ? (
                <Pressable onPress={() => onCancel(w)} hitSlop={8} accessibilityRole="button" accessibilityLabel={`Cancel the request for ${formatRupees(w.amount)}`}>
                  <Text style={styles.cancel}>Cancel request</Text>
                </Pressable>
              ) : null}
            </View>
          </View>
        );
      })}
    </View>
  );
}

/**
 * One booking's brokerage: amounts, what's left to withdraw on it, and its requests. Each booking is withdrawn on its
 * own. `onWithdraw`: shows the Withdraw button while something is left.
 */
export function BrokerageDetail({
  b,
  showCustomer,
  onPress,
  onWithdraw,
  onCancel,
}: {
  b: Brokerage;
  showCustomer?: boolean;
  onPress?: () => void;
  onWithdraw?: () => void;
  onCancel?: (w: Withdrawal) => void;
}) {
  const worked = b.brokerage != null;
  const bal: WithdrawalBalance | undefined = b.balance;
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
          {b.status === 'on_hold' ? <Row label="Remaining part, after that" value={formatRupees(b.onHold)} tint={colors.accentText} /> : null}
          {bal && (bal.paid || bal.requested) ? (
            <>
              {bal.paid ? <Row label="Paid to you" value={formatRupees(bal.paid)} /> : null}
              {bal.requested ? <Row label="Requested, not paid yet" value={formatRupees(bal.requested)} /> : null}
            </>
          ) : null}
          {bal ? <Row label="Left to withdraw" value={formatRupees(bal.available)} strong tint={bal.available ? '#15803D' : undefined} /> : null}
        </>
      ) : null}
      <Text style={styles.note}>{explain(b)}</Text>
      {onWithdraw && bal && bal.available > 0 ? (
        <Button title={`Withdraw (up to ${formatRupees(bal.available)})`} icon="cash-outline" onPress={onWithdraw} style={{ marginTop: spacing.md }} />
      ) : null}
      {b.withdrawals?.length ? <Requests items={b.withdrawals} onCancel={onCancel} /> : null}
    </Card>
  );
}

/** The dashboard's totals across bookings. */
export function BrokerageSummaryCard({ summary, balance, onPress }: { summary: BrokerageSummary; balance?: WithdrawalBalance; onPress: () => void }) {
  return (
    <Pressable
      onPress={onPress}
      style={({ pressed }) => [styles.summary, pressed && { opacity: 0.85 }]}
      accessibilityRole="button"
      accessibilityLabel={`Brokerage: ${formatRupees(balance?.available ?? summary.withdrawable)} available to withdraw, ${formatRupees(summary.onHold)} once the first part is paid`}
    >
      <View style={styles.summaryHead}>
        <View style={styles.walletIcon}>
          <Ionicons name="wallet" size={18} color="#15803D" />
        </View>
        <Text style={styles.summaryTitle}>Your brokerage</Text>
        <Text style={styles.summaryLink}>View</Text>
        <Ionicons name="chevron-forward" size={16} color={colors.primary} />
      </View>
      <Text style={styles.summaryLabel}>Available to withdraw</Text>
      <Text style={styles.summaryValue}>{formatRupees(balance?.available ?? summary.withdrawable)}</Text>
      <View style={styles.summaryRow}>
        <View style={{ flex: 1 }}>
          <Text style={styles.summaryLabel}>Total earned</Text>
          <Text style={styles.summarySmall}>{formatRupees(summary.totalBrokerage)}</Text>
        </View>
        <View style={{ flex: 1 }}>
          <Text style={styles.summaryLabel}>Paid to you</Text>
          <Text style={styles.summarySmall}>{formatRupees(balance?.paid ?? 0)}</Text>
        </View>
      </View>
      <View style={styles.summaryRow}>
        <View style={{ flex: 1 }}>
          <Text style={styles.summaryLabel}>Requested, not paid</Text>
          <Text style={styles.summarySmall}>{formatRupees(balance?.requested ?? 0)}</Text>
        </View>
        <View style={{ flex: 1 }}>
          <Text style={styles.summaryLabel}>After first payment</Text>
          <Text style={styles.summarySmall}>{formatRupees(summary.onHold)}</Text>
        </View>
      </View>
      <Text style={[styles.summaryLabel, { marginTop: spacing.md }]}>
        {summary.bookings} booking{summary.bookings === 1 ? '' : 's'} · withdraw on each booking separately
      </Text>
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
  summary: {
    marginTop: spacing.lg,
    padding: spacing.lg,
    borderRadius: 20,
    backgroundColor: colors.card,
    borderWidth: 1,
    borderColor: '#BBF7D0',
    borderLeftWidth: 5,
    borderLeftColor: '#16A34A',
    ...shadow,
  },
  summaryHead: { flexDirection: 'row', alignItems: 'center', gap: spacing.sm, marginBottom: spacing.md },
  walletIcon: { width: 32, height: 32, borderRadius: 10, backgroundColor: '#DCFCE7', alignItems: 'center', justifyContent: 'center' },
  summaryTitle: { flex: 1, color: colors.text, fontSize: 15, fontWeight: '800' },
  summaryLink: { color: colors.primary, fontSize: 13, fontWeight: '700' },
  summaryLabel: { color: colors.textMuted, fontSize: 12 },
  summaryValue: { color: '#15803D', fontSize: 30, fontWeight: '800', marginTop: 2 },
  summaryRow: { flexDirection: 'row', gap: spacing.md, marginTop: spacing.md },
  summarySmall: { color: colors.text, fontSize: 15, fontWeight: '700', marginTop: 2 },
  requests: { marginTop: spacing.md, paddingTop: spacing.md, borderTopWidth: 1, borderTopColor: colors.border, gap: spacing.sm },
  requestsTitle: { fontSize: 13, fontWeight: '700', color: colors.text },
  request: { flexDirection: 'row', alignItems: 'center', gap: spacing.md },
  requestAmount: { fontSize: 14.5, fontWeight: '700', color: colors.text },
  reason: { fontSize: 12.5, lineHeight: 18, color: colors.danger, marginTop: 2 },
  cancel: { fontSize: 12.5, fontWeight: '600', color: colors.danger },
});
