import { createMemo } from "solid-js";

/**
 * The value of `read`, but the same object again while its content has not changed. Every fetch makes new objects; a list of
 * options that is drawn from one would otherwise be made again after every filter change, and a form field would lose what
 * the user did to it.
 */
export function stable<T>(read: () => T): () => T {
  return createMemo((previous?: T) => {
    const next = read();
    return previous !== undefined && JSON.stringify(previous) === JSON.stringify(next) ? previous : next;
  });
}
