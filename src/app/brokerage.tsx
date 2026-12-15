import { useRouter } from 'expo-router';
import { Alert, FlatList, RefreshControl, StyleSheet, Text, View } from 'react-native';
import { brokerageApi } from '@/api/services';
import { BrokerageDetail } from '@/components/Brokerage';
import { EmptyState, ErrorState, Loading } from '@/components/ui';
import { useAsync } from '@/hooks/useAsync';
import { useRefreshOnFocus } from '@/hooks/useRefreshOnFocus';
import type { Withdrawal } from '@/types/models';
import { colors, spacing } from '@/theme';
import { formatRupees } from '@/utils/format';

/** Brokerage on every booking: what can be withdrawn now, and what opens once that's paid. Payments are made outside the app. */
export default function BrokerageScreen() {
  const router = useRouter();
  const data = useAsync(() => brokerageApi.list());
  // Back from the withdraw screen: show the new request.
  useRefreshOnFocus(data.silentReload);

  if (data.loading && !data.data) return <Loading />;
  if (data.error && !data.data) return <ErrorState message={data.error} onRetry={data.reload} />;
  const { summary, balance, withdrawals } = data.data!;
  // Each booking with its own requests: withdrawals are made booking by booking.
  const records = data.data!.records.map((r) => ({ ...r, withdrawals: withdrawals.filter((w) => w.leadId === r.leadId) }));

  const cancel = (w: Withdrawal) =>
    Alert.alert('Cancel this request?', `Your request for ${formatRupees(w.amount)} will be withdrawn.`, [
      { text: 'Keep it', style: 'cancel' },
      {
        text: 'Cancel request',
        style: 'destructive',
        onPress: async () => {
          try {
            await brokerageApi.cancelWithdrawal(w.id);
            data.silentReload();
          } catch (e) {
            Alert.alert("Couldn't cancel", (e as Error).message);
          }
        },
      },
    ]);

  return (
    <FlatList
      data={records}
      keyExtractor={(b) => b.leadId}
      contentContainerStyle={{ padding: spacing.lg, gap: spacing.md, paddingBottom: spacing.xl * 2 }}
      refreshControl={<RefreshControl refreshing={data.refreshing} onRefresh={data.refresh} />}
      ListHeaderComponent={
        records.length ? (
          <View style={styles.totals}>
            <Total label="Available" value={formatRupees(balance.available)} color="#15803D" />
            <Total label="Paid to you" value={formatRupees(balance.paid)} color={colors.text} />
            <Total label="After that" value={formatRupees(summary.onHold)} color={colors.accentText} />
          </View>
        ) : undefined
      }
      ListEmptyComponent={
        <EmptyState
          icon="wallet-outline"
          title="No bookings yet"
          message="When one of your leads books, its brokerage shows here: what you can withdraw first, and what follows once that is paid."
        />
      }
      renderItem={({ item }) => (
        <BrokerageDetail
          b={item}
          showCustomer
          onPress={() => router.push({ pathname: '/enquiries/[id]', params: { id: item.leadId } })}
          onWithdraw={() => router.push({ pathname: '/withdraw/[leadId]', params: { leadId: item.leadId } })}
          onCancel={cancel}
        />
      )}
    />
  );
}

function Total({ label, value, color }: { label: string; value: string; color: string }) {
  return (
    <View style={styles.total}>
      <Text style={styles.totalLabel}>{label}</Text>
      <Text style={[styles.totalValue, { color }]} numberOfLines={1} adjustsFontSizeToFit>
        {value}
      </Text>
    </View>
  );
}

const styles = StyleSheet.create({
  totals: { flexDirection: 'row', gap: spacing.sm, marginBottom: spacing.xs },
  total: { flex: 1, padding: spacing.md, borderRadius: 14, backgroundColor: colors.card, borderWidth: 1, borderColor: colors.border },
  totalLabel: { fontSize: 12, color: colors.textMuted },
  totalValue: { fontSize: 16, fontWeight: '800', marginTop: 4 },
});
