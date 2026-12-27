import { useEffect, useState } from 'react';
import { browser } from 'wxt/browser';
import {
  defaultPreferences,
  readEntries,
  readPreferences,
  writePreferences,
} from '../../lib/store';
import type { Command, CommandReply, DownloadEntry, Preferences } from '../../lib/types';
import { DownloadCard } from './DownloadCard';

export async function send(command: Command): Promise<CommandReply> {
  return (await browser.runtime.sendMessage(command)) as CommandReply;
}

export function App() {
  const [entries, setEntries] = useState<DownloadEntry[] | null>(null);
  const [preferences, setPreferences] = useState<Preferences>(defaultPreferences);
  const [connectionError, setConnectionError] = useState<string | null>(null);

  useEffect(() => {
    const load = () => void readEntries().then(setEntries);
    load();
    void readPreferences().then(setPreferences);
    void send({ type: 'ping' }).then((reply) =>
      setConnectionError(reply.ok ? null : reply.error),
    );
    browser.storage.session.onChanged.addListener(load);
    return () => browser.storage.session.onChanged.removeListener(load);
  }, []);

  const change = (update: Partial<Preferences>) => {
    const next = { ...preferences, ...update };
    setPreferences(next);
    void writePreferences(next);
  };

  return (
    <>
      <header>
        <h1>SmartDrop</h1>
        <button
          className="link"
          onClick={() =>
            void send({ type: 'openDesktop' }).then((reply) => {
              if (!reply.ok) setConnectionError(reply.error);
            })
          }
        >
          Open desktop app
        </button>
      </header>

      {connectionError && (
        <p className="notice error" role="alert">
          {connectionError}
        </p>
      )}

      <main>
        {entries?.length === 0 && (
          <p className="empty">
            Nothing to review. When a download finishes, its suggested name and folder appear here.
          </p>
        )}
        {entries?.map((entry) => <DownloadCard key={entry.key} entry={entry} />)}
      </main>

      <footer>
        <label>
          <input
            type="checkbox"
            checked={preferences.autoAnalyze}
            onChange={(event) => change({ autoAnalyze: event.target.checked })}
          />
          Analyze new downloads
        </label>
        <label>
          <input
            type="checkbox"
            checked={preferences.autoOpen}
            onChange={(event) => change({ autoOpen: event.target.checked })}
          />
          Open when ready
        </label>
      </footer>
    </>
  );
}
