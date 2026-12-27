/** Mirrors the Analysis model in backend/src/smartdrop/engine.py. */
export interface Destination {
  path: string;
  label: string;
  score: number;
  reason: string;
}

export interface Analysis {
  id: string;
  path: string;
  original_name: string;
  suggested_name: string;
  extension: string;
  category: string;
  summary: string;
  confidence: 'high' | 'medium' | 'low';
  engine: 'openai' | 'local';
  warning: string | null;
  destinations: Destination[];
}

export interface ApplyResult {
  ok: boolean;
  path: string;
  new_path: string | null;
  op_id: number | null;
  error: string | null;
}

export type ItemStatus = 'analyzing' | 'ready' | 'working' | 'done' | 'error';

export interface DownloadEntry {
  key: string;
  path: string;
  fileName: string;
  source: string;
  status: ItemStatus;
  createdAt: number;
  analysis?: Analysis;
  result?: ApplyResult;
  error?: string;
}

export interface Preferences {
  autoAnalyze: boolean;
  autoOpen: boolean;
}

export type Command =
  | { type: 'apply'; key: string; name: string; destination: string }
  | { type: 'ignore'; key: string }
  | { type: 'dismiss'; key: string }
  | { type: 'retry'; key: string }
  | { type: 'undo'; key: string }
  | { type: 'openDesktop' }
  | { type: 'ping' };

export type CommandReply = { ok: true } | { ok: false; error: string };
