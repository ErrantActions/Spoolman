import { describe, expect, it } from 'vitest';
import {
	commonValue,
	editCommon,
	importedName,
	parseNozzles,
	parseOrca,
	parseOrcaDraft,
	profileCopy
} from './orca';

describe('Orca filament JSON', () => {
	it('preserves unknown nested settings, inheritance and array slots when editing a common key', () => {
		const source = {
			type: 'filament',
			name: 'PLA',
			inherits: 'Generic PLA',
			nozzle_temperature: ['210', '215'],
			custom: { nested: [null, true, { future: 4 }] },
			compatible_printers: ['Some printer'],
			compatible_printers_condition: 'nozzle_diameter[0] == 0.4'
		};
		const parsed = parseOrca(JSON.stringify(source));
		const edited = editCommon(parsed, 'nozzle_temperature', '220');
		expect(edited).toEqual({ ...source, nozzle_temperature: ['220', '215'] });
		expect(parsed).toEqual(source);
		expect(parseOrca(JSON.stringify(edited))).toEqual(edited);
		expect(editCommon(parsed, 'nozzle_temperature', '').nozzle_temperature).toEqual(['', '215']);
	});

	it('accepts inherited-only profiles and filament_settings_id without a name', () => {
		expect(parseOrca('{"filament_settings_id":["PLA"],"inherits":"Generic PLA"}').inherits).toBe(
			'Generic PLA'
		);
		expect(importedName({ name: ' ', filament_settings_id: ['PLA'] })).toBe('PLA');
	});

	it.each([
		'[]',
		'null',
		'{"type":"printer","name":"P","inherits":"base"}',
		'{"name":"PLA"}',
		'{"name":" ","nozzle_temperature":["200"]}',
		'{"name":"PLA","custom":1e999}',
		'{'
	])('rejects invalid imports: %s', (text) => {
		expect(() => parseOrca(text)).toThrow();
	});

	it('rejects oversized UTF-8 config rather than counting characters', () => {
		expect(() => parseOrca(JSON.stringify({ name: 'PLA', custom: 'é'.repeat(33000) }))).toThrow('size');
	});

	it('keeps scalar types and leaves complex known values untouched', () => {
		const config = { name: 'PLA', nozzle_temperature: 210, pressure_advance: { future: true } };
		expect(editCommon(config, 'nozzle_temperature', '220').nozzle_temperature).toBe(220);
		expect(commonValue(config, 'pressure_advance')).toBeUndefined();
		expect(editCommon(config, 'pressure_advance', '1')).toEqual(config);
		expect(editCommon(config, 'pressure_advance', '')).toEqual(config);
		expect(editCommon(config, 'nozzle_temperature', '').nozzle_temperature).toBeUndefined();
		expect(() => editCommon(config, 'filament_flow_ratio', 'NaN')).toThrow('finite');
	});

	it('allows common edits to replace the sole setting after temporarily clearing it', () => {
		const config = parseOrca('{"name":"PLA","nozzle_temperature":["200"]}');
		const cleared = editCommon(config, 'nozzle_temperature', '');
		expect(() => parseOrca(JSON.stringify(cleared))).toThrow('settings');
		const draft = parseOrcaDraft(JSON.stringify(cleared));
		const edited = editCommon(draft, 'nozzle_temperature', '220');
		expect(parseOrca(JSON.stringify(edited)).nozzle_temperature).toEqual(['220']);
	});
});

describe('profile scopes', () => {
	it('creates independent spool and shared snapshots without transferring ownership or aliasing JSON', () => {
		const source = {
			name: 'PLA',
			printer_id: 7,
			nozzle_diameter: 0.6,
			notes: null,
			config: { name: 'PLA', inherits: 'Base', custom: { flag: true } }
		};
		const spool = profileCopy(source, { spool_id: 42 });
		const shared = profileCopy(spool, { filament_id: 8 });
		expect(spool).toMatchObject({ filament_id: null, spool_id: 42, printer_id: 7, nozzle_diameter: 0.6 });
		expect(shared).toMatchObject({ filament_id: 8, spool_id: null });
		(spool.config.custom as { flag: boolean }).flag = false;
		expect(shared.config).toEqual(source.config);
	});
});

describe('printer nozzle list', () => {
	it('allows any positive finite size, trims and deduplicates', () => {
		expect(parseNozzles('0.4, 0.6,0.4,0.25')).toEqual([0.4, 0.6, 0.25]);
		expect(parseNozzles('')).toEqual([]);
		for (const text of ['0', '-0.4', 'NaN', '0.4,', 'Infinity']) {
			expect(parseNozzles(text)).toBeNull();
		}
	});
});
