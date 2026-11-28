import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { localeStorage } from './localeStorage';

let data: Map<string, string>;

function account(namespace: string | null) {
	vi.stubGlobal('document', {
		querySelector: () => (namespace === null ? null : { getAttribute: () => namespace })
	});
}

beforeEach(() => {
	data = new Map();
	vi.stubGlobal('localStorage', {
		getItem: (key: string) => data.get(key) ?? null,
		setItem: (key: string, value: string) => data.set(key, value)
	});
});
afterEach(() => vi.unstubAllGlobals());

it('isolates locale preferences without copying an unscoped locale', () => {
	data.set('PARAGLIDE_LOCALE', 'de');
	account('account-1');
	expect(localeStorage.getLocale()).toBeUndefined();
	localeStorage.setLocale('en');
	account('account-2');
	expect(localeStorage.getLocale()).toBeUndefined();
	localeStorage.setLocale('fr');
	account('account-1');
	expect(localeStorage.getLocale()).toBe('en');
	account('account-2');
	expect(localeStorage.getLocale()).toBe('fr');
	expect(data.get('PARAGLIDE_LOCALE')).toBe('de');
});

it('preserves standalone locale keys and case-insensitive locale matching', () => {
	account(null);
	data.set('PARAGLIDE_LOCALE', 'EN');
	expect(localeStorage.getLocale()).toBe('en');
	localeStorage.setLocale('fr');
	expect(data.get('PARAGLIDE_LOCALE')).toBe('fr');
	data.set('PARAGLIDE_LOCALE', 'invalid');
	expect(localeStorage.getLocale()).toBeUndefined();
});

it('still works when browser storage is unavailable or disabled', () => {
	vi.stubGlobal('localStorage', undefined);
	expect(localeStorage.getLocale()).toBeUndefined();
	expect(() => localeStorage.setLocale('en')).not.toThrow();
	vi.stubGlobal('localStorage', {
		getItem: () => {
			throw new Error('storage disabled');
		},
		setItem: () => {
			throw new Error('storage disabled');
		}
	});
	expect(localeStorage.getLocale()).toBeUndefined();
	expect(() => localeStorage.setLocale('en')).not.toThrow();
});

it('registers the scoped locale strategy before the browser app uses Paraglide', async () => {
	account('account-1');
	data.set('PARAGLIDE_LOCALE', 'de');
	data.set('account-1:PARAGLIDE_LOCALE', 'fr');
	vi.stubGlobal('window', { location: { href: 'https://spoolman.example/' } });
	vi.resetModules();
	await import('../../hooks.client');
	const { getLocale, setLocale } = await import('../paraglide/runtime');
	expect(getLocale()).toBe('fr');
	setLocale('en', { reload: false });
	expect(data.get('account-1:PARAGLIDE_LOCALE')).toBe('en');
	expect(data.get('PARAGLIDE_LOCALE')).toBe('de');
});
