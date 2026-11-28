import { defineCustomClientStrategy } from '$lib/paraglide/runtime';
import { localeStorage } from '$lib/utils/localeStorage';

defineCustomClientStrategy('custom-account-storage', localeStorage);
