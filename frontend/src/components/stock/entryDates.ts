import { format, subDays } from 'date-fns';

/** Local calendar date; `toISOString()` gives yesterday in the early morning. */
export const localToday = () => format(new Date(), 'yyyy-MM-dd');
export const localWeekAgo = () => format(subDays(new Date(), 7), 'yyyy-MM-dd');
