import { useEffect, useState } from 'react';

// Full-screen display shown behind the two-way mirror. Black is see-through
// glass, so everything but the clock stays dark until Speculum is in use.

interface VoiceState {
  state: 'idle' | 'listening' | 'thinking' | 'speaking';
  request: string;
  reply: string;
  updated: number; // seconds
}

const POLL_MS = 400;
// How long the last answer stays on the glass after Speculum stops talking.
const SHOW_LAST_REPLY_MS = 30_000;

const STATUS_LABEL: Record<VoiceState['state'], string> = {
  idle: '',
  listening: 'Listening…',
  thinking: 'Thinking…',
  speaking: '',
};

function useVoiceState(): VoiceState | null {
  const [voice, setVoice] = useState<VoiceState | null>(null);
  useEffect(() => {
    let stopped = false;
    const poll = async () => {
      try {
        const res = await fetch('/v1/voice/state');
        if (res.ok && !stopped) setVoice(await res.json());
      } catch {
        // Server not up yet; keep showing the clock.
      }
    };
    void poll();
    const timer = window.setInterval(() => void poll(), POLL_MS);
    return () => {
      stopped = true;
      window.clearInterval(timer);
    };
  }, []);
  return voice;
}

function useNow(): Date {
  const [now, setNow] = useState(() => new Date());
  useEffect(() => {
    const timer = window.setInterval(() => setNow(new Date()), 1000);
    return () => window.clearInterval(timer);
  }, []);
  return now;
}

export function MirrorPage() {
  const voice = useVoiceState();
  const now = useNow();

  const active = voice !== null && voice.state !== 'idle';
  const recent =
    voice !== null && now.getTime() - voice.updated * 1000 < SHOW_LAST_REPLY_MS;
  const visible = voice !== null && (active || (recent && voice.reply !== ''));

  return (
    <div className="fixed inset-0 cursor-none select-none overflow-hidden bg-black text-white">
      <div className="absolute left-12 top-10">
        <div className="text-8xl font-light tabular-nums">
          {now.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' })}
        </div>
        <div className="mt-2 text-3xl text-zinc-400">
          {now.toLocaleDateString([], { weekday: 'long', month: 'long', day: 'numeric' })}
        </div>
      </div>

      <div
        className={`absolute inset-x-12 bottom-16 text-center transition-opacity duration-1000 ${
          visible ? 'opacity-100' : 'opacity-0'
        }`}
      >
        {voice && STATUS_LABEL[voice.state] && (
          <div className="mb-6 flex items-center justify-center gap-3 text-2xl text-cyan-300">
            <span className="h-3 w-3 animate-pulse rounded-full bg-cyan-300" />
            {STATUS_LABEL[voice.state]}
          </div>
        )}
        {voice?.request && <div className="mb-4 text-3xl text-zinc-400">“{voice.request}”</div>}
        {voice?.reply && (
          <div className="mx-auto max-w-5xl text-5xl font-light leading-tight">{voice.reply}</div>
        )}
      </div>
    </div>
  );
}
