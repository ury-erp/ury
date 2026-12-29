import { fireEvent, render, screen } from '@testing-library/react';
import { BrowserRouter } from 'react-router-dom';
import { describe, expect, it, vi } from 'vitest';
import Header from './Header';

const register = vi.hoisted(() => ({ mode: 'Tiles' }));

vi.mock('react-router-dom', async () => ({
  ...(await vi.importActual<object>('react-router-dom')),
  useLocation: () => ({ pathname: '/register' }),
}));
vi.mock('../i18n', () => ({ t: (key: string) => key, tUser: (name?: string) => name ?? '' }));
vi.mock('./PrinterWatch', () => ({ PrinterStatusButton: () => null }));
vi.mock('../register/mode-store', () => ({
  useRegisterMode: () => ({ mode: register.mode, canChange: false, setMode: vi.fn() }),
}));

const show = () => render(
  <BrowserRouter>
    <Header />
    <div data-testid="mode-tiles"><input type="search" aria-label="tiles" /></div>
  </BrowserRouter>,
);

describe('Header menu search', () => {
  it.each(['Tiles', 'Keyboard', 'Floor'])('is hidden in %s mode', mode => {
    register.mode = mode;
    show();
    expect(screen.queryByPlaceholderText('header.search_placeholder_menu')).toBeNull();
  });

  it('sends Cmd+K to the mode\'s own search', () => {
    register.mode = 'Tiles';
    show();
    fireEvent.keyDown(document, { key: 'k', metaKey: true });
    expect(screen.getByLabelText('tiles')).toHaveFocus();
  });

  it('sends Cmd+K to the Floor menu search', () => {
    register.mode = 'Floor';
    render(
      <BrowserRouter>
        <Header />
        <div data-testid="mode-floor"><input type="search" aria-label="floor" /></div>
      </BrowserRouter>,
    );
    fireEvent.keyDown(document, { key: 'k', metaKey: true });
    expect(screen.getByLabelText('floor')).toHaveFocus();
  });

  it('stays in other modes', () => {
    register.mode = 'Classic';
    show();
    expect(screen.getByPlaceholderText('header.search_placeholder_menu')).toBeInTheDocument();
  });
});
