import { Check, Lock } from 'lucide-react';
import { t } from '../i18n';
import { usePOSStore } from '../store/pos-store';
import { POS_MODES, type PosModeId } from '../register/modes';
import { useRegisterMode } from '../register/mode-store';

/** Layout sketches in a 96x60 box: [x, y, width, height]. */
const SKETCHES: Record<PosModeId, number[][]> = {
  Standard: [[2, 2, 14, 56], [19, 2, 18, 18], [40, 2, 18, 18], [19, 23, 18, 18], [40, 23, 18, 18], [61, 2, 33, 56]],
  Tiles: [[2, 2, 28, 28], [32, 2, 28, 13], [32, 17, 13, 13], [47, 17, 13, 13], [2, 32, 58, 26], [63, 2, 31, 56]],
  Classic: [[2, 2, 34, 44], [39, 2, 55, 8], [39, 13, 26, 33], [68, 13, 26, 33], [2, 49, 92, 9]],
  Keyboard: [[2, 2, 92, 9], [2, 14, 92, 5], [2, 22, 92, 5], [2, 30, 92, 5], [2, 45, 16, 13], [21, 45, 16, 13], [40, 45, 16, 13], [59, 45, 16, 13], [78, 45, 16, 13]],
  Floor: [[4, 6, 18, 18], [30, 6, 26, 18], [4, 34, 26, 18], [38, 34, 18, 18], [63, 2, 31, 56]],
};

export default function SettingsPosMode() {
  const posProfile = usePOSStore((s) => s.posProfile);
  const { mode, canChange, setMode } = useRegisterMode();
  if (!posProfile) return null;

  return (
    <section>
      <div className="flex items-center justify-between gap-3 mb-2">
        <h2 className="text-xs font-semibold uppercase tracking-wide text-gray-500">{t('pos_mode.title')}</h2>
        <p className="flex items-center gap-1 text-xs text-gray-500">
          {canChange ? (
            t('pos_mode.this_device')
          ) : (
            <>
              <Lock className="w-3 h-3" />
              {t('pos_mode.set_by_manager')}
            </>
          )}
        </p>
      </div>
      <div className="grid grid-cols-2 md:grid-cols-3 lg:grid-cols-5 gap-3">
        {POS_MODES.map((m) => {
          const selected = m.id === mode;
          return (
            <button
              key={m.id}
              type="button"
              aria-pressed={selected}
              disabled={!canChange}
              onClick={() => setMode(m.id)}
              className={`flex flex-col items-start gap-2 rounded-lg border bg-white p-3 text-start transition-colors ${
                selected ? 'border-primary-500 ring-1 ring-primary-500' : 'border-border enabled:hover:border-gray-400'
              } ${!canChange && !selected ? 'opacity-50' : ''}`}
            >
              <svg viewBox="0 0 96 60" aria-hidden="true" className="w-full rounded bg-gray-50 fill-gray-300">
                {SKETCHES[m.id].map(([x, y, width, height]) => (
                  <rect key={`${x}-${y}`} x={x} y={y} width={width} height={height} rx="2" />
                ))}
              </svg>
              <span className="flex w-full items-center justify-between gap-1 text-sm font-medium text-gray-900">
                <span className="flex items-center gap-1.5">
                  <m.icon className="w-4 h-4" />
                  {t(m.labelKey)}
                </span>
                {selected && <Check className="w-4 h-4 text-primary-600" />}
              </span>
              <span className="text-xs text-gray-500">{t(m.descriptionKey)}</span>
            </button>
          );
        })}
      </div>
    </section>
  );
}
