<script lang="ts">
	import Button from '../Button.svelte';
	import Card from '../Card.svelte';
	import ConfirmDialog from '../ConfirmDialog.svelte';
	import { printersApi, type Printer } from '$lib/api/printProfiles';
	import { isAbortError } from '$lib/api/http';
	import { parseNozzles } from '$lib/profiles/orca';
	import * as m from '$lib/paraglide/messages';

	let printers = $state<Printer[]>([]);
	let loading = $state(true);
	let error = $state('');
	let revision = $state(0);
	let editing = $state<number | 'new' | null>(null);
	let name = $state('');
	let nozzles = $state('');
	let comment = $state('');
	let busy = $state(false);
	let deleting = $state<Printer | null>(null);
	let dialog = $state<HTMLDialogElement>();

	$effect(() => {
		void revision;
		const controller = new AbortController();
		loading = true;
		error = '';
		printersApi
			.list(controller.signal)
			.then((rows) => {
				if (!controller.signal.aborted) printers = rows;
			})
			.catch((e) => {
				if (!isAbortError(e, controller.signal)) error = m['printers.error.load']();
			})
			.finally(() => {
				if (!controller.signal.aborted) loading = false;
			});
		return () => controller.abort();
	});

	$effect(() => {
		if (editing !== null) dialog?.showModal();
	});

	function edit(printer?: Printer) {
		name = printer?.name ?? '';
		nozzles = printer?.nozzle_diameters.join(', ') ?? '';
		comment = printer?.comment ?? '';
		error = '';
		editing = printer?.id ?? 'new';
	}

	async function save(event: SubmitEvent) {
		event.preventDefault();
		if (busy || editing === null) return;
		const diameters = parseNozzles(nozzles);
		if (!name.trim()) {
			error = m['printers.error.name']();
			return;
		}
		if (diameters === null) {
			error = m['printers.error.nozzles']();
			return;
		}
		busy = true;
		error = '';
		try {
			const body = { name: name.trim(), nozzle_diameters: diameters, comment: comment.trim() || null };
			if (editing === 'new') await printersApi.create(body);
			else await printersApi.update(editing, body);
			editing = null;
			revision++;
		} catch (e) {
			error = `${m['printers.error.save']()} ${e instanceof Error ? e.message : ''}`;
		} finally {
			busy = false;
		}
	}

	async function remove() {
		if (!deleting || busy) return;
		busy = true;
		try {
			await printersApi.delete(deleting.id);
			deleting = null;
			revision++;
		} catch {
			error = m['printers.error.delete']();
		} finally {
			busy = false;
		}
	}
</script>

<p class="hint">{m['printers.hint']()}</p>
<Card>
	<div class="content">
		<Button variant="outline" disabled={loading} onclick={() => edit()}>{m['printers.add']()}</Button>
		{#if loading}<p class="hint">{m['profiles.loading']()}</p>
		{:else if printers.length === 0}<p class="hint">{m['printers.empty']()}</p>{/if}
		{#each printers as printer (printer.id)}
			<div class="row">
				<div class="info">
					<strong>{printer.name}</strong>
					<div class="hint">{printer.nozzle_diameters.map((size) => `${size} mm`).join(', ')}</div>
					{#if printer.comment}<p class="hint notes">{printer.comment}</p>{/if}
				</div>
				<div class="actions">
					<Button variant="ghost" onclick={() => edit(printer)}>{m['profiles.edit']()}</Button>
					<Button variant="danger-ghost" onclick={() => (deleting = printer)}>{m['buttons.delete']()}</Button>
				</div>
			</div>
		{/each}
		{#if error && editing === null}
			<p class="error" role="alert">{error}</p>
			<Button variant="ghost" onclick={() => revision++}>{m['profiles.retry']()}</Button>
		{/if}
	</div>
</Card>

{#if editing !== null}
	<dialog
		bind:this={dialog}
		oncancel={(event) => {
			event.preventDefault();
			if (!busy) editing = null;
		}}
		aria-labelledby="printer-editor-title"
	>
		<form onsubmit={save}>
			<h2 id="printer-editor-title">{editing === 'new' ? m['printers.add']() : m['printers.edit']()}</h2>
			<fieldset disabled={busy}>
				<label>{m['printers.name']()}<input bind:value={name} maxlength="128" required /></label>
				<label>{m['printers.nozzles']()}<input bind:value={nozzles} placeholder="0.4, 0.6, 0.8" /></label>
				<p class="hint">{m['printers.nozzlesHint']()}</p>
				<label>{m['printers.comment']()}<textarea rows="3" bind:value={comment}></textarea></label>
			</fieldset>
			{#if error}<p class="error" role="alert">{error}</p>{/if}
			<div class="actions">
				<Button variant="outline" disabled={busy} onclick={() => (editing = null)}
					>{m['buttons.cancel']()}</Button
				>
				<Button type="submit" disabled={busy}>{m['profiles.save']()}</Button>
			</div>
		</form>
	</dialog>
{/if}

<ConfirmDialog
	open={deleting !== null}
	title={m['printers.deleteTitle']()}
	lines={[m['printers.deleteHint']({ name: deleting?.name ?? '' })]}
	{busy}
	onclose={() => (deleting = null)}
	onconfirm={remove}
/>

<style>
	.content {
		padding: 14px;
	}
	.hint {
		color: var(--text-dim);
		font-size: 12px;
		line-height: 1.5;
		margin: 6px 0 12px;
	}
	.row {
		display: flex;
		justify-content: space-between;
		gap: 8px;
		align-items: center;
		padding: 12px 0;
		border-top: 1px solid var(--border);
		margin-top: 12px;
		flex-wrap: wrap;
	}
	.info {
		min-width: 0;
		overflow-wrap: anywhere;
	}
	strong {
		font-size: 13px;
	}
	.notes {
		white-space: pre-wrap;
	}
	.actions {
		display: flex;
		gap: 8px;
		flex-wrap: wrap;
	}
	dialog {
		width: 440px;
		max-width: calc(100vw - 32px);
		max-height: calc(100dvh - 48px);
		box-sizing: border-box;
		overflow-y: auto;
		padding: 20px;
		background: var(--bg);
		color: var(--text);
		border: 1px solid var(--border-strong);
		border-radius: var(--radius-xl);
	}
	dialog::backdrop {
		background: rgb(0 0 0 / 60%);
	}
	h2 {
		font-size: 16px;
		margin: 0 0 18px;
	}
	fieldset {
		border: 0;
		padding: 0;
		min-width: 0;
	}
	label {
		display: flex;
		flex-direction: column;
		font-size: 12px;
		gap: 5px;
		margin: 12px 0;
	}
	input,
	textarea {
		box-sizing: border-box;
		width: 100%;
		background: var(--surface);
		color: var(--text);
		padding: 8px;
		border: 1px solid var(--border-strong);
		border-radius: var(--radius);
		font: inherit;
	}
	textarea {
		resize: vertical;
	}
	.error {
		color: var(--danger);
		font-size: 12px;
		overflow-wrap: anywhere;
	}
</style>
