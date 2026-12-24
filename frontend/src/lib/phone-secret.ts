/**
 * Short-lived in-memory cache for Android secrets already stored in Keystore.
 * Never persist these values here: this module only lets synchronous request
 * header builders access the key after hydratePhoneSecrets() has loaded it.
 */
const secrets = new Map<string, string>();

export function getCachedPhoneSecret(name: string): string {
  return secrets.get(name) ?? '';
}

export function setCachedPhoneSecret(name: string, value: string): void {
  if (value) secrets.set(name, value);
  else secrets.delete(name);
}

export function deleteCachedPhoneSecret(name: string): void {
  secrets.delete(name);
}
