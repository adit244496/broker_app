import type { ConfigContext, ExpoConfig } from 'expo/config';

// Extends app.json. While the backend is reached over plain HTTP (an IP address, before the domain and its
// HTTPS certificate exist), Android release builds must be allowed cleartext traffic or every API call fails.
// Once EXPO_PUBLIC_API_BASE_URL is https://, this turns itself off.
const apiUrl = process.env.EXPO_PUBLIC_API_BASE_URL ?? '';
const allowHttp = apiUrl.startsWith('http://');

// APP_VARIANT=test (eas.json profile "test"): the test app, on the test server and the Salesforce sandbox. Its own
// name and package, so it installs next to the real app instead of replacing it.
const IS_TEST = process.env.APP_VARIANT === 'test';

export default ({ config }: ConfigContext): ExpoConfig => {
  const base = config as ExpoConfig;
  return {
    ...base,
    ...(IS_TEST
      ? {
          name: `${base.name} Test`,
          ios: { ...base.ios, bundleIdentifier: `${base.ios?.bundleIdentifier}.test` },
          android: { ...base.android, package: `${base.android?.package}.test` },
        }
      : {}),
    plugins: [
      ...(config.plugins ?? []),
      ['expo-build-properties', { android: { usesCleartextTraffic: allowHttp } }],
    ],
  };
};
