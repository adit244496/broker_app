import { Ionicons } from '@expo/vector-icons';
import * as DocumentPicker from 'expo-document-picker';
import * as ImagePicker from 'expo-image-picker';
import { Alert, Pressable, StyleSheet, Text, View } from 'react-native';
import { colors, radius, spacing } from '@/theme';
import type { PickedDocument } from '@/types/models';

const MAX_MB = 5; // as the backend allows

/** `limit` above 1 lets them choose several at once. */
async function pickPhotos(limit = 1): Promise<PickedDocument[]> {
  const res = await ImagePicker.launchImageLibraryAsync({
    mediaTypes: ['images'],
    allowsMultipleSelection: limit > 1,
    selectionLimit: limit,
    orderedSelection: true,
    quality: 0.7, // readable, and well under the limit
    // iPhone photos are HEIC, which the backend (and many PCs) can't open: ask for a JPEG.
    preferredAssetRepresentationMode: ImagePicker.UIImagePickerPreferredAssetRepresentationMode.Compatible,
  });
  return res.canceled ? [] : res.assets.map((a, i) => ({ uri: a.uri, name: a.fileName ?? (i ? `photo-${i + 1}.jpg` : 'photo.jpg'), size: a.fileSize }));
}

async function pickFiles(multiple = false): Promise<PickedDocument[]> {
  const res = await DocumentPicker.getDocumentAsync({ type: ['application/pdf', 'image/jpeg', 'image/png'], copyToCacheDirectory: true, multiple });
  return res.canceled ? [] : res.assets.map((a) => ({ uri: a.uri, name: a.name, size: a.size }));
}

/** "Attach document" under a number on the registration form: a photo, or a PDF from the phone's files. */
export function DocumentField({
  label,
  value,
  onChange,
  placeholder = `Attach ${label} document (optional)`,
  prompt = 'Attach a photo or a PDF, so we can check the number.',
}: {
  label: string;
  value?: PickedDocument;
  onChange: (doc?: PickedDocument) => void;
  /** Shown until a file is attached. */
  placeholder?: string;
  /** The line under the picker's title. */
  prompt?: string;
}) {
  const pick = async (from: () => Promise<PickedDocument[]>) => {
    try {
      const [doc] = await from();
      if (!doc) return;
      if (doc.size && doc.size > MAX_MB * 1024 * 1024) {
        Alert.alert('File too large', `Choose a file up to ${MAX_MB} MB.`);
        return;
      }
      onChange(doc);
    } catch {
      Alert.alert("Couldn't open the file", 'Please try another one.');
    }
  };
  const choose = () =>
    Alert.alert(`${label} document`, prompt, [
      { text: 'Choose a photo', onPress: () => void pick(() => pickPhotos()) },
      { text: 'Choose a file (PDF)', onPress: () => void pick(() => pickFiles()) },
      { text: 'Cancel', style: 'cancel' },
    ]);

  return (
    <View style={styles.row}>
      <Pressable style={styles.button} onPress={choose} accessibilityRole="button" accessibilityLabel={`Attach ${label} document`}>
        <Ionicons name={value ? 'document-attach' : 'attach'} size={18} color={value ? colors.success : colors.primary} />
        <Text style={[styles.text, value && { color: colors.text }]} numberOfLines={1}>
          {value ? value.name : placeholder}
        </Text>
      </Pressable>
      {value ? (
        <Pressable onPress={() => onChange(undefined)} hitSlop={10} accessibilityRole="button" accessibilityLabel={`Remove ${label} document`}>
          <Ionicons name="close-circle" size={20} color={colors.textMuted} />
        </Pressable>
      ) : null}
    </View>
  );
}

// What one withdrawal request can carry, as the backend allows.
const MAX_FILES = 10;
const MAX_TOTAL_MB = 30;

/** Several photos and PDFs: each listed with a remove button, and more can be added until the limit. */
export function DocumentsField({ label, values, onChange, placeholder, prompt }: {
  label: string;
  values: PickedDocument[];
  onChange: (docs: PickedDocument[]) => void;
  placeholder: string;
  prompt: string;
}) {
  const room = MAX_FILES - values.length;
  const add = async (from: () => Promise<PickedDocument[]>) => {
    try {
      const picked = await from();
      if (!picked.length) return;
      const problems: string[] = [];
      const large = picked.filter((d) => d.size && d.size > MAX_MB * 1024 * 1024);
      if (large.length) problems.push(`Over ${MAX_MB} MB: ${large.map((d) => d.name).join(', ')}.`);
      let total = values.reduce((sum, d) => sum + (d.size ?? 0), 0);
      const next = [...values];
      let overCount = 0;
      let overTotal = 0;
      for (const d of picked) {
        if (large.includes(d) || next.some((x) => x.uri === d.uri)) continue;
        if (next.length >= MAX_FILES) overCount++;
        else if (total + (d.size ?? 0) > MAX_TOTAL_MB * 1024 * 1024) overTotal++;
        else {
          next.push(d);
          total += d.size ?? 0;
        }
      }
      if (overCount) problems.push(`You can attach up to ${MAX_FILES} files.`);
      if (overTotal) problems.push(`All files together can be up to ${MAX_TOTAL_MB} MB.`);
      onChange(next);
      if (problems.length) Alert.alert('Some files were not added', problems.join('\n'));
    } catch {
      Alert.alert("Couldn't open the files", 'Please try again.');
    }
  };
  const choose = () =>
    Alert.alert(label, prompt, [
      { text: 'Choose photos', onPress: () => void add(() => pickPhotos(room)) },
      { text: 'Choose files (PDF)', onPress: () => void add(() => pickFiles(true)) },
      { text: 'Cancel', style: 'cancel' },
    ]);

  return (
    <View style={styles.list}>
      {values.map((d, i) => (
        <View key={d.uri} style={[styles.row, styles.item]}>
          <View style={styles.button}>
            <Ionicons name="document-attach" size={18} color={colors.success} />
            <Text style={[styles.text, { color: colors.text }]} numberOfLines={1}>
              {d.name}
            </Text>
          </View>
          <Pressable onPress={() => onChange(values.filter((_, j) => j !== i))} hitSlop={10} accessibilityRole="button" accessibilityLabel={`Remove ${d.name}`}>
            <Ionicons name="close-circle" size={20} color={colors.textMuted} />
          </Pressable>
        </View>
      ))}
      {room > 0 ? (
        <View style={[styles.row, styles.item]}>
          <Pressable style={styles.button} onPress={choose} accessibilityRole="button">
            <Ionicons name={values.length ? 'add' : 'attach'} size={18} color={colors.primary} />
            <Text style={styles.text} numberOfLines={1}>
              {values.length ? 'Add more' : placeholder}
            </Text>
          </Pressable>
        </View>
      ) : null}
      <Text style={styles.hint}>
        {values.length ? `${values.length} of ${MAX_FILES} attached. ` : ''}Up to {MAX_FILES} photos or PDFs, {MAX_MB} MB each.
      </Text>
    </View>
  );
}

const styles = StyleSheet.create({
  list: { gap: spacing.sm, marginBottom: spacing.lg },
  item: { marginTop: 0, marginBottom: 0 },
  hint: { fontSize: 12, color: colors.textMuted },
  row: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: spacing.sm,
    marginTop: -4,
    marginBottom: spacing.lg,
    paddingHorizontal: spacing.md,
    borderWidth: 1,
    borderStyle: 'dashed',
    borderColor: colors.border,
    borderRadius: radius.md,
  },
  button: { flex: 1, flexDirection: 'row', alignItems: 'center', gap: spacing.sm, paddingVertical: 11 },
  text: { flex: 1, fontSize: 13.5, fontWeight: '600', color: colors.primary },
});
