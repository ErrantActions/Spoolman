import { runInNewContext } from 'node:vm';
import { describe, expect, it, vi } from 'vitest';
import appHtml from '../../app.html?raw';

const script = appHtml.match(/<script>([\s\S]*?)<\/script>/)![1];

function firstPaint(namespace: string | null, values: Record<string, string>) {
	const theme = vi.fn();
	const tint = vi.fn();
	const getItem = vi.fn((key: string) => values[key] ?? null);
	runInNewContext(script, {
		document: {
			documentElement: { setAttribute: theme },
			querySelector: (selector: string) =>
				selector === 'meta[name="spoolman-account"]'
					? namespace === null
						? null
						: { getAttribute: () => namespace }
					: { setAttribute: tint }
		},
		localStorage: { getItem },
		window: { matchMedia: () => ({ matches: false }) }
	});
	return { theme, tint, getItem };
}

describe('theme before first paint', () => {
	it('reads only the current account theme, never another account or the standalone theme', () => {
		const values = {
			'spoolman-v2-theme': 'dark',
			'account-1:spoolman-v2-theme': 'light',
			'account-2:spoolman-v2-theme': 'dark'
		};
		const a = firstPaint('account-1', values);
		expect(a.theme).toHaveBeenCalledWith('data-theme', 'light');
		expect(a.tint).toHaveBeenCalledWith('content', '#f2f1ee');
		expect(a.getItem).toHaveBeenCalledExactlyOnceWith('account-1:spoolman-v2-theme');
		expect(firstPaint('account-2', values).theme).toHaveBeenCalledWith('data-theme', 'dark');
	});

	it('uses the system preference when this account has no saved theme, not the unscoped theme', () => {
		const result = firstPaint('account-1', { 'spoolman-v2-theme': 'dark' });
		expect(result.theme).toHaveBeenCalledWith('data-theme', 'light');
		expect(result.getItem).toHaveBeenCalledExactlyOnceWith('account-1:spoolman-v2-theme');
	});

	it('retains the original theme key for standalone deployments', () => {
		const result = firstPaint(null, { 'spoolman-v2-theme': 'dark' });
		expect(result.theme).toHaveBeenCalledWith('data-theme', 'dark');
		expect(result.getItem).toHaveBeenCalledExactlyOnceWith('spoolman-v2-theme');
	});
});
