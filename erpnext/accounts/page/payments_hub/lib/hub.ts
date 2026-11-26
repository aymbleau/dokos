import {
  computed,
  inject,
  onMounted,
  ref,
  watch,
  type ComputedRef,
  type InjectionKey,
  type Ref,
  type WatchSource,
} from "vue";
import type { HubRoute } from "./route";
import type { BankAccount, HubContext } from "../types";
import { errorMessage, toast } from "./desk";

/** What every screen needs from the shell: the company, its context and navigation. */
export interface Hub {
  context: Ref<HubContext | null>;
  company: Ref<string>;
  /** the bank account the Pay screens are scoped to */
  bankAccount: Ref<string | null>;
  currency: ComputedRef<string>;
  route: Ref<HubRoute>;
  go: (next: Partial<HubRoute>) => void;
  bankAccountLabel: (name: string | null | undefined) => string;
  findBankAccount: (name: string | null | undefined) => BankAccount | undefined;
  reloadContext: () => Promise<void>;
  /** bumped when the server reports a new failure, return or file to approve (realtime) */
  updates: Ref<number>;
  /** the number of items in "Needs action", once known: the page title shows it */
  actionCount: Ref<number | null>;
}

export const HubKey: InjectionKey<Hub> = Symbol("payments-hub");

export function useHub(): Hub {
  const hub = inject(HubKey);
  if (!hub) throw new Error("payments hub context is missing");
  return hub;
}

/**
 * One server read with its loading and error state; re-run when a source changes.
 * A late answer to an older call never overwrites a newer one.
 */
export function useLoader<T>(fetcher: () => Promise<T>, sources: WatchSource[] = []) {
  const data = ref<T | null>(null) as Ref<T | null>;
  const loading = ref(false);
  const error = ref<string | null>(null);
  let ticket = 0;

  async function reload() {
    const mine = ++ticket;
    loading.value = true;
    error.value = null;
    try {
      const value = await fetcher();
      if (mine === ticket) data.value = value;
    } catch (e) {
      if (mine === ticket) error.value = errorMessage(e);
    } finally {
      if (mine === ticket) loading.value = false;
    }
  }

  if (sources.length) watch(sources, reload);
  onMounted(reload);
  return { data, loading, error, reload };
}

/** One action at a time; a failure is reported as a desk alert and resolves to undefined. */
export function useBusy() {
  const busy = ref<string | null>(null);
  const isBusy = computed(() => busy.value !== null);
  async function run<T>(key: string, action: () => Promise<T>): Promise<T | undefined> {
    if (busy.value) return undefined;
    busy.value = key;
    try {
      return await action();
    } catch (e) {
      // the server's message (validation, permission) is what the user needs to read
      toast(errorMessage(e), "error");
      return undefined;
    } finally {
      busy.value = null;
    }
  }
  return { busy, isBusy, run };
}
