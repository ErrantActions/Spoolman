import { deleteResource, getJson, postJson, putJson } from './http';
import type { OrcaConfig } from '$lib/profiles/orca';

export interface Printer {
	id: number;
	name: string;
	nozzle_diameters: number[];
	comment: string | null;
}

export type PrinterInput = Omit<Printer, 'id'>;

export interface PrintProfile {
	id: number;
	name: string;
	filament_id: number | null;
	spool_id: number | null;
	printer_id: number | null;
	nozzle_diameter: number | null;
	notes: string | null;
	config: OrcaConfig;
	created_at: string;
	updated_at: string;
}

export type ProfileInput = Omit<PrintProfile, 'id' | 'created_at' | 'updated_at'>;
export type ProfileUpdate = Omit<ProfileInput, 'filament_id' | 'spool_id'>;

export const printersApi = {
	list: (signal?: AbortSignal) => getJson<Printer[]>('/printer', {}, signal),
	create: (body: PrinterInput) => postJson<Printer>('/printer', body),
	update: (id: number, body: PrinterInput) => putJson<Printer>(`/printer/${id}`, body),
	delete: (id: number) => deleteResource(`/printer/${id}`)
};

export const profilesApi = {
	list: (owner: { filament_id: number } | { spool_id: number }, signal?: AbortSignal) =>
		getJson<PrintProfile[]>('/print-profile', owner, signal),
	create: (body: ProfileInput) => postJson<PrintProfile>('/print-profile', body),
	update: (id: number, body: ProfileUpdate) => putJson<PrintProfile>(`/print-profile/${id}`, body),
	delete: (id: number) => deleteResource(`/print-profile/${id}`)
};
