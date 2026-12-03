import { Ionicons } from '@expo/vector-icons';
import { useState } from 'react';
import { Modal, Pressable, StyleSheet, Text, View } from 'react-native';
import { colors, radius, spacing } from '@/theme';
import { formatDate } from '@/utils/format';
import { s } from './ui';

const MONTHS = ['January', 'February', 'March', 'April', 'May', 'June', 'July', 'August', 'September', 'October', 'November', 'December'];
const WEEKDAYS = ['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun'];

const iso = (y: number, m: number, d: number) => `${y}-${String(m + 1).padStart(2, '0')}-${String(d).padStart(2, '0')}`;
/** Today on this phone, as YYYY-MM-DD. */
export const todayIso = () => {
  const d = new Date();
  return iso(d.getFullYear(), d.getMonth(), d.getDate());
};

/** A date picked from a calendar. `value` and `min` (the earliest day offered) are YYYY-MM-DD. */
export function DateField({
  label,
  value,
  onChange,
  required,
  error,
  min,
}: {
  label: string;
  value: string;
  onChange: (value: string) => void;
  required?: boolean;
  error?: string;
  min?: string;
}) {
  const [open, setOpen] = useState(false);
  return (
    <View style={{ marginBottom: spacing.md }}>
      <Text style={s.label}>
        {label}
        {required ? <Text style={{ color: colors.danger }}> *</Text> : null}
      </Text>
      <Pressable
        style={[s.input, styles.field, error ? { borderColor: colors.danger } : null]}
        onPress={() => setOpen(true)}
        accessibilityRole="button"
        accessibilityLabel={`${label}: ${value ? formatDate(value) : 'choose a date'}`}
      >
        <Text style={{ fontSize: 15, color: value ? colors.text : colors.textMuted }}>{value ? formatDate(value) : 'Choose a date'}</Text>
        <Ionicons name="calendar-outline" size={20} color={colors.primary} />
      </Pressable>
      {error ? <Text style={s.error}>{error}</Text> : null}
      {open ? (
        <Calendar
          value={value}
          min={min}
          onClose={() => setOpen(false)}
          onPick={(v) => {
            onChange(v);
            setOpen(false);
          }}
        />
      ) : null}
    </View>
  );
}

function Calendar({ value, min, onPick, onClose }: { value: string; min?: string; onPick: (v: string) => void; onClose: () => void }) {
  const today = todayIso();
  const [start] = useState(() => (value || (min && min > today ? min : today)).split('-').map(Number));
  // Months since year 0, so moving across years needs no special case.
  const [month, setMonth] = useState(start[0]! * 12 + start[1]! - 1);
  const year = Math.floor(month / 12);
  const m = month % 12;
  const days = new Date(year, m + 1, 0).getDate();
  const blanks = (new Date(year, m, 1).getDay() + 6) % 7; // weeks start on Monday
  const cells: (number | null)[] = [...Array<null>(blanks).fill(null), ...Array.from({ length: days }, (_, i) => i + 1)];
  while (cells.length % 7) cells.push(null);
  const weeks = Array.from({ length: cells.length / 7 }, (_, i) => cells.slice(i * 7, i * 7 + 7));
  // Nothing to choose before the earliest day's month.
  const firstMonth = min ? Number(min.slice(0, 4)) * 12 + Number(min.slice(5, 7)) - 1 : 0;

  const arrow = (icon: 'play-skip-back' | 'chevron-back' | 'chevron-forward' | 'play-skip-forward', step: number, name: string) => {
    const disabled = step < 0 && month <= firstMonth;
    return (
      <Pressable
        onPress={() => setMonth(Math.max(firstMonth, month + step))}
        disabled={disabled}
        hitSlop={8}
        style={[styles.arrow, disabled && { opacity: 0.25 }]}
        accessibilityRole="button"
        accessibilityLabel={name}
      >
        <Ionicons name={icon} size={Math.abs(step) === 12 ? 14 : 22} color={colors.primary} />
      </Pressable>
    );
  };

  return (
    <Modal transparent animationType="fade" onRequestClose={onClose}>
      <View style={styles.backdrop}>
        <Pressable style={StyleSheet.absoluteFill} onPress={onClose} accessibilityLabel="Close calendar" />
        <View style={styles.sheet}>
          <View style={styles.head}>
            {arrow('play-skip-back', -12, 'Previous year')}
            {arrow('chevron-back', -1, 'Previous month')}
            <Text style={styles.title} accessibilityRole="header">
              {MONTHS[m]} {year}
            </Text>
            {arrow('chevron-forward', 1, 'Next month')}
            {arrow('play-skip-forward', 12, 'Next year')}
          </View>
          <View style={styles.week}>
            {WEEKDAYS.map((d) => (
              <Text key={d} style={styles.weekday}>
                {d}
              </Text>
            ))}
          </View>
          {weeks.map((week, w) => (
            <View key={w} style={styles.week}>
              {week.map((d, i) => {
                if (!d) return <View key={i} style={styles.cell} />;
                const day = iso(year, m, d);
                const off = !!min && day < min;
                const selected = day === value;
                return (
                  <Pressable
                    key={i}
                    style={styles.cell}
                    disabled={off}
                    onPress={() => onPick(day)}
                    accessibilityRole="button"
                    accessibilityLabel={formatDate(day)}
                    accessibilityState={{ selected, disabled: off }}
                  >
                    <View style={[styles.day, day === today && styles.today, selected && styles.selected]}>
                      <Text style={[styles.dayText, off && { color: colors.border }, selected && { color: colors.white }]}>{d}</Text>
                    </View>
                  </Pressable>
                );
              })}
            </View>
          ))}
          <Pressable onPress={onClose} style={styles.cancel} accessibilityRole="button">
            <Text style={styles.cancelText}>Cancel</Text>
          </Pressable>
        </View>
      </View>
    </Modal>
  );
}

const styles = StyleSheet.create({
  field: { flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between' },
  backdrop: { flex: 1, justifyContent: 'center', padding: spacing.lg, backgroundColor: 'rgba(20,41,59,0.45)' },
  sheet: { width: '100%', maxWidth: 380, alignSelf: 'center', padding: spacing.lg, borderRadius: radius.lg, backgroundColor: colors.card },
  head: { flexDirection: 'row', alignItems: 'center', marginBottom: spacing.md },
  arrow: { width: 34, height: 34, alignItems: 'center', justifyContent: 'center' },
  title: { flex: 1, textAlign: 'center', fontSize: 16, fontWeight: '800', color: colors.text },
  week: { flexDirection: 'row' },
  weekday: { flex: 1, textAlign: 'center', fontSize: 11.5, fontWeight: '600', color: colors.textMuted, paddingVertical: 6 },
  cell: { flex: 1, height: 44, alignItems: 'center', justifyContent: 'center' },
  day: { width: 38, height: 38, borderRadius: 19, alignItems: 'center', justifyContent: 'center' },
  today: { borderWidth: 1, borderColor: colors.accent },
  selected: { backgroundColor: colors.primary, borderColor: colors.primary },
  dayText: { fontSize: 15, fontWeight: '600', color: colors.text },
  cancel: { alignSelf: 'flex-end', paddingHorizontal: spacing.md, paddingVertical: spacing.sm, marginTop: spacing.sm },
  cancelText: { fontSize: 15, fontWeight: '700', color: colors.primary },
});
