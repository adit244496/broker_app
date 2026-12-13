import { Ionicons } from '@expo/vector-icons';
import * as DocumentPicker from 'expo-document-picker';
import * as ImagePicker from 'expo-image-picker';
import { Alert, Pressable, StyleSheet, Text, View } from 'react-native';
import { colors, radius, spacing } from '@/theme';
import type { PickedDocument } from '@/types/models';

const MAX_MB = 5; // as the backend allows

async function pickPhoto(): Promise<PickedDocument | undefined> {
  const res = await ImagePicker.launchImageLibraryAsync({
    mediaTypes: ['images'],
    quality: 0.7, // readable, and well under the limit
    // iPhone photos are HEIC, which the backend (and many PCs) can't open: ask for a JPEG.
    preferredAssetRepresentationMode: ImagePicker.UIImagePickerPreferredAssetRepresentationMode.Compatible,
  });
  const a = res.canceled ? undefined : res.assets[0];
  return a ? { uri: a.uri, name: a.fileName ?? 'photo.jpg', size: a.fileSize } : undefined;
}

async function pickFile(): Promise<PickedDocument | undefined> {
  const res = await DocumentPicker.getDocumentAsync({ type: ['application/pdf', 'image/jpeg', 'image/png'], copyToCacheDirectory: true });
  const a = res.canceled ? undefined : res.assets[0];
  return a ? { uri: a.uri, name: a.name, size: a.size } : undefined;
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
  const pick = async (from: () => Promise<PickedDocument | undefined>) => {
    try {
      const doc = await from();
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
      { text: 'Choose a photo', onPress: () => void pick(pickPhoto) },
      { text: 'Choose a file (PDF)', onPress: () => void pick(pickFile) },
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

const styles = StyleSheet.create({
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
