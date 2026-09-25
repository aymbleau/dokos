import { onBeforeUnmount, ref, type Ref } from "vue";

/**
 * The desk's `data-theme`, as a ref. Charts read their colours through getComputedStyle,
 * which Vue cannot track: reading this ref inside the option is what rebuilds it on a flip.
 */
export function useDeskTheme(): Ref<string> {
  const current = () =>
    document.documentElement.getAttribute("data-theme") || "light";
  const theme = ref(current());
  const observer = new MutationObserver(() => {
    theme.value = current();
  });
  observer.observe(document.documentElement, {
    attributes: true,
    attributeFilter: ["data-theme"],
  });
  onBeforeUnmount(() => observer.disconnect());
  return theme;
}
