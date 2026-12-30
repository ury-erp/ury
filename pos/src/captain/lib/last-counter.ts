/** The counter (POS Profile) this tab last chose for a new order. */
const COUNTER_KEY = 'ury_pos_counter';

export const lastCounter = () => sessionStorage.getItem(COUNTER_KEY);
export const forgetCounter = () => sessionStorage.removeItem(COUNTER_KEY);
export const rememberCounter = (counter: string) => sessionStorage.setItem(COUNTER_KEY, counter);
