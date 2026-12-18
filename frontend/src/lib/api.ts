/** JSON over fetch: the one place that talks to the FastAPI server. */

export class ApiError extends Error {
  constructor(readonly status: number, message: string) {
    super(message);
  }
}

export type Query = Record<string, string | string[] | number | boolean | null | undefined>;

export function withQuery(path: string, query?: Query): string {
  if (!query) return path;
  const params = new URLSearchParams();
  for (const [key, value] of Object.entries(query)) {
    const text = Array.isArray(value) ? value[0] : value; // a repeated search parameter: the first one
    if (text !== undefined && text !== null && text !== "") params.set(key, String(text));
  }
  const text = params.toString();
  return text ? `${path}?${text}` : path;
}

async function failure(response: Response): Promise<ApiError> {
  let message = `${response.status} ${response.statusText}`;
  try {
    const body = await response.json();
    if (typeof body?.detail === "string") message = body.detail;
  } catch {
    /* no JSON body */
  }
  return new ApiError(response.status, message);
}

export async function getJson<T>(path: string, query?: Query, signal?: AbortSignal): Promise<T> {
  const response = await fetch(withQuery(path, query), { headers: { Accept: "application/json" }, signal });
  if (!response.ok) throw await failure(response);
  return (await response.json()) as T;
}

export async function postJson<T>(path: string, body: unknown): Promise<T> {
  const response = await fetch(path, { method: "POST", body: JSON.stringify(body), headers: { Accept: "application/json", "Content-Type": "application/json" } });
  if (!response.ok) throw await failure(response);
  return (await response.json()) as T;
}

export async function postForm<T>(path: string, form: FormData | Record<string, string>): Promise<T> {
  const body = form instanceof FormData ? form : new URLSearchParams(form);
  const response = await fetch(path, { method: "POST", body, headers: { Accept: "application/json" } });
  if (!response.ok) throw await failure(response);
  return (await response.json()) as T;
}
