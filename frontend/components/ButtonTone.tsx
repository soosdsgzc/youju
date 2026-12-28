import { useId, useSyncExternalStore } from "react";
import { Check, ChevronDown } from "lucide-react";

const preference = "youju:button-tone";
const tones = [
  { value: "ink", label: "深墨黑" },
  { value: "clay", label: "哑光陶棕" },
] as const;
type Tone = (typeof tones)[number]["value"];

// Keep the choice across header remounts even when this browser blocks storage.
let unsaved: Tone | undefined;

function readTone(): Tone {
  if (unsaved) return unsaved;
  try {
    return localStorage.getItem(preference) === "clay" ? "clay" : "ink";
  } catch {
    return "ink";
  }
}

function chooseTone(tone: Tone) {
  try {
    localStorage.setItem(preference, tone);
    unsaved = undefined;
  } catch {
    unsaved = tone;
  }
  // Browsers only send the storage event to other tabs.
  window.dispatchEvent(new Event(preference));
}

function subscribe(refresh: () => void) {
  function sync(event: StorageEvent) {
    if (event.key !== preference && event.key !== null) return;
    unsaved = undefined;
    refresh();
  }
  window.addEventListener(preference, refresh);
  window.addEventListener("storage", sync);
  return () => {
    window.removeEventListener(preference, refresh);
    window.removeEventListener("storage", sync);
  };
}

export function useButtonTone() {
  const tone = useSyncExternalStore(subscribe, readTone, () => "ink" as const);
  return { tone, chooseTone };
}

export function ButtonTone() {
  const { tone } = useButtonTone();
  const group = useId();
  return (
    <div className="tone-picker" data-tone={tone}>
      <span className="tone-caption">主按钮配色</span>
      <div className="tone-choices" role="radiogroup" aria-label="主按钮配色">
        {tones.map(({ value, label }) => (
          <label key={value} title={value === "ink" ? "深墨黑（默认）" : label}>
            <input
              type="radio"
              aria-label={label}
              name={group}
              value={value}
              checked={tone === value}
              onChange={() => chooseTone(value)}
            />
            <span className="tone-swatch" data-color={value} aria-hidden="true">
              {tone === value && <Check />}
            </span>
            {label}
          </label>
        ))}
      </div>
      <label className="tone-compact">
        <span className="tone-swatch" aria-hidden="true" />
        <span aria-hidden="true">{tones.find((option) => option.value === tone)?.label}</span>
        <ChevronDown aria-hidden="true" />
        <select
          aria-label="主按钮配色"
          value={tone}
          onChange={(event) => chooseTone(event.target.value === "clay" ? "clay" : "ink")}
        >
          <optgroup label="主按钮配色">
            {tones.map(({ value, label }) => (
              <option key={value} value={value}>
                {label}
              </option>
            ))}
          </optgroup>
        </select>
      </label>
    </div>
  );
}
