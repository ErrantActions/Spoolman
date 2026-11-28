/**
 * The gateway supplies a non-secret account namespace before any scripts run.
 * Never fall back to another account's (or standalone) stored preferences.
 */
export function storageKey(key: string): string {
	const account =
		typeof document === 'undefined' ? null : document.querySelector('meta[name="spoolman-account"]');
	return account == null ? key : `${account.getAttribute('content') ?? ''}:${key}`;
}
