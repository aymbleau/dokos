import { __ } from "../translation";
import type { HubActionKey } from "../types";

/** What an action of the hub's history is called (follow_up.py keys). */
export function hubActionLabel(action: HubActionKey): string {
  const labels: Record<HubActionKey, string> = {
    payment_recorded: __("Payment recorded"),
    link_sent: __("Payment link sent"),
    retried: __("Payment retried"),
    retry_scheduled: __("Retry scheduled"),
    retry_cancelled: __("Scheduled retry cancelled"),
    retry_failed: __("Scheduled retry failed"),
    re_presented: __("Direct debit presented again"),
    status_checked: __("Status checked at the gateway"),
    reminder_drafted: __("Reminder drafted"),
    hold_released: __("Hold released"),
    added_to_file: __("Added to a transfer file"),
    debit_file_created: __("Put in a direct debit file"),
    file_approved: __("File approved"),
    file_released: __("File released to the bank"),
    return_recorded: __("Bank return recorded"),
    snoozed: __("Snoozed"),
    woken: __("Brought back"),
    assigned: __("Owner assigned"),
    note: __("Note added"),
    iban_confirmed: __("New IBAN confirmed with the supplier"),
    salaries_recorded: __("Salaries recorded as paid"),
  };
  return labels[action] || action;
}
