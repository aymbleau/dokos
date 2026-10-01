import { __ } from "../translation";

/**
 * The ISO 20022 return reasons banks send most for SEPA credit transfers and direct debits.
 * Same list as the desk dialogs (`erpnext.dokos.SEPA_RETURN_REASONS`).
 */
export function returnReasons(): { label: string; value: string }[] {
  return [
    { label: __("AC01 · Incorrect account number"), value: "AC01" },
    { label: __("AC04 · Closed account"), value: "AC04" },
    { label: __("AC06 · Blocked account"), value: "AC06" },
    { label: __("AG01 · Transaction forbidden"), value: "AG01" },
    { label: __("AM04 · Insufficient funds"), value: "AM04" },
    { label: __("MD01 · No mandate"), value: "MD01" },
    { label: __("MD06 · Refund requested by the debtor"), value: "MD06" },
    { label: __("MS02 · Reason not specified by the customer"), value: "MS02" },
    { label: __("MS03 · Reason not specified by the bank"), value: "MS03" },
    { label: __("SL01 · Specific service offered by the debtor's bank"), value: "SL01" },
  ];
}
