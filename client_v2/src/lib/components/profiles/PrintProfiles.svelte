<script lang="ts">
	import Button from '../Button.svelte';
	import ConfirmDialog from '../ConfirmDialog.svelte';
	import SectionLabel from '../SectionLabel.svelte';
	import ProfileEditor from './ProfileEditor.svelte';
	import { API_BASE } from '$lib/api/config';
	import { isAbortError } from '$lib/api/http';
	import {
		printersApi,
		profilesApi,
		type Printer,
		type PrintProfile,
		type ProfileUpdate
	} from '$lib/api/printProfiles';
	import { importedName, OrcaError, parseOrca } from '$lib/profiles/orca';
	import * as m from '$lib/paraglide/messages';

	let { filamentId, spoolId }: { filamentId: number; spoolId?: number } = $props();
	let profiles = $state<PrintProfile[]>([]);
	let printers = $state<Printer[]>([]);
	let loading = $state(true);
	let error = $state('');
	let revision = $state(0);
	let editor = $state<{ profile: PrintProfile | null; initial: ProfileUpdate } | null>(null);
	let deleting = $state<PrintProfile | null>(null);
	let busy = $state(false);
	let fileInput = $state<HTMLInputElement>();

	$effect(() => {
		const owner = spoolId === undefined ? { filament_id: filamentId } : { spool_id: spoolId };
		void revision;
		const controller = new AbortController();
		loading = true;
		error = '';
		Promise.all([profilesApi.list(owner, controller.signal), printersApi.list(controller.signal)])
			.then(([rows, registry]) => {
				if (controller.signal.aborted) return;
				profiles = rows;
				printers = registry;
			})
			.catch((e) => {
				if (!isAbortError(e, controller.signal)) error = m['profiles.error.load']();
			})
			.finally(() => {
				if (!controller.signal.aborted) loading = false;
			});
		return () => controller.abort();
	});

	function open(profile: PrintProfile) {
		editor = {
			profile,
			initial: {
				name: profile.name,
				printer_id: profile.printer_id,
				nozzle_diameter: profile.nozzle_diameter,
				notes: profile.notes,
				config: parseOrca(JSON.stringify(profile.config))
			}
		};
	}

	function create() {
		editor = {
			profile: null,
			initial: {
				name: m['profiles.new'](),
				printer_id: null,
				nozzle_diameter: null,
				notes: null,
				config: { type: 'filament', name: m['profiles.new'](), nozzle_temperature: ['200'] }
			}
		};
	}

	async function importFile(event: Event) {
		const input = event.currentTarget as HTMLInputElement;
		const file = input.files?.[0];
		input.value = '';
		if (!file) return;
		error = '';
		if (!file.name.toLowerCase().endsWith('.json')) {
			error = m['profiles.error.file']();
			return;
		}
		// Avoid reading an unbounded upload into memory; whitespace is not part of the stored config.
		if (file.size > 1024 * 1024) {
			error = m['profiles.error.size']();
			return;
		}
		try {
			const config = parseOrca(await file.text());
			editor = {
				profile: null,
				initial: {
					name: importedName(config),
					printer_id: null,
					nozzle_diameter: null,
					notes: null,
					config
				}
			};
		} catch (e) {
			const labels = {
				json: m['profiles.error.json'],
				object: m['profiles.error.object'],
				type: m['profiles.error.type'],
				name: m['profiles.error.configName'],
				settings: m['profiles.error.settings'],
				size: m['profiles.error.size'],
				finite: m['profiles.error.finite']
			};
			error = e instanceof OrcaError ? labels[e.code]() : m['profiles.error.file']();
		}
	}

	async function remove() {
		if (!deleting || busy) return;
		busy = true;
		try {
			await profilesApi.delete(deleting.id);
			deleting = null;
			revision++;
		} catch {
			error = m['profiles.error.delete']();
		} finally {
			busy = false;
		}
	}
</script>

<section class="profiles">
	<SectionLabel>{m['profiles.title']()}</SectionLabel>
	<p class="hint">{m['profiles.importHint']()}</p>
	<div class="actions">
		<Button variant="outline" disabled={loading} onclick={create}>{m['profiles.new']()}</Button>
		<Button variant="outline" disabled={loading} onclick={() => fileInput?.click()}
			>{m['profiles.import']()}</Button
		>
		<input
			hidden
			type="file"
			accept=".json,application/json"
			bind:this={fileInput}
			onchange={importFile}
			aria-label={m['profiles.import']()}
		/>
	</div>
	{#if error}
		<p class="error" role="alert">{error}</p>
		<Button variant="ghost" onclick={() => revision++}>{m['profiles.retry']()}</Button>
	{/if}
	{#if loading}
		<p class="hint">{m['profiles.loading']()}</p>
	{:else if profiles.length === 0 && !error}
		<p class="hint">{m['profiles.empty']()}</p>
	{:else}
		{#each profiles as profile (profile.id)}
			{@const printer = printers.find((row) => row.id === profile.printer_id)}
			<div class="row">
				<div class="info">
					<strong>{profile.name}</strong>
					<span class="scope"
						>{profile.spool_id === null ? m['profiles.shared']() : m['profiles.spool']()}</span
					>
					<div class="hint">
						{printer ? m['profiles.tunedFor']({ name: printer.name }) : m['profiles.noPrinter']()}
						{#if profile.nozzle_diameter !== null}
							· {profile.nozzle_diameter} mm{/if}
					</div>
					{#if profile.notes}<p class="hint notes">{profile.notes}</p>{/if}
				</div>
				<div class="actions">
					<Button variant="ghost" onclick={() => open(profile)}>
						{spoolId !== undefined && profile.spool_id === null
							? m['profiles.customize']()
							: m['profiles.edit']()}
					</Button>
					<!-- The API base already includes the deployment prefix; this is a file endpoint. -->
					<!-- eslint-disable-next-line svelte/no-navigation-without-resolve -->
					<a class="download" href={`${API_BASE}/print-profile/${profile.id}/download`} download
						>{m['profiles.download']()}</a
					>
					{#if spoolId === undefined || profile.spool_id === spoolId}
						<Button variant="danger-ghost" onclick={() => (deleting = profile)}
							>{m['buttons.delete']()}</Button
						>
					{/if}
				</div>
			</div>
		{/each}
	{/if}
</section>

{#if editor}
	<ProfileEditor
		profile={editor.profile}
		initial={editor.initial}
		{printers}
		{filamentId}
		{spoolId}
		onclose={() => (editor = null)}
		onsaved={() => {
			editor = null;
			revision++;
		}}
	/>
{/if}

<ConfirmDialog
	open={deleting !== null}
	title={m['profiles.deleteTitle']()}
	lines={[m['profiles.deleteHint']({ name: deleting?.name ?? '' })]}
	{busy}
	onclose={() => (deleting = null)}
	onconfirm={remove}
/>

<style>
	.profiles {
		padding: 16px 0;
	}
	.hint {
		color: var(--text-dim);
		font-size: 12px;
		line-height: 1.5;
		margin: 6px 0;
	}
	.actions {
		display: flex;
		gap: 4px;
		align-items: center;
		flex-wrap: wrap;
	}
	.row {
		border-bottom: 1px solid var(--border);
		padding: 12px 0;
	}
	.info {
		min-width: 0;
		overflow-wrap: anywhere;
	}
	strong {
		font-size: 13px;
	}
	.scope {
		font-size: 11px;
		color: var(--accent-link);
		margin-left: 6px;
	}
	.download {
		color: var(--accent-link);
		font-size: 12px;
		padding: 7px;
	}
	.notes {
		white-space: pre-wrap;
	}
	.error {
		color: var(--danger);
		font-size: 12px;
	}
</style>
