import { useEffect, useState } from 'react';
import type { Analysis, DownloadEntry } from '../../lib/types';
import { send } from './App';

export function DownloadCard({ entry }: { entry: DownloadEntry }) {
  return (
    <article>
      <div className="file">
        <strong title={entry.path}>{entry.fileName}</strong>
        <span className="meta">
          {[entry.source, entry.analysis?.category].filter(Boolean).join(' · ')}
        </span>
      </div>
      <Body entry={entry} />
    </article>
  );
}

function Body({ entry }: { entry: DownloadEntry }) {
  if (entry.status === 'analyzing') {
    return (
      <p className="progress" role="status">
        Reading the file…
      </p>
    );
  }
  if (entry.status === 'error') {
    return (
      <>
        <p className="notice error" role="alert">
          {entry.error}
        </p>
        <div className="actions">
          <button className="primary" onClick={() => void send({ type: 'retry', key: entry.key })}>
            Try again
          </button>
          <button onClick={() => void send({ type: 'dismiss', key: entry.key })}>Dismiss</button>
        </div>
      </>
    );
  }
  if (entry.status === 'done') return <Done entry={entry} />;
  return entry.analysis ? <Suggestion entry={entry} analysis={entry.analysis} /> : null;
}

function Done({ entry }: { entry: DownloadEntry }) {
  const [error, setError] = useState<string | null>(null);
  return (
    <>
      <p className="notice success" role="status">
        Saved to <span className="path">{entry.result?.new_path}</span>
      </p>
      {error && (
        <p className="notice error" role="alert">
          {error}
        </p>
      )}
      <div className="actions">
        {entry.result?.op_id != null && (
          <button
            onClick={() =>
              void send({ type: 'undo', key: entry.key }).then((reply) => {
                if (!reply.ok) setError(reply.error);
              })
            }
          >
            Undo
          </button>
        )}
        <button onClick={() => void send({ type: 'dismiss', key: entry.key })}>Dismiss</button>
      </div>
    </>
  );
}

function Suggestion({ entry, analysis }: { entry: DownloadEntry; analysis: Analysis }) {
  const extension = analysis.extension;
  const [stem, setStem] = useState('');
  const [destination, setDestination] = useState('');

  useEffect(() => {
    const name = analysis.suggested_name;
    setStem(extension && name.endsWith(extension) ? name.slice(0, -extension.length) : name);
    setDestination(analysis.destinations[0]?.path ?? '');
  }, [analysis.id]);

  const busy = entry.status === 'working';
  return (
    <form
      onSubmit={(event) => {
        event.preventDefault();
        void send({ type: 'apply', key: entry.key, name: stem.trim() + extension, destination });
      }}
    >
      {analysis.summary && <p className="summary">{analysis.summary}</p>}
      {analysis.warning && <p className="notice">{analysis.warning}</p>}
      {entry.error && (
        <p className="notice error" role="alert">
          {entry.error}
        </p>
      )}

      <label className="field">
        <span>Filename</span>
        <span className="name">
          <input
            type="text"
            value={stem}
            disabled={busy}
            spellCheck={false}
            onChange={(event) => setStem(event.target.value)}
          />
          <span className="ext">{extension}</span>
        </span>
      </label>

      <fieldset disabled={busy}>
        <legend>Destination</legend>
        {analysis.destinations.map((option) => (
          <label key={option.path} className="destination" title={option.path}>
            <input
              type="radio"
              name={`destination-${entry.key}`}
              checked={destination === option.path}
              onChange={() => setDestination(option.path)}
            />
            <span>
              {option.label}
              {option.reason && <small>{option.reason}</small>}
            </span>
          </label>
        ))}
      </fieldset>

      <div className="actions">
        <button className="primary" type="submit" disabled={busy || !stem.trim() || !destination}>
          {busy ? 'Saving…' : 'Save file'}
        </button>
        <button
          type="button"
          disabled={busy}
          onClick={() => void send({ type: 'ignore', key: entry.key })}
        >
          Keep original
        </button>
      </div>
    </form>
  );
}
