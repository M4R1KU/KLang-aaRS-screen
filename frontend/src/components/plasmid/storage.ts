/** Small helpers for the choices the viewer remembers in this browser (the map view, whether it is collapsed, the sequence options ...). */

export function stored<T>(key: string, parse: (text: string | null) => T): T {
  try {
    return parse(localStorage.getItem(key));
  } catch {
    return parse(null);
  }
}

export function remember(key: string, value: string | null) {
  try {
    if (value === null) localStorage.removeItem(key);
    else localStorage.setItem(key, value);
  } catch {
    /* private mode: the choice is just not remembered */
  }
}
