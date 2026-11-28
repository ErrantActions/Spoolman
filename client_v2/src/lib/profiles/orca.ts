import type { ProfileInput, ProfileUpdate } from '$lib/api/printProfiles';

export type JsonValue = null | boolean | number | string | JsonValue[] | { [key: string]: JsonValue };
export type OrcaConfig = Record<string, JsonValue>;
export type OrcaErrorCode = 'json' | 'object' | 'type' | 'name' | 'settings' | 'size' | 'finite';

export class OrcaError extends Error {
	constructor(readonly code: OrcaErrorCode) {
		super(code);
	}
}

export const commonKeys = [
	'nozzle_temperature',
	'nozzle_temperature_initial_layer',
	'hot_plate_temp',
	'hot_plate_temp_initial_layer',
	'textured_plate_temp',
	'textured_plate_temp_initial_layer',
	'filament_flow_ratio',
	'filament_max_volumetric_speed',
	'pressure_advance',
	'fan_min_speed',
	'fan_max_speed'
] as const;
export type CommonKey = (typeof commonKeys)[number];

const metadata = new Set([
	'type',
	'name',
	'filament_settings_id',
	'inherits',
	'from',
	'version',
	'is_custom_defined',
	'instantiation',
	'setting_id'
]);

function nonempty(value: JsonValue | undefined): boolean {
	return typeof value === 'string'
		? value.trim().length > 0
		: Array.isArray(value) && value.some((v) => typeof v === 'string' && v.trim().length > 0);
}

function assertFinite(value: JsonValue): void {
	if (typeof value === 'number' && !Number.isFinite(value)) throw new OrcaError('finite');
	if (Array.isArray(value)) value.forEach(assertFinite);
	else if (value !== null && typeof value === 'object') Object.values(value).forEach(assertFinite);
}

/** Editing may temporarily leave a valid JSON object without required preset metadata. */
export function parseOrcaDraft(text: string): OrcaConfig {
	let parsed: unknown;
	try {
		parsed = JSON.parse(text);
	} catch {
		throw new OrcaError('json');
	}
	if (!parsed || typeof parsed !== 'object' || Array.isArray(parsed)) throw new OrcaError('object');
	const config = parsed as OrcaConfig;
	assertFinite(config);
	return config;
}

export function parseOrca(text: string): OrcaConfig {
	const config = parseOrcaDraft(text);
	if (new TextEncoder().encode(JSON.stringify(config)).length > 64 * 1024) throw new OrcaError('size');
	if (config.type !== undefined && config.type !== 'filament') throw new OrcaError('type');
	if (!nonempty(config.name) && !nonempty(config.filament_settings_id)) throw new OrcaError('name');
	if (!nonempty(config.inherits) && !Object.keys(config).some((key) => !metadata.has(key))) {
		throw new OrcaError('settings');
	}
	return config;
}

/** Complex values stay in the JSON editor rather than being coerced into text. */
export function commonValue(config: OrcaConfig, key: CommonKey): string | undefined {
	const raw = config[key];
	const value = Array.isArray(raw) ? raw[0] : raw;
	if (value === undefined) return '';
	return typeof value === 'string' || typeof value === 'number' ? String(value) : undefined;
}

/** Orca often stores values as arrays of strings. Keep that shape and the other slots. */
export function editCommon(config: OrcaConfig, key: CommonKey, text: string): OrcaConfig {
	const next = structuredClone(config);
	if (commonValue(config, key) === undefined) return next;
	if (text === '') {
		const old = next[key];
		if (Array.isArray(old) && old.length > 1) next[key] = ['', ...old.slice(1)];
		else delete next[key];
		return next;
	}
	const old = next[key];
	const first = Array.isArray(old) ? old[0] : old;
	if (!Number.isFinite(Number(text))) throw new OrcaError('finite');
	const value = typeof first === 'number' ? Number(text) : text;
	if (typeof value === 'number' && !Number.isFinite(value)) throw new OrcaError('finite');
	next[key] = Array.isArray(old) ? [value, ...old.slice(1)] : old === undefined ? [text] : value;
	return next;
}

export function profileCopy(
	profile: ProfileUpdate,
	owner: { filament_id: number; spool_id?: never } | { spool_id: number; filament_id?: never }
): ProfileInput {
	return {
		...structuredClone(profile),
		filament_id: owner.filament_id ?? null,
		spool_id: owner.spool_id ?? null
	};
}

export function importedName(config: OrcaConfig): string {
	const value =
		typeof config.name === 'string' && config.name.trim() ? config.name : config.filament_settings_id;
	return typeof value === 'string'
		? value
		: Array.isArray(value)
			? String(value.find((v) => typeof v === 'string' && v.trim()) ?? '')
			: '';
}

export function parseNozzles(text: string): number[] | null {
	if (!text.trim()) return [];
	const values = text.split(',').map((part) => (part.trim() === '' ? NaN : Number(part.trim())));
	return values.every((value) => Number.isFinite(value) && value > 0) ? [...new Set(values)] : null;
}
