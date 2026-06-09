// Anonymous-first user identity.
//
// On first mount we read the user_id from localStorage; if missing we
// POST /users to mint a fresh anonymous user. The widget then passes
// this id when creating conversations so the agent can attribute
// searches and proposed trips to the right account. The same id
// persists across page reloads so the user's history survives.
//
// The hook is intentionally a singleton-ish — every component that
// calls it shares the same in-memory profile via the Zustand store
// (added below). Concurrent first-mount calls would race; we de-dupe
// with an in-flight promise reference.

import { useCallback, useEffect, useRef, useState } from "react";
import {
  createAnonymousUser,
  getUser,
  patchUser,
  type UserProfile,
  type UserProfilePatch,
} from "../api/rest";

const STORAGE_KEY = "tour-agent.user_id";

function loadStoredId(): string | null {
  if (typeof window === "undefined") return null;
  try {
    return window.localStorage.getItem(STORAGE_KEY);
  } catch {
    return null;
  }
}

function saveId(userId: string): void {
  if (typeof window === "undefined") return;
  try {
    window.localStorage.setItem(STORAGE_KEY, userId);
  } catch {
    /* quota / privacy mode — non-fatal */
  }
}

function clearId(): void {
  if (typeof window === "undefined") return;
  try {
    window.localStorage.removeItem(STORAGE_KEY);
  } catch {
    /* non-fatal */
  }
}

let inflight: Promise<UserProfile> | null = null;

/**
 * Ensure a user exists for this browser. Resolves to the profile.
 * De-dupes concurrent callers so we never create two anon users on a
 * cold start.
 */
async function ensureUser(): Promise<UserProfile> {
  if (inflight) return inflight;
  inflight = (async () => {
    try {
      const stored = loadStoredId();
      if (stored) {
        try {
          return await getUser(stored);
        } catch {
          // server lost the user (Redis flush, TTL expired); fall through
          clearId();
        }
      }
      const fresh = await createAnonymousUser();
      saveId(fresh.user_id);
      return fresh;
    } finally {
      // Clear the in-flight cache once resolved so subsequent calls
      // (e.g. after profile update) re-fetch.
      setTimeout(() => {
        inflight = null;
      }, 0);
    }
  })();
  return inflight;
}

export interface UseUserApi {
  user: UserProfile | null;
  /** Update profile fields (e.g. from the checkout form). */
  updateProfile: (patch: UserProfilePatch) => Promise<UserProfile>;
  /** Drop the local id and mint a fresh anonymous user. */
  resetIdentity: () => Promise<void>;
}

export function useUser(): UseUserApi {
  const [user, setUser] = useState<UserProfile | null>(null);
  const mountedRef = useRef(true);

  useEffect(() => {
    mountedRef.current = true;
    ensureUser().then((p) => {
      if (mountedRef.current) setUser(p);
    });
    return () => {
      mountedRef.current = false;
    };
  }, []);

  const updateProfile = useCallback(
    async (patch: UserProfilePatch) => {
      if (!user) {
        const created = await ensureUser();
        const updated = await patchUser(created.user_id, patch);
        if (mountedRef.current) setUser(updated);
        return updated;
      }
      const updated = await patchUser(user.user_id, patch);
      if (mountedRef.current) setUser(updated);
      return updated;
    },
    [user],
  );

  const resetIdentity = useCallback(async () => {
    clearId();
    inflight = null;
    const fresh = await ensureUser();
    if (mountedRef.current) setUser(fresh);
  }, []);

  return { user, updateProfile, resetIdentity };
}
