/** localStorage key for till-only data, scoped to the site. */
export const deviceKey = (...parts: string[]) => [parts[0], window.location.host, ...parts.slice(1)].join(':');

export const readJson = <T,>(key: string, fallback: T): T => {
  try {
    return (JSON.parse(localStorage.getItem(key) || 'null') as T) ?? fallback;
  } catch {
    return fallback;
  }
};

/** False when the device refused the write (storage full or blocked). */
export const writeJson = (key: string, value: unknown): boolean => {
  try {
    localStorage.setItem(key, JSON.stringify(value));
    return true;
  } catch {
    return false;
  }
};
