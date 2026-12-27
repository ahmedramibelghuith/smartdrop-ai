import { browser } from 'wxt/browser';

const HOST = 'com.smartdrop.host';

type HostReply<T> = { ok: true; data: T } | { ok: false; error: string };

/**
 * One request per port. An open native port keeps the service worker alive,
 * which matters because an analysis can take longer than its 30 s idle limit.
 */
export function callHost<T>(type: string, payload: object = {}): Promise<T> {
  return new Promise((resolve, reject) => {
    const port = browser.runtime.connectNative(HOST);
    let settled = false;
    port.onMessage.addListener((reply: HostReply<T>) => {
      settled = true;
      port.disconnect();
      if (reply.ok) resolve(reply.data);
      else reject(new Error(reply.error));
    });
    port.onDisconnect.addListener(() => {
      const reason = browser.runtime.lastError?.message ?? '';
      if (settled) return;
      reject(new Error(describe(reason)));
    });
    port.postMessage({ type, payload });
  });
}

function describe(reason: string): string {
  if (/not found/i.test(reason)) {
    return 'The SmartDrop desktop app is not installed. Run scripts/setup.ps1, then try again.';
  }
  if (/forbidden/i.test(reason)) {
    return 'The desktop app does not recognise this extension. Run scripts/setup.ps1 again.';
  }
  return reason || 'The SmartDrop desktop app stopped responding.';
}
