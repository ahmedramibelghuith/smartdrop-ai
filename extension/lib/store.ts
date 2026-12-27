import { browser } from 'wxt/browser';
import type { DownloadEntry, Preferences } from './types';

const ENTRIES = 'entries';
const PREFS = 'preferences';
const MAX_ENTRIES = 30;

export const defaultPreferences: Preferences = { autoAnalyze: true, autoOpen: true };

export async function readEntries(): Promise<DownloadEntry[]> {
  const stored = await browser.storage.session.get(ENTRIES);
  return (stored[ENTRIES] as DownloadEntry[] | undefined) ?? [];
}

// Only the background worker writes entries. Queueing the read-modify-write
// cycles stops downloads that finish together from overwriting each other.
let queue: Promise<unknown> = Promise.resolve();

export function updateEntries(
  change: (entries: DownloadEntry[]) => DownloadEntry[],
): Promise<DownloadEntry[]> {
  const next = queue.then(async () => {
    const entries = change(await readEntries()).slice(0, MAX_ENTRIES);
    await browser.storage.session.set({ [ENTRIES]: entries });
    return entries;
  });
  queue = next.catch(() => undefined);
  return next;
}

export async function readPreferences(): Promise<Preferences> {
  const stored = await browser.storage.local.get(PREFS);
  return { ...defaultPreferences, ...(stored[PREFS] as Partial<Preferences> | undefined) };
}

export async function writePreferences(preferences: Preferences): Promise<void> {
  await browser.storage.local.set({ [PREFS]: preferences });
}
