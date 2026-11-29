// Educator verification on the client: the server decides who is verified; the browser only keeps the
// opaque token it was given and asks the server ("/api/educator/me"). The badge never names the person.
export interface Educator { status: "verified" | "pending" | "rejected"; institution: string; }

const KEY = "wf.educatorToken";
const store = (): Storage | null => (typeof localStorage === "undefined" ? null : localStorage);

export function readToken(s: Storage | null = store()): string | null {
  try { return s?.getItem(KEY) || null; } catch { return null; }
}
export function saveToken(token: string, s: Storage | null = store()) {
  try { s?.setItem(KEY, token); } catch { /* private mode: verified for this visit only */ }
}
export function forgetToken(s: Storage | null = store()) {
  try { s?.removeItem(KEY); } catch { /* none */ }
}

export function badgeText(e: Educator | null): string {
  if (e?.status === "verified") return `✔ Verified · ${e.institution}`;
  if (e?.status === "pending") return "Verification pending review";
  return "";
}
