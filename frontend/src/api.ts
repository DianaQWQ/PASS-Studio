const fragment = new URLSearchParams(location.hash.slice(1));
if (fragment.has("token"))
  sessionStorage.setItem(
    "proms-entry-page",
    fragment.get("page") === "batch" ? "batch" : "",
  );
export const initialPage = sessionStorage.getItem("proms-entry-page") || "";
export const token =
  fragment.get("token") || sessionStorage.getItem("proms-token") || "";
if (fragment.has("token")) {
  sessionStorage.setItem("proms-token", token);
  history.replaceState(null, "", location.pathname);
}
export async function api<T>(path: string, body?: unknown): Promise<T> {
  const response = await fetch("/api/" + path, {
    method: body === undefined ? "GET" : "POST",
    headers: { "X-ProMS-Token": token, "Content-Type": "application/json" },
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  const result = await response.json();
  if (!response.ok) throw new Error(result.error || "操作未完成");
  return result;
}
export function imageUrl(task: string, path: string) {
  return "/api/asset?" + new URLSearchParams({ task, path, token });
}
