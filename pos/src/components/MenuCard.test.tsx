import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { beforeEach, describe, expect, it, vi } from 'vitest';

const getItemAvailabilityMock = vi.fn();

vi.mock('../lib/availability-api', async () => {
  const actual = await vi.importActual<typeof import('../lib/availability-api')>('../lib/availability-api');
  return {
    ...actual,
    getItemAvailability: (...args: any[]) => getItemAvailabilityMock(...args),
  };
});

vi.mock('@ury/core', () => ({
  formatCurrency: (amount: number) => `Rs. ${amount}`,
}));

import MenuCard from './MenuCard';

const baseProps = {
  id: '1',
  name: 'Chicken Biryani',
  price: 250,
  item_image: null,
  course: 'Main Course',
  item: 'ITEM-BIRYANI',
  branch: 'Kozhikode',
  company: 'URY',
};

describe('MenuCard availability gating', () => {
  beforeEach(() => {
    getItemAvailabilityMock.mockReset();
  });

  it('stays clickable and shows no badge for a sellable item', async () => {
    getItemAvailabilityMock.mockResolvedValueOnce({
      item_code: 'ITEM-BIRYANI',
      sellable: true,
      available_qty: 5,
      reason_code: 'AVAILABLE',
    });
    const onClick = vi.fn();

    render(<MenuCard {...baseProps} onClick={onClick} />);

    await waitFor(() => expect(getItemAvailabilityMock).toHaveBeenCalled());
    expect(screen.queryByText(/sold out|not available|unavailable/i)).not.toBeInTheDocument();

    await userEvent.click(screen.getByText('Chicken Biryani'));
    expect(onClick).toHaveBeenCalledTimes(1);
  });

  it('disables the card and shows the reason message for a PLAN_EXHAUSTED item', async () => {
    getItemAvailabilityMock.mockResolvedValueOnce({
      item_code: 'ITEM-BIRYANI',
      sellable: false,
      available_qty: 0,
      reason_code: 'PLAN_EXHAUSTED',
    });
    const onClick = vi.fn();

    render(<MenuCard {...baseProps} onClick={onClick} />);

    expect(await screen.findByText('Sold out')).toBeInTheDocument();

    await userEvent.click(screen.getByText('Chicken Biryani'));
    expect(onClick).not.toHaveBeenCalled();
  });
});

describe('MenuCard image gating', () => {
  beforeEach(() => {
    getItemAvailabilityMock.mockReset();
    getItemAvailabilityMock.mockResolvedValue({
      item_code: 'ITEM-BIRYANI',
      sellable: true,
      available_qty: 5,
      reason_code: 'AVAILABLE',
    });
  });

  it('renders the item image when showImage is true and item_image is provided', async () => {
    render(
      <MenuCard
        {...baseProps}
        item_image="https://example.com/biryani.jpg"
        showImage={true}
      />
    );

    await waitFor(() => expect(getItemAvailabilityMock).toHaveBeenCalled());
    expect(screen.getByRole('img', { name: 'Chicken Biryani' })).toBeInTheDocument();
  });

  it('falls back to initials when showImage is false even if item_image is provided', async () => {
    render(
      <MenuCard
        {...baseProps}
        item_image="https://example.com/biryani.jpg"
        showImage={false}
      />
    );

    await waitFor(() => expect(getItemAvailabilityMock).toHaveBeenCalled());
    expect(screen.queryByRole('img')).not.toBeInTheDocument();
    expect(screen.getByText('CH')).toBeInTheDocument();
  });
});
