import { useNavigate } from "@solidjs/router";

/** Change the address's query string in place (no new history entry, no scroll): `change` edits a copy of the current one. */
export function useSetQuery() {
  const navigate = useNavigate();
  return (change: (query: URLSearchParams) => void) => {
    const query = new URLSearchParams(location.search);
    change(query);
    const text = query.toString();
    navigate(location.pathname + (text ? `?${text}` : ""), { replace: true, scroll: false });
  };
}
