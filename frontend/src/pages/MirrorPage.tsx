import { useEffect, useState } from 'react';
import {
  Cloud,
  CloudFog,
  CloudLightning,
  CloudMoon,
  CloudRain,
  CloudSnow,
  CloudSun,
  LoaderCircle,
  Moon,
  Sun,
  Wind,
  type LucideIcon,
} from 'lucide-react';

// Full-screen display shown behind the two-way mirror. Black is see-through
// glass, so everything but the clock stays dark until Speculum is in use.

interface VoiceState {
  state: 'idle' | 'listening' | 'searching' | 'thinking' | 'speaking';
  request: string;
  reply: string;
  updated: number; // seconds
}

interface Weather {
  place: string;
  temperature: number;
  unit: string;
  summary: string;
  is_day: boolean;
}

// Pick an icon from the NWS short forecast ("Chance Rain Showers",
// "Mostly Cloudy"...). Checked in order, so the strongest condition wins.
function weatherIcon({ summary, is_day }: Weather): LucideIcon {
  const s = summary.toLowerCase();
  if (s.includes('thunder')) return CloudLightning;
  if (s.includes('snow') || s.includes('sleet') || s.includes('ice')) return CloudSnow;
  if (s.includes('rain') || s.includes('shower') || s.includes('drizzle')) return CloudRain;
  if (s.includes('fog') || s.includes('haze') || s.includes('smoke')) return CloudFog;
  if (s.includes('wind') || s.includes('breezy')) return Wind;
  if (s.includes('partly') || s.includes('mostly sunny') || s.includes('mostly clear')) {
    return is_day ? CloudSun : CloudMoon;
  }
  if (s.includes('cloud') || s.includes('overcast')) return Cloud;
  return is_day ? Sun : Moon;
}

const POLL_MS = 400;
const WEATHER_POLL_MS = 10 * 60_000;
// How long the last answer stays on the glass after Speculum stops talking.
const SHOW_LAST_REPLY_MS = 30_000;
// Slow fades make the wait for the model feel like part of the animation.
const FADE = 'duration-[3000ms]';

const STATUS_LABEL: Record<VoiceState['state'], string> = {
  idle: '',
  listening: "I'm all ears…",
  searching: 'Searching the web…',
  thinking: 'Thinking…',
  speaking: '',
};

function usePoll<T>(url: string, intervalMs: number): T | null {
  const [data, setData] = useState<T | null>(null);
  useEffect(() => {
    let stopped = false;
    const poll = async () => {
      try {
        const res = await fetch(url);
        if (res.ok && !stopped) setData(await res.json());
      } catch {
        // Server not up yet; keep what is on screen.
      }
    };
    void poll();
    const timer = window.setInterval(() => void poll(), intervalMs);
    return () => {
      stopped = true;
      window.clearInterval(timer);
    };
  }, [url, intervalMs]);
  return data;
}

function useNow(): Date {
  const [now, setNow] = useState(() => new Date());
  useEffect(() => {
    const timer = window.setInterval(() => setNow(new Date()), 1000);
    return () => window.clearInterval(timer);
  }, []);
  return now;
}

function WeatherBlock({ weather }: { weather: Weather }) {
  const Icon = weatherIcon(weather);
  return (
    <div className="mt-6 flex flex-col items-center">
      <div className="flex items-center gap-4">
        <Icon className="h-16 w-16" strokeWidth={1.25} aria-hidden />
        <span className="text-6xl font-light">
          {weather.temperature}°{weather.unit}
        </span>
      </div>
      <div className="mt-2 text-3xl text-zinc-300">{weather.summary}</div>
      <div className="mt-1 text-2xl text-zinc-500">{weather.place}</div>
    </div>
  );
}

export function MirrorPage() {
  const voice = usePoll<VoiceState>('/v1/voice/state', POLL_MS);
  const weather = usePoll<{ weather: Weather | null }>(
    '/v1/speculum/weather',
    WEATHER_POLL_MS,
  )?.weather;
  const now = useNow();

  const active = voice !== null && voice.state !== 'idle';
  const recent =
    voice !== null && now.getTime() - voice.updated * 1000 < SHOW_LAST_REPLY_MS;
  const visible = voice !== null && (active || (recent && voice.reply !== ''));

  return (
    <div className="fixed inset-0 cursor-none select-none overflow-hidden bg-black text-white">
      <div className="absolute left-12 top-10 flex flex-col items-center text-center">
        <div className="text-9xl font-light tabular-nums">
          {now.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' })}
        </div>
        <div className="mt-2 text-3xl text-zinc-400">
          {now.toLocaleDateString([], { weekday: 'long', month: 'long', day: 'numeric' })}
        </div>
        {weather && <WeatherBlock weather={weather} />}
      </div>

      <div
        className={`absolute inset-0 flex flex-col items-center justify-center px-24 text-center transition-opacity ${FADE} ${
          visible ? 'opacity-100' : 'opacity-0'
        }`}
      >
        {voice && STATUS_LABEL[voice.state] && (
          <div className="mb-6 flex items-center gap-4 text-3xl text-cyan-300">
            {voice.state === 'thinking' || voice.state === 'searching' ? (
              <LoaderCircle className="h-10 w-10 animate-spin" strokeWidth={1.5} aria-hidden />
            ) : (
              <span className="h-4 w-4 animate-pulse rounded-full bg-cyan-300" />
            )}
            <span className="animate-pulse">{STATUS_LABEL[voice.state]}</span>
          </div>
        )}
        {voice?.request && (
          <div key={voice.request} className={`mb-6 text-3xl text-zinc-400 animate-in fade-in ${FADE}`}>
            “{voice.request}”
          </div>
        )}
        {voice?.reply && (
          // Keyed by request so it fades in once per answer, not per sentence.
          <div
            key={`reply-${voice.request}`}
            className={`max-w-5xl text-5xl font-light leading-tight animate-in fade-in ${FADE}`}
          >
            {voice.reply}
          </div>
        )}
      </div>
    </div>
  );
}
