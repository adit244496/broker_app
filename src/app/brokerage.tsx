import { useRouter } from 'expo-router';
import { FlatList, RefreshControl, StyleSheet, Text, View } from 'react-native';
import { brokerageApi } from '@/api/services';
import { BrokerageDetail } from '@/components/Brokerage';
import { EmptyState, ErrorState, Loading } from '@/components/ui';
import { useAsync } from '@/hooks/useAsync';
import { colors, spacing } from '@/theme';
import { formatRupees } from '@/utils/format';

/** Brokerage on every booking: what can be withdrawn now and what is on hold. Payments are made outside the app. */
export default function BrokerageScreen() {
  const router = useRouter();
  const data = useAsync(() => brokerageApi.list());

  if (data.loading && !data.data) return <Loading />;
  if (data.error && !data.data) return <ErrorState message={data.error} onRetry={data.reload} />;
  const { summary, records } = data.data!;

  return (
    <FlatList
      data={records}
      keyExtractor={(b) => b.leadId}
      contentContainerStyle={{ padding: spacing.lg, gap: spacing.md, paddingBottom: spacing.xl * 2 }}
      refreshControl={<RefreshControl refreshing={data.refreshing} onRefresh={data.refresh} />}
      ListHeaderComponent={
        records.length ? (
          <View style={styles.totals}>
            <Total label="Withdrawable" value={formatRupees(summary.withdrawable)} color="#15803D" />
            <Total label="On hold" value={formatRupees(summary.onHold)} color={colors.accentText} />
            <Total label="Total" value={formatRupees(summary.totalBrokerage)} color={colors.text} />
          </View>
        ) : undefined
      }
      ListEmptyComponent={
        <EmptyState
          icon="wallet-outline"
          title="No bookings yet"
          message="When one of your leads books, its brokerage shows here: what you can withdraw now and what is on hold."
        />
      }
      renderItem={({ item }) => (
        <BrokerageDetail b={item} showCustomer onPress={() => router.push({ pathname: '/enquiries/[id]', params: { id: item.leadId } })} />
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
