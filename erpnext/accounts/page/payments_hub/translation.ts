type Replacements = Array<string | number> | Record<string, string | number>;

/**
 * The widget only runs inside the desk, which has already loaded a fully populated
 * `__` with the user's language. Same signature as the desk's, so strings written here
 * are extracted into the same translation files as the rest of erpnext.
 */
export function __(
  message: string,
  replace?: Replacements,
  context: string | null = null,
): string {
  const host = (window as any).__;
  if (typeof host === "function") return host(message, replace, context);
  let out = message;
  if (Array.isArray(replace)) {
    replace.forEach((value, index) => {
      out = out.replace(new RegExp(`\\{${index}\\}`, "g"), String(value));
    });
  }
  return out;
}
