<script lang="ts">
	import { untrack } from 'svelte';
	import Button from '../Button.svelte';
	import { profilesApi, type Printer, type PrintProfile, type ProfileUpdate } from '$lib/api/printProfiles';
	import {
		commonKeys,
		commonValue,
		editCommon,
		OrcaError,
		parseOrca,
		parseOrcaDraft,
		profileCopy,
		type CommonKey
	} from '$lib/profiles/orca';
	import { toasts } from '$lib/stores/toasts.svelte';
	import * as m from '$lib/paraglide/messages';

	let {
		profile,
		initial,
		printers,
		filamentId,
		spoolId,
		onclose,
		onsaved
	}: {
		profile: PrintProfile | null;
		initial: ProfileUpdate;
		printers: Printer[];
		filamentId: number;
		spoolId?: number;
		onclose: () => void;
		onsaved: () => void;
	} = $props();

	// Each opening mounts a new editor; its draft never mutates the selected row.
	const draft = untrack(() => initial);
	let name = $state(draft.name);
	let printerId = $state(draft.printer_id === null ? '' : String(draft.printer_id));
	let nozzle = $state(draft.nozzle_diameter === null ? '' : String(draft.nozzle_diameter));
	let notes = $state(draft.notes ?? '');
	let json = $state(JSON.stringify(draft.config, null, 2));
	let busy = $state(false);
	let error = $state('');
	let invalidCommon = $state<Partial<Record<CommonKey, string>>>({});
	let hasCommonErrors = $derived(Object.keys(invalidCommon).length > 0);
	let dialog = $state<HTMLDialogElement>();
	let canUpdate = $derived(profile !== null && (spoolId === undefined || profile.spool_id === spoolId));
	let config = $derived.by(() => {
		try {
			return parseOrcaDraft(json);
		} catch {
			return null;
		}
	});
	let selectedPrinter = $derived(printers.find((printer) => String(printer.id) === printerId));

	const commonLabels = {
		nozzle_temperature: m['profiles.common.nozzle'],
		nozzle_temperature_initial_layer: m['profiles.common.nozzleFirst'],
		hot_plate_temp: m['profiles.common.bed'],
		hot_plate_temp_initial_layer: m['profiles.common.bedFirst'],
		textured_plate_temp: m['profiles.common.textured'],
		textured_plate_temp_initial_layer: m['profiles.common.texturedFirst'],
		filament_flow_ratio: m['profiles.common.flow'],
		filament_max_volumetric_speed: m['profiles.common.volumetric'],
		pressure_advance: m['profiles.common.pressure'],
		fan_min_speed: m['profiles.common.fanMin'],
		fan_max_speed: m['profiles.common.fanMax']
	};
	const errorLabels = {
		json: m['profiles.error.json'],
		object: m['profiles.error.object'],
		type: m['profiles.error.type'],
		name: m['profiles.error.configName'],
		settings: m['profiles.error.settings'],
		size: m['profiles.error.size'],
		finite: m['profiles.error.finite']
	};

	$effect(() => {
		dialog?.showModal();
	});

	async function save(mode: 'update' | 'copy' | 'spool' | 'shared') {
		if (busy) return;
		if (hasCommonErrors) {
			error = m['profiles.error.finite']();
			return;
		}
		error = '';
		let body: ProfileUpdate;
		try {
			if (!name.trim()) {
				error = m['profiles.error.name']();
				return;
			}
			const diameter = nozzle.trim() === '' ? null : Number(nozzle);
			if (diameter !== null && (!Number.isFinite(diameter) || diameter <= 0)) {
				error = m['profiles.error.nozzle']();
				return;
			}
			body = {
				name: name.trim(),
				printer_id: printerId === '' ? null : Number(printerId),
				nozzle_diameter: diameter,
				notes: notes.trim() || null,
				config: parseOrca(json)
			};
		} catch (e) {
			error = e instanceof OrcaError ? errorLabels[e.code]() : m['profiles.error.json']();
			return;
		}
		busy = true;
		try {
			if (mode === 'update' && profile && canUpdate) {
				await profilesApi.update(profile.id, body);
			} else {
				const owner =
					mode === 'shared' || spoolId === undefined ? { filament_id: filamentId } : { spool_id: spoolId };
				await profilesApi.create(profileCopy(body, owner));
			}
			toasts.success(m['profiles.saved']());
			onsaved();
		} catch (e) {
			error = `${m['profiles.error.save']()} ${e instanceof Error ? e.message : ''}`;
		} finally {
			busy = false;
		}
	}
</script>

<dialog
	bind:this={dialog}
	oncancel={(event) => {
		event.preventDefault();
		if (!busy) onclose();
	}}
	aria-labelledby="profile-editor-title"
>
	<div class="head">
		<h2 id="profile-editor-title">{profile ? m['profiles.edit']() : m['profiles.new']()}</h2>
		<Button variant="ghost" disabled={busy} onclick={onclose}>{m['buttons.close']()}</Button>
	</div>
	<p class="hint">{m['profiles.printerHint']()}</p>
	{#if spoolId !== undefined}
		<p class="notice">{m['profiles.snapshotHint']()}</p>
		{#if profile !== null && profile.filament_id !== null}
			<p class="notice">{m['profiles.sharedProtected']()}</p>
		{/if}
	{:else}
		<p class="notice">{m['profiles.sharedHint']()}</p>
	{/if}
	<fieldset disabled={busy}>
		<div class="grid">
			<label>{m['profiles.name']()}<input bind:value={name} maxlength="128" /></label>
			<label
				>{m['profiles.printer']()}
				<select bind:value={printerId}>
					<option value="">{m['profiles.noPrinter']()}</option>
					{#if printerId !== '' && !selectedPrinter}
						<option value={printerId}>{m['profiles.printerUnavailable']({ id: printerId })}</option>
					{/if}
					{#each printers as printer (printer.id)}
						<option value={String(printer.id)}>{printer.name}</option>
					{/each}
				</select>
			</label>
			<label
				>{m['profiles.nozzle']()}
				<input
					type="number"
					min="0.001"
					step="any"
					list="profile-nozzle-sizes"
					bind:value={() => nozzle, (value) => (nozzle = value == null ? '' : String(value))}
				/>
				<datalist id="profile-nozzle-sizes">
					{#each selectedPrinter?.nozzle_diameters ?? [] as size (size)}
						<option value={size}></option>
					{/each}
				</datalist>
			</label>
		</div>
		<label>{m['profiles.notes']()}<textarea rows="2" bind:value={notes}></textarea></label>
		<h3>{m['profiles.common.title']()}</h3>
		<p class="hint">{m['profiles.common.hint']()}</p>
		{#if !config}<p class="hint">{m['profiles.common.invalid']()}</p>{/if}
		<div class="grid">
			{#each commonKeys as key (key)}
				{@const value = config ? commonValue(config, key) : undefined}
				<label
					>{commonLabels[key]()}
					<input
						type="text"
						inputmode="decimal"
						value={invalidCommon[key] ?? value ?? ''}
						aria-invalid={invalidCommon[key] !== undefined}
						disabled={!config || value === undefined}
						placeholder={value === undefined
							? m['profiles.common.complex']()
							: m['profiles.common.inherited']()}
						onchange={(event) => {
							if (!config) return;
							try {
								json = JSON.stringify(editCommon(config, key, event.currentTarget.value), null, 2);
								delete invalidCommon[key];
								if (!hasCommonErrors) error = '';
							} catch {
								invalidCommon[key] = event.currentTarget.value;
								error = m['profiles.error.finite']();
							}
						}}
					/>
				</label>
			{/each}
		</div>
		<details>
			<summary>{m['profiles.advanced']()}</summary>
			<p class="hint">{m['profiles.advancedHint']()}</p>
			<label
				>{m['profiles.config']()}<textarea
					class="json"
					rows="16"
					spellcheck="false"
					value={json}
					oninput={(event) => {
						json = event.currentTarget.value;
						invalidCommon = {};
						error = '';
					}}></textarea></label
			>
		</details>
	</fieldset>
	{#if error}<p class="error" role="alert">{error}</p>{/if}
	<div class="actions">
		<Button variant="outline" disabled={busy} onclick={onclose}>{m['buttons.cancel']()}</Button>
		{#if canUpdate}
			<Button variant="outline" disabled={busy || hasCommonErrors} onclick={() => save('copy')}
				>{m['profiles.saveCopy']()}</Button
			>
			<Button disabled={busy || hasCommonErrors} onclick={() => save('update')}>
				{spoolId === undefined ? m['profiles.saveShared']() : m['profiles.save']()}
			</Button>
		{:else}
			<Button
				disabled={busy || hasCommonErrors}
				onclick={() => save(spoolId === undefined ? 'shared' : 'spool')}
			>
				{spoolId === undefined ? m['profiles.saveShared']() : m['profiles.saveSpool']()}
			</Button>
		{/if}
		{#if spoolId !== undefined}
			<Button variant="outline" disabled={busy || hasCommonErrors} onclick={() => save('shared')}
				>{m['profiles.saveSharedCopy']()}</Button
			>
		{/if}
	</div>
</dialog>

<style>
	dialog {
		width: 760px;
		max-width: calc(100vw - 32px);
		max-height: calc(100dvh - 48px);
		box-sizing: border-box;
		overflow-y: auto;
		background: var(--bg);
		color: var(--text);
		border: 1px solid var(--border-strong);
		border-radius: var(--radius-xl);
		padding: 20px;
	}
	dialog::backdrop {
		background: rgb(0 0 0 / 60%);
	}
	.head,
	.actions {
		display: flex;
		align-items: center;
		gap: 8px;
		flex-wrap: wrap;
	}
	.head {
		justify-content: space-between;
	}
	h2 {
		margin: 0;
		font-size: 16px;
	}
	h3 {
		font-size: 13px;
		margin: 18px 0 4px;
	}
	.hint,
	.notice {
		font-size: 12px;
		color: var(--text-dim);
		line-height: 1.5;
	}
	.notice {
		border-left: 2px solid var(--accent);
		padding-left: 10px;
	}
	fieldset {
		border: 0;
		padding: 0;
		min-width: 0;
	}
	.grid {
		display: grid;
		grid-template-columns: repeat(auto-fit, minmax(190px, 1fr));
		gap: 12px;
	}
	label {
		display: flex;
		flex-direction: column;
		gap: 5px;
		font-size: 12px;
		margin-bottom: 12px;
	}
	input,
	select,
	textarea {
		box-sizing: border-box;
		width: 100%;
		background: var(--surface);
		color: var(--text);
		border: 1px solid var(--border-strong);
		border-radius: var(--radius);
		padding: 8px;
		font: inherit;
	}
	textarea {
		resize: vertical;
	}
	.json {
		font-family: var(--font-mono, monospace);
		font-size: 12px;
	}
	summary {
		cursor: pointer;
		font-size: 13px;
		margin: 12px 0;
	}
	.actions {
		margin-top: 16px;
	}
	.error {
		color: var(--danger);
		font-size: 12px;
		overflow-wrap: anywhere;
	}
</style>
