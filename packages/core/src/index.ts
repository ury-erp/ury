export { createFrappeClient, call, db, auth } from './frappe/client';
export {
  getRealtimeSocket,
  getGlobalSiteName,
  subscribeTableOccupancy,
  subscribeInvoicePrintResult,
  subscribeKotPrintFailed,
  INVOICE_PRINT_COMPLETED_EVENT,
  INVOICE_PRINT_FAILED_EVENT,
} from './realtime';
export type { InvoicePrintCompleted, InvoicePrintFailed } from './realtime';
export { getLoggedUser, getUserRoles, logout, login } from './frappe/auth';
export { isUserRestrictedFromTableOrders, shouldMaskAmounts, canCaptainTransfer, canTableTransfer, derivePOSCapabilities } from './frappe/roles';
export { parseFrappeError } from './frappe/errors';
export {
  buildDeskUrl,
  withReturnContext,
  getCurrentReturnContext,
  isReturnPathAllowed,
  appLabelForPath,
  DESK_RETURN_PARAM,
  DESK_RETURN_LABEL_PARAM,
  DESK_RETURN_STORAGE_KEY,
  RETURN_TO_ALLOWED_PREFIXES,
} from './frappe/deskLink';
export type { ReturnContext, BuildDeskUrlOptions } from './frappe/deskLink';
export type { POSCapabilities } from './frappe/roles';
export type { User, PosProfileCombined } from './types';
export { isPrintStatusDisabled } from './types';
export { storage } from './storage';
export {
  formatCurrency,
  formatCompactCurrency,
  formatFixedAmount,
  siteCurrencyCode,
  currencyDisplaySymbol,
  SAR_SIGN,
  formatInvoiceTime,
  normalizeFrappeTime,
  setActiveCurrency,
  getActiveCurrency,
  currencyFractionDigits,
  MIXED_CURRENCY,
} from './format';
export type { CurrencyInfo } from './format';
export { initPrinting, loadQzPrinter, disconnectQzPrinter, printWithQz } from './print/qz';
export { resolveDefaultCustomer, profileLacksDefaultCustomerConfig } from './utils/defaultCustomer';
export type {
  DefaultCustomerEntry,
  DefaultCustomerConfig,
  ResolvedDefaultCustomer,
} from './utils/defaultCustomer';
export { validateFieldValue } from './utils/validateField';
export { naturalCompare } from './utils/naturalCompare';
export { createSendGuard, isServerAnswer } from './utils/sendGuard';
export type { SendGuard } from './utils/sendGuard';
export { itemsNotSentToKitchen } from './utils/kitchenRouting';
export { TABLE_OCCUPANCY_EVENT, applyTableOccupancyUpdate } from './utils/tableOccupancy';
export type { TableOccupancyUpdate, TableOccupancyUpdateResult } from './utils/tableOccupancy';
export type { ValidationMessages } from './utils/validateField';
export { validatePhoneNumber, sanitizePhoneNumber, getCountryCallingCode, COUNTRY_CALLING_CODES } from './utils/phoneValidation';
export type { PhoneValidationResult } from './utils/phoneValidation';

