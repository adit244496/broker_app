import { Stack, useLocalSearchParams, useRouter } from 'expo-router';
import { useState } from 'react';
import { Alert, KeyboardAvoidingView, Platform, Pressable, ScrollView, StyleSheet, Text, View } from 'react-native';
import { useSafeAreaInsets } from 'react-native-safe-area-context';
import { brokerageApi, enquiryApi } from '@/api/services';
import { DocumentsField } from '@/components/DocumentField';
import { Button, Card, ErrorState, FormField, Loading } from '@/components/ui';
import { useAsync } from '@/hooks/useAsync';
import { colors, spacing } from '@/theme';
import type { PickedDocument } from '@/types/models';
import { formatRupees } from '@/utils/format';

/** "1,50,000.5" -> 150000.5; undefined when it isn't a positive amount with at most two decimals. */
function parseRupees(text: string) {
  const clean = text.replace(/,/g, '').trim();
  if (!/^\d+(\.\d{1,2})?$/.test(clean)) return undefined;
  const n = Number(clean);
  return n > 0 ? n : undefined;
}

/** Ask to be paid brokerage on one booking, up to what it has left. Ambuja Neotia approves or rejects it, then pays it. */
export default function WithdrawScreen() {
  const { leadId } = useLocalSearchParams<{ leadId: string }>();
  const router = useRouter();
  const insets = useSafeAreaInsets();
  const lead = useAsync(() => enquiryApi.get(leadId), [leadId]);
  const [amount, setAmount] = useState('');
  const [note, setNote] = useState('');
  const [bills, setBills] = useState<PickedDocument[]>([]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string>();

  if (lead.loading && !lead.data) return <Loading />;
  if (lead.error || !lead.data) return <ErrorState message={lead.error ?? ''} onRetry={lead.reload} />;
  const b = lead.data.brokerage;
  const left = b?.balance?.available ?? 0;
  const customer = `${lead.data.firstName} ${lead.data.lastName}`.trim();
  const value = parseRupees(amount);
  const tooMuch = value != null && value > left;

  const submit = async () => {
    if (value == null || tooMuch) return;
    setBusy(true);
    setError(undefined);
    try {
      await brokerageApi.withdraw(leadId, String(value), note, bills);
      Alert.alert('Request sent', `Your request for ${formatRupees(value)} on ${customer}'s booking has been sent. You'll be notified when it's approved and paid.`);
      router.back();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  };

  return (
    <KeyboardAvoidingView style={{ flex: 1 }} behavior={Platform.OS === 'ios' ? 'padding' : undefined}>
      <Stack.Screen options={{ title: 'Withdraw brokerage' }} />
      <ScrollView contentContainerStyle={{ padding: spacing.lg, paddingBottom: insets.bottom + spacing.xl }} keyboardShouldPersistTaps="handled">
        <Card style={{ marginBottom: spacing.lg }}>
          <Text style={styles.customer}>{customer}</Text>
          <Text style={styles.meta}>{lead.data.projectName}</Text>
          <View style={styles.leftRow}>
            <Text style={styles.leftLabel}>Left to withdraw on this booking</Text>
            <Text style={styles.leftValue}>{formatRupees(left)}</Text>
          </View>
        </Card>

        {!b || left <= 0 ? (
          <Text style={styles.meta}>
            There’s nothing to withdraw on this booking right now.
            {b?.status === 'on_hold' ? ` The remaining ${formatRupees(b.onHold)} opens once the first part has been paid to you.` : ''}
          </Text>
        ) : (
          <>
            <FormField
              label="Amount (₹)"
              required
              value={amount}
              onChangeText={(t) => (setAmount(t.replace(/[^\d.,]/g, '')), setError(undefined))}
              keyboardType="decimal-pad"
              placeholder={`Up to ${formatRupees(left)}`}
              error={amount && value == null ? 'Enter an amount above zero, with at most two decimals.' : tooMuch ? `You can withdraw up to ${formatRupees(left)} on this booking.` : undefined}
            />
            <Pressable onPress={() => setAmount(String(left))} style={styles.max} accessibilityRole="button" hitSlop={6}>
              <Text style={styles.maxText}>Withdraw all {formatRupees(left)}</Text>
            </Pressable>

            <Text style={styles.label}>Bills or invoices</Text>
            <DocumentsField
              label="Bills or invoices"
              values={bills}
              onChange={setBills}
              placeholder="Attach photos or files (optional)"
              prompt="Attach photos or PDFs of your bills or invoices. You can choose several at once."
            />
            <FormField label="Note (optional)" value={note} onChangeText={setNote} multiline maxLength={1000} placeholder="Invoice number, bank details reference…" />

            {error ? <Text style={styles.error}>{error}</Text> : null}
            <Button title="Send request" icon="send" loading={busy} disabled={value == null || tooMuch} onPress={submit} />
            <Text style={[styles.meta, { marginTop: spacing.md }]}>
              Ambuja Neotia approves your request, transfers the money, then marks it paid. You can cancel it until it’s approved.
              {b.status === 'on_hold' ? ` Once the first part (${formatRupees(b.withdrawable)}) has been paid, you can request the remaining ${formatRupees(b.onHold)}.` : ''}
            </Text>
          </>
        )}
      </ScrollView>
    </KeyboardAvoidingView>
  );
}

const styles = StyleSheet.create({
  customer: { fontSize: 17, fontWeight: '800', color: colors.text },
  meta: { fontSize: 13, color: colors.textMuted, marginTop: 2, lineHeight: 18 },
  leftRow: { flexDirection: 'row', justifyContent: 'space-between', alignItems: 'center', marginTop: spacing.md },
  leftLabel: { fontSize: 13.5, color: colors.textMuted, flex: 1 },
  leftValue: { fontSize: 18, fontWeight: '800', color: '#15803D' },
  max: { alignSelf: 'flex-start', marginTop: -6, marginBottom: spacing.lg },
  maxText: { fontSize: 13, fontWeight: '700', color: colors.primary },
  label: { fontSize: 13, fontWeight: '600', color: colors.text, marginBottom: spacing.sm },
  error: { color: colors.danger, fontSize: 13.5, marginBottom: spacing.md },
});
