import { localStorageKey, toLocale } from '$lib/paraglide/runtime';
import { storageKey } from './storageKey';

export const localeStorage = {
	getLocale() {
		try {
			return toLocale(globalThis.localStorage?.getItem(storageKey(localStorageKey)));
		} catch {
			return undefined;
		}
	},
	setLocale(locale: string) {
		try {
			globalThis.localStorage?.setItem(storageKey(localStorageKey), locale);
		} catch {
			/* Storage access may be disabled, just like Paraglide's built-in strategy. */
		}
	}
};
