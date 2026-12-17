import { FC, useEffect, useState } from 'react';
import { MenuItemCard } from '@ury/ui';
import { formatCurrency } from '@ury/core';
import { t } from '../i18n';
import {
  getAvailabilityMessage,
  getItemAvailability,
  ItemAvailability,
} from '../lib/availability-api';

interface MenuCardProps {
  id: string;
  name: string;
  price: number;
  item_image: string | null;
  course?: string;
  item: string;
  onClick?: () => void;
  disabled?: boolean;
  branch?: string;
  company?: string;
  availability?: ItemAvailability | null;
  showImage?: boolean;
}

const MenuCard: FC<MenuCardProps> = ({
  name,
  price,
  item_image,
  course,
  item,
  onClick,
  disabled,
  branch,
  company,
  availability: propAvailability,
  showImage = true,
}) => {
  const [internalAvailability, setInternalAvailability] = useState<ItemAvailability | null>(null);

  useEffect(() => {
    let cancelled = false;
    if (propAvailability !== undefined) {
      return;
    }
    if (!branch || !company || !item) {
      setInternalAvailability(null);
      return;
    }
    getItemAvailability({ item_code: item, branch, company })
      .then((result) => {
        if (!cancelled) setInternalAvailability(result);
      })
      .catch(() => {
        if (!cancelled) setInternalAvailability(null);
      });
    return () => {
      cancelled = true;
    };
  }, [item, branch, company, propAvailability]);

  const availability = propAvailability !== undefined ? propAvailability : internalAvailability;

  // `available_qty == null` means "unconstrained" (e.g. an "Always
  // Available" override) -- never treat it as zero/out-of-stock.
  const isUnavailable =
    !!availability &&
    (!availability.sellable ||
      (availability.available_qty != null && availability.available_qty <= 0));
  const unavailableMessage = isUnavailable
    ? getAvailabilityMessage(availability?.reason_code)
    : null;

  // Determine badge variant and text for availability status
  const getAvailabilityTag = (): {
    variant: 'tagDestructive' | 'tagWarning' | 'tagSuccess';
    text: string;
    showDot: boolean;
  } | null => {
    if (!availability) return null;

    if (
      !availability.sellable ||
      (availability.available_qty != null && availability.available_qty <= 0)
    ) {
      return {
        variant: 'tagDestructive',
        text: unavailableMessage || t('menu.unavailable'),
        showDot: false,
      };
    }

    if (availability.available_qty != null && availability.available_qty < 5) {
      return {
        variant: 'tagWarning',
        text: t('menu.qty_left', { qty: availability.available_qty }),
        showDot: false,
      };
    }

    if (availability.available_qty == null) {
      return { variant: 'tagSuccess', text: t('menu.available_chip'), showDot: true };
    }

    return {
      variant: 'tagSuccess',
      text: t('menu.qty_left', { qty: availability.available_qty }),
      showDot: true,
    };
  };

  const availabilityTag = getAvailabilityTag();

  return (
    <MenuItemCard
      name={name}
      priceLabel={formatCurrency(price)}
      imageUrl={showImage ? item_image : null}
      course={course}
      onClick={onClick}
      disabled={disabled || isUnavailable}
      availabilityTag={availabilityTag}
    />
  );
};

export default MenuCard;
