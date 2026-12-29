import { t } from '../../../i18n';

const MARK = '\u0001';

const seatLabel = (seat: number) => t('register_extras.seat', { number: seat });

/** A leading seat label in the till's language, with its separator. */
const seatPattern = () => {
  const escaped = t('register_extras.seat', { number: MARK }).replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
  return new RegExp(`^\\s*${escaped.replace(MARK, '(\\d+)')}(?!\\d)\\s*[,;]?\\s*`);
};

export const seatOf = (note: string): number | null => {
  const match = seatPattern().exec(note);
  return match?.[1] ? Number(match[1]) : null;
};

/** Puts `seat` at the start of the note; the same seat again removes it. */
export const toggleSeat = (note: string, seat: number): string => {
  const rest = note.replace(seatPattern(), '');
  if (seatOf(note) === seat) return rest;
  return rest ? `${seatLabel(seat)}, ${rest}` : seatLabel(seat);
};
