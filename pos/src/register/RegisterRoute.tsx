import { Component, lazy, Suspense, type ComponentType, type LazyExoticComponent, type ReactNode } from 'react';
import { Button, Spinner } from '@ury/ui';
import POS from '../pages/POS';
import { t } from '../i18n';
import { POS_MODES, type PosModeId } from './modes';
import { useRegisterMode } from './mode-store';

const SCREENS: Partial<Record<PosModeId, LazyExoticComponent<ComponentType>>> = Object.fromEntries(
  POS_MODES.flatMap((m) => (m.load ? [[m.id, lazy(m.load)]] : []))
);

class ModeErrorBoundary extends Component<{ children: ReactNode }, { failed: boolean; useStandard: boolean }> {
  state = { failed: false, useStandard: false };

  static getDerivedStateFromError() {
    return { failed: true };
  }

  componentDidCatch(error: unknown) {
    console.error('POS mode failed:', error);
  }

  render() {
    if (this.state.useStandard) return <POS />;
    if (!this.state.failed) return this.props.children;
    return (
      <div role="alert" className="flex-1 flex flex-col items-center justify-center gap-4">
        <p className="text-gray-700">{t('pos_mode.load_failed')}</p>
        <Button onClick={() => this.setState({ useStandard: true })}>{t('pos_mode.use_standard')}</Button>
      </div>
    );
  }
}

/** What /register renders. The cart lives in the store, so changing mode keeps it. */
export default function RegisterRoute() {
  const { mode } = useRegisterMode();
  const Screen = SCREENS[mode];
  if (!Screen) return <POS />;

  return (
    <ModeErrorBoundary key={mode}>
      <Suspense
        fallback={
          <div className="flex-1 flex items-center justify-center">
            <Spinner message={t('common.loading')} />
          </div>
        }
      >
        <div className="flex flex-1 w-full h-full min-h-0 overflow-hidden">
          <Screen />
        </div>
      </Suspense>
    </ModeErrorBoundary>
  );
}
