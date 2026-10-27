import { appendVoiceMessage } from './store';

const SEQ_KEY = 'openjarvis-voice-seq';
const POLL_MS = 2000;

interface VoiceLogEntry {
  seq: number;
  role: 'user' | 'assistant';
  content: string;
  timestamp: number; // seconds, from the voice assistant
}

// One poller for the whole page. The app can mount twice in development, and
// two pollers would each add every message.
let lastSeq = 0;
let timer: number | null = null;
let inFlight = false;

function readLastSeq(): number {
  try {
    return Number(localStorage.getItem(SEQ_KEY)) || 0;
  } catch {
    return 0;
  }
}

function saveLastSeq(seq: number): void {
  try {
    localStorage.setItem(SEQ_KEY, String(seq));
  } catch {
    // Storage unavailable: messages may repeat after a reload, nothing breaks.
  }
}

async function poll(): Promise<void> {
  if (inFlight) return;
  inFlight = true;
  try {
    const res = await fetch(`/v1/voice/log?after=${lastSeq}`);
    if (!res.ok) return;
    const data = (await res.json()) as { messages: VoiceLogEntry[] };
    for (const entry of data.messages) {
      appendVoiceMessage(entry.role, entry.content, entry.timestamp * 1000);
      lastSeq = entry.seq;
    }
    if (data.messages.length > 0) saveLastSeq(lastSeq);
  } catch {
    // The OpenJarvis server is not running yet; try again next time.
  } finally {
    inFlight = false;
  }
}

/** Show messages from the voice assistant in the "Voice conversation" chat. */
export function startVoiceLogSync(): () => void {
  if (timer === null) {
    lastSeq = readLastSeq();
    void poll();
    timer = window.setInterval(() => void poll(), POLL_MS);
  }
  return () => {};
}
