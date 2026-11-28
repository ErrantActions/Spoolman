import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { rememberedCamera, rememberCamera } from './cameraChoice';
import { storageKey } from './storageKey';

vi.mock('$lib/api/scanRelay', () => ({ listReaders: async () => [] }));

let data: Map<string, string>;

function account(namespace: string | null) {
	vi.stubGlobal('document', {
		querySelector: () => (namespace === null ? null : { getAttribute: () => namespace })
	});
}

beforeEach(() => {
	data = new Map();
	vi.stubGlobal('localStorage', {
		getItem: vi.fn((key: string) => data.get(key) ?? null),
		setItem: vi.fn((key: string, value: string) => data.set(key, value)),
		removeItem: vi.fn((key: string) => data.delete(key))
	});
});

afterEach(() => vi.unstubAllGlobals());

describe('account browser preferences', () => {
	it('keeps account A and B camera choices separate on the same origin', () => {
		account('account-1');
		rememberCamera('camera-a');
		account('account-2');
		expect(rememberedCamera()).toBeNull();
		rememberCamera('camera-b');
		account('account-1');
		expect(rememberedCamera()).toBe('camera-a');
		account('account-2');
		expect(rememberedCamera()).toBe('camera-b');
	});

	it('never reads or copies a legacy unscoped preference when namespaced', () => {
		data.set('spoolman-v2-scanner-camera', 'legacy-camera');
		account('account-1');
		expect(rememberedCamera()).toBeNull();
		expect(localStorage.getItem).toHaveBeenCalledExactlyOnceWith('account-1:spoolman-v2-scanner-camera');
		expect(localStorage.setItem).not.toHaveBeenCalled();
		rememberCamera('new-camera');
		expect(data.get('spoolman-v2-scanner-camera')).toBe('legacy-camera');
	});

	it('keeps standalone keys and existing preferences unchanged without a meta tag', () => {
		account(null);
		data.set('spoolman-v2-scanner-camera', 'legacy-camera');
		expect(rememberedCamera()).toBe('legacy-camera');
		rememberCamera('new-camera');
		expect(data.get('spoolman-v2-scanner-camera')).toBe('new-camera');
	});

	it('preserves keys when no browser document exists', () => {
		vi.stubGlobal('document', undefined);
		expect(storageKey('preference')).toBe('preference');
	});

	it('does not use unscoped keys when an account meta tag has empty or missing content', () => {
		account('');
		expect(storageKey('preference')).toBe(':preference');
		vi.stubGlobal('document', { querySelector: () => ({ getAttribute: () => null }) });
		expect(storageKey('preference')).toBe(':preference');
	});

	it('only removes the current account scanner pairing', async () => {
		data.set('spoolman-v2-scanner-reader', 'legacy-reader');
		data.set('account-1:spoolman-v2-scanner-reader', 'reader-a');
		data.set('account-2:spoolman-v2-scanner-reader', 'reader-b');
		account('account-1');
		vi.resetModules();
		const { scanner } = await import('../stores/scanner.svelte');
		scanner.unpair();
		expect(data.has('account-1:spoolman-v2-scanner-reader')).toBe(false);
		expect(data.get('account-2:spoolman-v2-scanner-reader')).toBe('reader-b');
		expect(data.get('spoolman-v2-scanner-reader')).toBe('legacy-reader');
	});
});
