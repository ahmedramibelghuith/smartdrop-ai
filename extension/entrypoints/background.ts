import { browser } from 'wxt/browser';
import { defineBackground } from 'wxt/utils/define-background';
import { callHost } from '../lib/native';
import { readEntries, readPreferences, updateEntries } from '../lib/store';
import type { Analysis, ApplyResult, Command, CommandReply, DownloadEntry } from '../lib/types';

export default defineBackground(() => {
  // Entries still in flight when the worker starts belong to a worker that died.
  void updateEntries((entries) =>
    entries.map((entry) =>
      entry.status === 'analyzing' || entry.status === 'working'
        ? { ...entry, status: 'error', error: 'Interrupted. Try again.' }
        : entry,
    ),
  ).then(refreshBadge);

  browser.downloads.onChanged.addListener((delta) => {
    if (delta.state?.current === 'complete') void onDownloadComplete(delta.id);
  });

  browser.runtime.onMessage.addListener((command: Command, _sender, sendResponse) => {
    handle(command).then(
      () => sendResponse({ ok: true } satisfies CommandReply),
      (error: unknown) => sendResponse({ ok: false, error: message(error) } satisfies CommandReply),
    );
    return true;
  });

  browser.notifications.onClicked.addListener((id) => {
    void browser.notifications.clear(id);
    void openWindow();
  });
});

async function onDownloadComplete(downloadId: number): Promise<void> {
  if (!(await readPreferences()).autoAnalyze) return;
  const [item] = await browser.downloads.search({ id: downloadId });
  // Private-window downloads never leave the browser.
  if (!item || item.incognito || !item.filename) return;

  const entry: DownloadEntry = {
    key: crypto.randomUUID(),
    path: item.filename,
    fileName: item.filename.split(/[\\/]/).pop() ?? item.filename,
    source: hostOf(item.referrer) || hostOf(item.finalUrl) || hostOf(item.url),
    status: 'analyzing',
    createdAt: Date.now(),
  };
  await updateEntries((entries) => [entry, ...entries]);
  await analyze(entry);
}

async function analyze(entry: DownloadEntry): Promise<void> {
  await patch(entry.key, { status: 'analyzing', error: undefined });
  try {
    const analysis = await callHost<Analysis>('analyze', {
      path: entry.path,
      source: entry.source,
    });
    await patch(entry.key, { status: 'ready', analysis });
    await announce(analysis);
  } catch (error) {
    await patch(entry.key, { status: 'error', error: message(error) });
  }
}

async function handle(command: Command): Promise<void> {
  if (command.type === 'ping') {
    await callHost('ping');
    return;
  }
  if (command.type === 'openDesktop') {
    await callHost('open_desktop');
    return;
  }

  const entry = (await readEntries()).find((candidate) => candidate.key === command.key);
  if (!entry) throw new Error('This download is no longer in the list.');

  switch (command.type) {
    case 'dismiss':
      await remove(entry.key);
      return;
    case 'retry':
      await analyze(entry);
      return;
    case 'ignore':
      await remove(entry.key);
      if (entry.analysis) await callHost('ignore', { analysis_id: entry.analysis.id });
      return;
    case 'apply': {
      if (!entry.analysis || entry.status !== 'ready') return;
      await patch(entry.key, { status: 'working', error: undefined });
      try {
        const result = await callHost<ApplyResult>('apply', {
          path: entry.path,
          new_name: command.name,
          destination: command.destination,
          analysis_id: entry.analysis.id,
        });
        if (!result.ok) throw new Error(result.error ?? 'The file could not be moved.');
        await patch(entry.key, { status: 'done', result });
      } catch (error) {
        await patch(entry.key, { status: 'ready', error: message(error) });
        throw error;
      }
      return;
    }
    case 'undo':
      if (entry.result?.op_id == null) return;
      await callHost('undo', { op_id: entry.result.op_id });
      await patch(entry.key, { status: 'ready', result: undefined, error: undefined });
      return;
  }
}

async function patch(key: string, change: Partial<DownloadEntry>): Promise<void> {
  await updateEntries((entries) =>
    entries.map((entry) => (entry.key === key ? { ...entry, ...change } : entry)),
  );
  await refreshBadge();
}

async function remove(key: string): Promise<void> {
  await updateEntries((entries) => entries.filter((entry) => entry.key !== key));
  await refreshBadge();
}

async function refreshBadge(): Promise<void> {
  const waiting = (await readEntries()).filter((entry) => entry.status === 'ready').length;
  await browser.action.setBadgeBackgroundColor({ color: '#0f766e' });
  await browser.action.setBadgeText({ text: waiting ? String(waiting) : '' });
}

async function announce(analysis: Analysis): Promise<void> {
  if (!(await readPreferences()).autoOpen) return;
  try {
    await browser.action.openPopup();
  } catch {
    // Fails when no browser window has focus, or when a popup is already open.
    await browser.notifications.create({
      type: 'basic',
      iconUrl: browser.runtime.getURL('/icon/128.png'),
      title: 'SmartDrop has a suggestion',
      message: `${analysis.original_name} → ${analysis.suggested_name}`,
    });
  }
}

async function openWindow(): Promise<void> {
  await browser.windows.create({
    url: browser.runtime.getURL('/popup.html'),
    type: 'popup',
    width: 420,
    height: 640,
  });
}

function hostOf(url: string | undefined): string {
  if (!url) return '';
  try {
    return new URL(url).hostname;
  } catch {
    return '';
  }
}

function message(error: unknown): string {
  return error instanceof Error ? error.message : String(error);
}
